"""Answer generators: turn (question, evidence chunks) into a stream of text and citations.

``ClaudeGenerator`` uses the Messages API Citations feature: every chunk is a citable document,
and the model emits ``citations_delta`` events whose ``cited_text`` is guaranteed to be a span of
that document. We translate each one back to the chunk, its document, and an absolute character
range in the normalized document text — a citation the UI can highlight, not just a link.

``ExtractiveGenerator`` needs no API key: it quotes the best-matching sentence of the top
chunks. It keeps the stack runnable offline (demos, CI, local development) and labels itself.
"""

from collections.abc import AsyncIterator, Sequence
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import Literal, Protocol

import anthropic
from anthropic.types.beta import BetaOutputConfigParam

from aletheia.answering.alignment import Alignment, best_sentence
from aletheia.answering.prompt import NO_ANSWER, SYSTEM_PROMPT, user_message
from aletheia.retrieval.search import RetrievedChunk

# Opt into server-side refusal fallbacks: if the model declines for policy reasons, the API
# re-runs the request on its default fallback model within the same call.
FALLBACK_BETA = "server-side-fallback-2026-07-01"

Effort = Literal["low", "medium", "high", "xhigh", "max"]


class GeneratorUnavailableError(RuntimeError):
    """The generator cannot run at all (e.g. no credentials) — a configuration problem."""


@dataclass(frozen=True)
class Citation:
    chunk_index: int  # position in the evidence list (the document_index sent to the model)
    cited_text: str
    char_start: int  # absolute offsets in the document's normalized text
    char_end: int


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class CitationEvent:
    citation: Citation


@dataclass(frozen=True)
class Completed:
    model: str
    stop_reason: str | None
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    refusal_category: str | None = None


GenerationEvent = TextDelta | CitationEvent | Completed


class AnswerGenerator(Protocol):
    name: str

    def stream(
        self, question: str, chunks: Sequence[RetrievedChunk]
    ) -> AsyncIterator[GenerationEvent]: ...


def absolute_citation(
    chunks: Sequence[RetrievedChunk],
    document_index: int,
    start: int,
    end: int,
    cited_text: str,
) -> Citation | None:
    """Map a char_location inside chunk text to the document's normalized text."""
    if not 0 <= document_index < len(chunks):
        return None
    chunk = chunks[document_index]
    return Citation(
        chunk_index=document_index,
        cited_text=cited_text,
        char_start=chunk.char_start + start,
        char_end=chunk.char_start + end,
    )


class ClaudeGenerator:
    def __init__(
        self,
        client: anthropic.AsyncAnthropic,
        *,
        model: str,
        effort: Effort = "medium",
        max_tokens: int = 8000,
    ) -> None:
        self._client = client
        self.name = model
        self._output_config: BetaOutputConfigParam = {"effort": effort}
        self._max_tokens = max_tokens

    async def stream(
        self, question: str, chunks: Sequence[RetrievedChunk]
    ) -> AsyncIterator[GenerationEvent]:
        async with AsyncExitStack() as stack:
            try:
                manager = self._client.beta.messages.stream(
                    model=self.name,
                    max_tokens=self._max_tokens,
                    system=SYSTEM_PROMPT,
                    messages=[user_message(question, chunks)],  # type: ignore[list-item]
                    # Thinking is adaptive (always on for this model); effort is the dial.
                    output_config=self._output_config,
                    betas=[FALLBACK_BETA],
                    fallbacks="default",
                )
                stream = await stack.enter_async_context(manager)
            except anthropic.APIError:
                raise  # HTTP-level errors: mapped by the API layer (401, 429, 5xx…)
            except (anthropic.AnthropicError, TypeError) as exc:
                # Raised before any request when the SDK resolves no credentials at all
                # (it uses TypeError for that). Scoped to opening the stream on purpose.
                message = "Anthropic credentials are not configured"
                raise GeneratorUnavailableError(message) from exc
            async for event in stream:
                if event.type != "content_block_delta":
                    continue
                delta = event.delta
                if delta.type == "text_delta":
                    yield TextDelta(delta.text)
                elif delta.type == "citations_delta":
                    cit = delta.citation
                    if cit.type != "char_location":
                        continue
                    mapped = absolute_citation(
                        chunks,
                        cit.document_index,
                        cit.start_char_index,
                        cit.end_char_index,
                        cit.cited_text,
                    )
                    if mapped is not None:
                        yield CitationEvent(mapped)
            final = await stream.get_final_message()

        usage = final.usage
        details = getattr(final, "stop_details", None)
        yield Completed(
            model=final.model,
            stop_reason=final.stop_reason,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_input_tokens or 0,
            cache_write_tokens=usage.cache_creation_input_tokens or 0,
            refusal_category=getattr(details, "category", None) if details else None,
        )


class ExtractiveGenerator:
    """Offline stand-in: quotes the passage sentence that best covers the question.

    It refuses (``NO_ANSWER``) unless that sentence shares at least three content words with the
    question covering 40 % of them — or, for short questions, two words covering 60 %. A crude
    relevance gate, but it turns "quote something vaguely related" into "say you don't know",
    which is the behaviour the product promises.

    Operating point chosen on the golden set (ADR-0013): against the first version (top 3,
    ≥ 2 words and ≥ 50 %) it answers 2.5x more answerable questions *and* half as many
    unanswerable ones.
    """

    name = "extractive"
    CANDIDATES = 5
    GATES = ((3, 0.4), (2, 0.6))  # (min shared content words, min coverage); any one suffices

    async def stream(
        self, question: str, chunks: Sequence[RetrievedChunk]
    ) -> AsyncIterator[GenerationEvent]:
        best: tuple[Alignment, int] | None = None
        for index, chunk in enumerate(chunks[: self.CANDIDATES]):
            found = best_sentence(question, chunk.content)
            if found and (
                best is None
                or (found.overlap, found.coverage)
                > (
                    best[0].overlap,
                    best[0].coverage,
                )
            ):
                best = (found, index)
        if best is None or not any(best[0].supports(*gate) for gate in self.GATES):
            yield TextDelta(NO_ANSWER)
        else:
            found, index = best
            sentence = chunks[index].content[found.start : found.end]
            yield TextDelta(sentence)
            citation = absolute_citation(chunks, index, found.start, found.end, sentence)
            if citation is not None:
                yield CitationEvent(citation)
        yield Completed(model=self.name, stop_reason="end_turn", input_tokens=0, output_tokens=0)
