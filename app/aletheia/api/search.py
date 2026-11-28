"""Search endpoint: the retrieval layer, exposed for the UI, debugging and demos."""

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from aletheia.api.auth import CurrentPrincipal
from aletheia.infra.tenancy import reader_session
from aletheia.ingestion.chunking import Strategy
from aletheia.retrieval.search import Retriever, SearchConfig, SearchMode

router = APIRouter(prefix="/v1/search", tags=["search"])


class SearchRequest(BaseModel):
    query: Annotated[str, Field(min_length=2, max_length=1000)]
    mode: SearchMode = SearchMode.HYBRID
    strategy: Strategy = Strategy.STRUCTURE
    model: str | None = Field(
        default=None, description="Embedding model; server default if omitted"
    )
    rerank: bool = False
    top_k: Annotated[int, Field(ge=1, le=50)] = 10


class Hit(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    title: str
    external_id: str
    section: str | None
    content: str
    char_start: int
    char_end: int
    score: float


class SearchResponse(BaseModel):
    config: str
    hits: list[Hit]
    timings_ms: dict[str, float]


@router.post("", response_model=SearchResponse)
async def search(
    request: Request, principal: CurrentPrincipal, body: SearchRequest
) -> SearchResponse:
    state = request.app.state
    retriever: Retriever = state.retriever
    model = body.model or state.settings.default_embedding_model
    if body.mode is not SearchMode.LEXICAL and model not in retriever.models:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"model {model!r} is not loaded; available: {retriever.models}",
        )
    if body.rerank and not retriever.can_rerank:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "reranking is not enabled")

    config = SearchConfig(
        strategy=body.strategy, mode=body.mode, model=model, rerank=body.rerank, top_k=body.top_k
    )
    async with reader_session(
        state.sessionmaker, tenant_id=principal.tenant_id, user_id=principal.user_id
    ) as session:
        result = await retriever.search(session, body.query, config)

    return SearchResponse(
        config=config.label,
        hits=[Hit(**vars(c)) for c in result.chunks],
        timings_ms=result.timings_ms,
    )
