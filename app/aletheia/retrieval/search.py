"""Retrieval: lexical, vector, hybrid (Reciprocal Rank Fusion) and cross-encoder reranking.

All queries run inside a ``reader_session``: Row-Level Security restricts every candidate to
the tenant and to documents the user may read, *before* ranking. The SQL below therefore has no
tenant or ACL predicate of its own — and cannot forget one.

Vector search uses pgvector iterative index scans (``hnsw.iterative_scan``): when RLS filters out
most HNSW candidates, the scan keeps walking the graph until ``LIMIT`` rows survive, instead of
silently returning fewer results (ADR-0006, ADR-0008).
"""

import asyncio
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum

from pgvector.sqlalchemy import Vector
from sqlalchemy import bindparam, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from aletheia.core.observability import RETRIEVAL_LATENCY
from aletheia.infra.models import Chunk, Document
from aletheia.ingestion.chunking import Strategy
from aletheia.retrieval.embeddings import Embedder, get_model, passage_text
from aletheia.retrieval.rerank import Reranker


class SearchMode(StrEnum):
    LEXICAL = "lexical"
    VECTOR = "vector"
    HYBRID = "hybrid"


@dataclass(frozen=True)
class SearchConfig:
    strategy: Strategy = Strategy.STRUCTURE
    mode: SearchMode = SearchMode.HYBRID
    model: str = "bge-small-en-v1.5"
    rerank: bool = False
    candidates: int = 50  # per retriever, before fusion
    # Cross-encoder cost is linear in pairs (~13 ms each on CPU): rerank only the fused head.
    rerank_candidates: int = 20
    top_k: int = 10
    rrf_k: int = 60
    ef_search: int = 100

    @property
    def label(self) -> str:
        parts = [self.strategy.value, self.mode.value]
        if self.mode is not SearchMode.LEXICAL:
            parts.append(self.model)
        if self.rerank:
            parts.append("rerank")
        return " · ".join(parts)


@dataclass(frozen=True)
class Candidate:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    score: float


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    external_id: str
    title: str
    section: str | None
    content: str
    char_start: int
    char_end: int
    score: float


@dataclass
class SearchResult:
    chunks: list[RetrievedChunk]
    timings_ms: dict[str, float] = field(default_factory=dict)


# ---------------------------------------------------------------- retrievers


async def lexical_candidates(
    session: AsyncSession, query: str, strategy: Strategy, limit: int
) -> list[Candidate]:
    """Postgres full-text search with OR semantics.

    ``plainto_tsquery`` ANDs every term, which a natural-language question rarely satisfies in
    one chunk; rewriting ``&`` to ``|`` matches any term and lets ``ts_rank_cd`` order by how
    many and how close they are.

    Under Row-Level Security the GIN index on ``search_vector`` is never used: ``@@`` is not
    leakproof, so Postgres applies the policy first and the match runs on each of the tenant's
    chunks for the strategy. Cost therefore grows with the tenant's corpus (ADR-0015).
    asyncpg prepares the statement, and after five runs Postgres may switch to a generic plan,
    which measured four times slower here (p50 280 → 73 ms on the golden set). Custom plans
    are forced.
    """
    await session.execute(text("SET LOCAL plan_cache_mode = force_custom_plan"))
    rows = await session.execute(
        text(
            """
            WITH q AS (
                -- Lexemes are already stemmed by plainto_tsquery; 'simple' re-parses
                -- them without stemming a second time ('reimburs' must stay 'reimburs').
                SELECT to_tsquery(
                    'simple',
                    replace(plainto_tsquery('english', :query)::text, ' & ', ' | ')
                ) AS tsq
            )
            SELECT c.id, c.document_id, ts_rank_cd(c.search_vector, q.tsq, 1) AS score
            FROM chunks c, q
            WHERE c.strategy = :strategy
              AND q.tsq::text <> ''
              AND c.search_vector @@ q.tsq
            ORDER BY score DESC, c.id
            LIMIT :limit
            """
        ),
        {"query": query, "strategy": strategy.value, "limit": limit},
    )
    return [Candidate(cid, did, float(score)) for cid, did, score in rows.all()]


async def vector_candidates(
    session: AsyncSession,
    query_vector: Sequence[float],
    model: str,
    strategy: Strategy,
    limit: int,
    ef_search: int = 100,
) -> list[Candidate]:
    spec = get_model(model)  # validated: model and dim are interpolated to match the index
    strategy = Strategy(strategy)
    await session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
    await session.execute(text(f"SET LOCAL hnsw.ef_search = {int(ef_search)}"))
    stmt = text(
        f"""
        WITH nearest AS MATERIALIZED (
            SELECT e.chunk_id, e.document_id,
                   e.embedding::vector({spec.dim}) <=> :q AS distance
            FROM chunk_embeddings e
            WHERE e.model = '{spec.name}' AND e.strategy = '{strategy.value}'
            ORDER BY e.embedding::vector({spec.dim}) <=> :q
            LIMIT :limit
        )
        SELECT chunk_id, document_id, distance FROM nearest ORDER BY distance
        """  # noqa: S608 — interpolated values come from the model registry and an enum
    ).bindparams(bindparam("q", type_=Vector(spec.dim)))
    rows = await session.execute(stmt, {"q": list(query_vector), "limit": limit})
    return [Candidate(cid, did, 1.0 - float(dist)) for cid, did, dist in rows.all()]


def reciprocal_rank_fusion(rankings: Sequence[Sequence[Candidate]], k: int = 60) -> list[Candidate]:
    """score(d) = Σ 1 / (k + rank_i(d)); rank-based, so incomparable score scales don't matter."""
    scores: dict[uuid.UUID, float] = {}
    docs: dict[uuid.UUID, uuid.UUID] = {}
    for ranking in rankings:
        for rank, cand in enumerate(ranking, start=1):
            scores[cand.chunk_id] = scores.get(cand.chunk_id, 0.0) + 1.0 / (k + rank)
            docs[cand.chunk_id] = cand.document_id
    ordered = sorted(scores.items(), key=lambda kv: (-kv[1], str(kv[0])))
    return [Candidate(cid, docs[cid], score) for cid, score in ordered]


async def _hydrate(session: AsyncSession, candidates: Sequence[Candidate]) -> list[RetrievedChunk]:
    if not candidates:
        return []
    rows = await session.execute(
        select(
            Chunk.id,
            Chunk.document_id,
            Document.external_id,
            Document.title,
            Chunk.section,
            Chunk.content,
            Chunk.char_start,
            Chunk.char_end,
        )
        .join(Document, Document.id == Chunk.document_id)
        .where(Chunk.id.in_([c.chunk_id for c in candidates]))
    )
    by_id = {r[0]: r for r in rows.all()}
    return [
        RetrievedChunk(*by_id[c.chunk_id], score=c.score) for c in candidates if c.chunk_id in by_id
    ]


# ---------------------------------------------------------------- facade


class Retriever:
    def __init__(self, embedders: Mapping[str, Embedder], reranker: Reranker | None = None) -> None:
        self._embedders = dict(embedders)
        self._reranker = reranker

    @property
    def models(self) -> list[str]:
        return sorted(self._embedders)

    @property
    def embedders(self) -> list[Embedder]:
        """The loaded embedders, e.g. to embed new documents with the same models."""
        return list(self._embedders.values())

    @property
    def can_rerank(self) -> bool:
        return self._reranker is not None

    async def search(self, session: AsyncSession, query: str, config: SearchConfig) -> SearchResult:
        """Must run inside ``reader_session``."""
        timings: dict[str, float] = {}
        t0 = time.perf_counter()

        def lap(name: str) -> None:
            nonlocal t0
            now = time.perf_counter()
            timings[name] = round((now - t0) * 1000, 2)
            t0 = now

        rankings: list[list[Candidate]] = []
        if config.mode in (SearchMode.LEXICAL, SearchMode.HYBRID):
            rankings.append(
                await lexical_candidates(session, query, config.strategy, config.candidates)
            )
            lap("lexical")
        if config.mode in (SearchMode.VECTOR, SearchMode.HYBRID):
            embedder = self._embedders.get(config.model)
            if embedder is None:
                raise ValueError(f"embedding model {config.model!r} is not loaded")
            query_vector = await asyncio.to_thread(embedder.embed_query, query)
            lap("embed_query")
            rankings.append(
                await vector_candidates(
                    session,
                    query_vector,
                    config.model,
                    config.strategy,
                    config.candidates,
                    config.ef_search,
                )
            )
            lap("vector")

        fused = (
            rankings[0] if len(rankings) == 1 else reciprocal_rank_fusion(rankings, config.rrf_k)
        )
        pool = fused[: config.rerank_candidates] if config.rerank else fused[: config.top_k]
        chunks = await _hydrate(session, pool)
        lap("hydrate")

        if config.rerank:
            if self._reranker is None:
                raise ValueError("reranking requested but no reranker is loaded")
            reranker = self._reranker
            scores = await asyncio.to_thread(
                reranker.score, query, [passage_text(c.content, c.section) for c in chunks]
            )
            chunks = [
                replace(c, score=s)
                for s, c in sorted(zip(scores, chunks, strict=True), key=lambda p: -p[0])
            ]
            lap("rerank")

        RETRIEVAL_LATENCY.labels(config.mode.value, str(config.rerank).lower()).observe(
            sum(timings.values()) / 1000
        )
        return SearchResult(chunks=chunks[: config.top_k], timings_ms=timings)
