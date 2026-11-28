"""Question answering: retrieve under RLS, generate with citations, enforce grounding.

Rules, in order:
1. Retrieval runs in a ``reader_session``; its transaction closes before the LLM is called.
2. No evidence → refuse without calling the model (free, instant).
3. The model may answer ``NO_ANSWER``; that sentinel never reaches the client.
4. **No source, no answer**: a reply without a single citation is replaced by the refusal.
5. "Not found" and "no access" return the same message — the system never reveals that a
   document exists which the user cannot read.
"""

import logging
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from enum import StrEnum

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aletheia.answering.generator import (
    AnswerGenerator,
    Citation,
    CitationEvent,
    Completed,
    TextDelta,
)
from aletheia.answering.pricing import cost_usd
from aletheia.answering.prompt import NO_ANSWER
from aletheia.core.observability import ANSWER_COST, ANSWER_TOKENS, ANSWERS
from aletheia.infra.tenancy import reader_session
from aletheia.retrieval.search import RetrievedChunk, Retriever, SearchConfig

logger = logging.getLogger(__name__)

NOT_FOUND_MESSAGE = "I couldn't find this in the documents you have access to."
REFUSED_MESSAGE = "I can't help with this request."


class AnswerStatus(StrEnum):
    ANSWERED = "answered"
    NOT_FOUND = "not_found"  # includes "exists but you may not read it" — deliberately
    REFUSED = "refused"  # the model declined for policy reasons


@dataclass(frozen=True)
class Source:
    index: int
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    external_id: str
    title: str
    section: str | None
    char_start: int
    char_end: int
    score: float
    content: str  # the chunk text, so clients can show the cited span in context

    @classmethod
    def from_chunk(cls, index: int, chunk: RetrievedChunk) -> "Source":
        return cls(
            index=index,
            chunk_id=chunk.chunk_id,
            document_id=chunk.document_id,
            external_id=chunk.external_id,
            title=chunk.title,
            section=chunk.section,
            char_start=chunk.char_start,
            char_end=chunk.char_end,
            score=chunk.score,
            content=chunk.content,
        )


@dataclass(frozen=True)
class AnswerCitation:
    source_index: int
    document_id: uuid.UUID
    external_id: str
    title: str
    section: str | None
    cited_text: str
    char_start: int
    char_end: int


@dataclass(frozen=True)
class Usage:
    model: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: float | None


@dataclass(frozen=True)
class SourcesEvent:
    sources: list[Source]


@dataclass(frozen=True)
class AnswerTextEvent:
    text: str


@dataclass(frozen=True)
class AnswerCitationEvent:
    citation: AnswerCitation


@dataclass(frozen=True)
class AnswerDone:
    status: AnswerStatus
    answer: str
    citations: list[AnswerCitation]
    usage: Usage | None
    timings_ms: dict[str, float] = field(default_factory=dict)


AnswerEvent = SourcesEvent | AnswerTextEvent | AnswerCitationEvent | AnswerDone


class SentinelGate:
    """Holds back streamed text while it could still turn out to be the NO_ANSWER sentinel."""

    def __init__(self, sentinel: str = NO_ANSWER) -> None:
        self._sentinel = sentinel
        self._held = ""
        self._open = False

    def feed(self, text: str) -> str:
        if self._open:
            return text
        self._held += text
        if self._sentinel.startswith(self._held.strip()):
            return ""
        self._open, released, self._held = True, self._held, ""
        return released

    def finish(self) -> tuple[bool, str]:
        """(matched_sentinel, text still held back)."""
        if self._open:
            return False, ""
        return self._held.strip() == self._sentinel, self._held


def _cite(sources: list[Source], c: Citation) -> AnswerCitation:
    src = sources[c.chunk_index]
    return AnswerCitation(
        source_index=c.chunk_index,
        document_id=src.document_id,
        external_id=src.external_id,
        title=src.title,
        section=src.section,
        cited_text=c.cited_text,
        char_start=c.char_start,
        char_end=c.char_end,
    )


async def answer_stream(
    sessionmaker: async_sessionmaker[AsyncSession],
    retriever: Retriever,
    generator: AnswerGenerator,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    question: str,
    search: SearchConfig,
) -> AsyncIterator[AnswerEvent]:
    started = time.perf_counter()
    timings: dict[str, float] = {}

    def ms_since(t: float) -> float:
        return round((time.perf_counter() - t) * 1000, 1)

    async with reader_session(sessionmaker, tenant_id=tenant_id, user_id=user_id) as session:
        retrieved = await retriever.search(session, question, search)
    chunks = retrieved.chunks
    timings["retrieval"] = ms_since(started)
    sources = [Source.from_chunk(i, c) for i, c in enumerate(chunks)]
    yield SourcesEvent(sources)

    if not chunks:
        timings["total"] = ms_since(started)
        yield AnswerDone(AnswerStatus.NOT_FOUND, NOT_FOUND_MESSAGE, [], None, timings)
        return

    gate = SentinelGate()
    parts: list[str] = []
    citations: list[AnswerCitation] = []
    completed: Completed | None = None
    generation_started = time.perf_counter()
    async for event in generator.stream(question, chunks):
        if isinstance(event, TextDelta):
            if released := gate.feed(event.text):
                timings.setdefault("first_token", ms_since(started))
                parts.append(released)
                yield AnswerTextEvent(released)
        elif isinstance(event, CitationEvent):
            cited = _cite(sources, event.citation)
            citations.append(cited)
            yield AnswerCitationEvent(cited)
        elif isinstance(event, Completed):
            completed = event
    no_answer, held = gate.finish()
    if held and not no_answer:
        parts.append(held)
        yield AnswerTextEvent(held)
    timings["generation"] = ms_since(generation_started)
    timings["total"] = ms_since(started)

    usage = None
    if completed is not None:
        usage = Usage(
            model=completed.model,
            input_tokens=completed.input_tokens,
            output_tokens=completed.output_tokens,
            cache_read_tokens=completed.cache_read_tokens,
            cache_write_tokens=completed.cache_write_tokens,
            cost_usd=cost_usd(
                completed.model,
                input_tokens=completed.input_tokens,
                output_tokens=completed.output_tokens,
                cache_read_tokens=completed.cache_read_tokens,
                cache_write_tokens=completed.cache_write_tokens,
            ),
        )

    if completed is not None and completed.stop_reason == "refusal":
        done = AnswerDone(AnswerStatus.REFUSED, REFUSED_MESSAGE, [], usage, timings)
    elif no_answer or not citations:
        done = AnswerDone(AnswerStatus.NOT_FOUND, NOT_FOUND_MESSAGE, [], usage, timings)
    else:
        done = AnswerDone(AnswerStatus.ANSWERED, "".join(parts).strip(), citations, usage, timings)

    model = usage.model if usage else "none"
    ANSWERS.labels(done.status, model).inc()
    if usage:
        for kind, n in (
            ("input", usage.input_tokens),
            ("output", usage.output_tokens),
            ("cache_read", usage.cache_read_tokens),
            ("cache_write", usage.cache_write_tokens),
        ):
            ANSWER_TOKENS.labels(usage.model, kind).inc(n)
        if usage.cost_usd:
            ANSWER_COST.labels(str(tenant_id), usage.model).inc(usage.cost_usd)

    # Metadata only: question text and answers stay out of logs (SECURITY.md, T7).
    logger.info(
        "answer",
        extra={
            "tenant_id": str(tenant_id),
            "status": done.status,
            "question_chars": len(question),
            "sources": len(sources),
            "citations": len(done.citations),
            "model": usage.model if usage else None,
            "input_tokens": usage.input_tokens if usage else 0,
            "output_tokens": usage.output_tokens if usage else 0,
            "cost_usd": usage.cost_usd if usage else 0,
            "timings_ms": timings,
        },
    )
    yield done


async def answer(
    sessionmaker: async_sessionmaker[AsyncSession],
    retriever: Retriever,
    generator: AnswerGenerator,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    question: str,
    search: SearchConfig,
) -> tuple[list[Source], AnswerDone]:
    """Non-streaming convenience: run the stream to completion."""
    sources: list[Source] = []
    async for event in answer_stream(
        sessionmaker,
        retriever,
        generator,
        tenant_id=tenant_id,
        user_id=user_id,
        question=question,
        search=search,
    ):
        if isinstance(event, SourcesEvent):
            sources = event.sources
        elif isinstance(event, AnswerDone):
            return sources, event
    raise RuntimeError("answer stream ended without a result")
