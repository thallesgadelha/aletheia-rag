"""Grounded question answering: JSON and Server-Sent Events.

``POST /v1/ask/stream`` emits, in order:

    event: sources   {"sources": [...]}            evidence retrieved for this user
    event: delta     {"text": "..."}               answer text, as generated (0..n)
    event: citation  {...}                         a cited span, after the text it supports (0..n)
    event: done      {"status", "answer", ...}     final, authoritative result
    event: error     {"detail": "..."}             instead of done, if generation failed

Clients must render ``done.answer``: when the status is ``not_found`` it replaces any streamed
text (an uncited reply is not shown as an answer — no source, no answer).
"""

import dataclasses
import json
import logging
from collections.abc import AsyncIterator
from typing import Annotated, Any

import anthropic
from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from aletheia.answering.generator import GeneratorUnavailableError
from aletheia.answering.service import (
    AnswerCitation,
    AnswerCitationEvent,
    AnswerDone,
    AnswerEvent,
    AnswerTextEvent,
    Source,
    SourcesEvent,
    Usage,
    answer,
    answer_stream,
)
from aletheia.api.auth import CurrentPrincipal
from aletheia.ingestion.chunking import Strategy
from aletheia.retrieval.search import SearchConfig, SearchMode

router = APIRouter(prefix="/v1/ask", tags=["answers"])
logger = logging.getLogger(__name__)


class AskRequest(BaseModel):
    question: Annotated[str, Field(min_length=3, max_length=2000)]
    strategy: Strategy = Strategy.STRUCTURE
    mode: SearchMode = SearchMode.HYBRID
    rerank: bool | None = Field(default=None, description="Default: on when a reranker is loaded")
    top_k: Annotated[int | None, Field(ge=1, le=20)] = None


class AskResponse(BaseModel):
    status: str
    answer: str
    citations: list[AnswerCitation]
    sources: list[Source]
    usage: Usage | None
    timings_ms: dict[str, float]


def _search_config(request: Request, body: AskRequest) -> SearchConfig:
    state = request.app.state
    rerank = state.retriever.can_rerank if body.rerank is None else body.rerank
    if rerank and not state.retriever.can_rerank:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "reranking is not enabled")
    if body.mode is not SearchMode.LEXICAL and (
        state.settings.default_embedding_model not in state.retriever.models
    ):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "no embedding model loaded")
    return SearchConfig(
        strategy=body.strategy,
        mode=body.mode,
        model=state.settings.default_embedding_model,
        rerank=rerank,
        top_k=body.top_k or state.settings.answer_top_k,
    )


def _provider_error(exc: anthropic.APIError | GeneratorUnavailableError) -> HTTPException:
    if isinstance(
        exc,
        GeneratorUnavailableError | anthropic.AuthenticationError | anthropic.PermissionDeniedError,
    ):
        return HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "answer generation is not configured (missing or invalid Anthropic credentials)",
        )
    if isinstance(exc, anthropic.RateLimitError):
        return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "model rate limit reached")
    return HTTPException(status.HTTP_502_BAD_GATEWAY, "answer generation failed")


@router.post("", response_model=AskResponse)
async def ask(request: Request, principal: CurrentPrincipal, body: AskRequest) -> AskResponse:
    state = request.app.state
    config = _search_config(request, body)
    try:
        sources, done = await answer(
            state.sessionmaker,
            state.retriever,
            state.generator,
            tenant_id=principal.tenant_id,
            user_id=principal.user_id,
            question=body.question,
            search=config,
        )
    except (anthropic.APIError, GeneratorUnavailableError) as exc:
        logger.warning("generation failed", extra={"error": type(exc).__name__})
        raise _provider_error(exc) from exc
    return AskResponse(
        status=done.status,
        answer=done.answer,
        citations=done.citations,
        sources=sources,
        usage=done.usage,
        timings_ms=done.timings_ms,
    )


def _sse(event: str, payload: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, default=str)}\n\n"


def _encode(event: AnswerEvent) -> str:
    if isinstance(event, SourcesEvent):
        return _sse("sources", {"sources": [dataclasses.asdict(s) for s in event.sources]})
    if isinstance(event, AnswerTextEvent):
        return _sse("delta", {"text": event.text})
    if isinstance(event, AnswerCitationEvent):
        return _sse("citation", dataclasses.asdict(event.citation))
    assert isinstance(event, AnswerDone)  # noqa: S101 — exhaustive union
    return _sse("done", dataclasses.asdict(event))


@router.post("/stream")
async def ask_stream(
    request: Request, principal: CurrentPrincipal, body: AskRequest
) -> StreamingResponse:
    state = request.app.state
    config = _search_config(request, body)

    async def events() -> AsyncIterator[str]:
        try:
            async for event in answer_stream(
                state.sessionmaker,
                state.retriever,
                state.generator,
                tenant_id=principal.tenant_id,
                user_id=principal.user_id,
                question=body.question,
                search=config,
            ):
                yield _encode(event)
        except (anthropic.APIError, GeneratorUnavailableError) as exc:
            logger.warning("generation failed", extra={"error": type(exc).__name__})
            yield _sse("error", {"detail": _provider_error(exc).detail})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
