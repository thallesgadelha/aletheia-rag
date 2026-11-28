"""Retrieval against real Postgres + pgvector, with the deterministic hashing embedder."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from aletheia.admin.bootstrap import ensure_tenant, ensure_user
from aletheia.core.config import Settings
from aletheia.infra.storage import LocalBlobStore
from aletheia.infra.tenancy import ingest_session, reader_session
from aletheia.ingestion.chunking import Strategy
from aletheia.ingestion.service import (
    DocumentInput,
    IngestJob,
    register_document,
    run_ingest_job,
)
from aletheia.main import create_app
from aletheia.retrieval.embeddings import HashingEmbedder
from aletheia.retrieval.indexes import ensure_vector_index, index_name
from aletheia.retrieval.search import Retriever, SearchConfig, SearchMode

pytestmark = pytest.mark.integration

MODEL = "hashing-384"
DOCS = {
    "rollback.md": (
        ["engineering"],
        b"# Rollback\n\nTo roll back a deployment, run the rollback pipeline "
        b"and page the on-call engineer.",
    ),
    "meals.md": (
        ["all-employees"],
        b"# Meals\n\nMeals while traveling are reimbursable up to 120 USD per day.",
    ),
    "discounts.md": (
        ["sales"],
        b"# Discounts\n\nDiscounts above 20 percent require approval from the CRO.",
    ),
}
ROLLBACK_QUESTION = "how do I roll back a deployment with the rollback pipeline"


@dataclass
class World:
    tenant_id: uuid.UUID
    users: dict[str, uuid.UUID]
    sessionmaker: async_sessionmaker[AsyncSession]


class OverlapReranker:
    """Deterministic stand-in for a cross-encoder: counts query words in the passage."""

    name = "overlap"

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        words = set(query.lower().split())
        return [float(len(words & set(p.lower().split()))) for p in passages]


@pytest.fixture
async def world(
    owner_engine: AsyncEngine, sessionmaker: async_sessionmaker[AsyncSession], tmp_path: Path
) -> World:
    async with owner_engine.begin() as conn:
        await conn.execute(text("TRUNCATE tenants CASCADE"))
        tenant_id = await ensure_tenant(conn, "acme", "Acme")
        users = {
            name: await ensure_user(
                conn, tenant_id, email=f"{name}@acme.test", display_name=name, groups=groups
            )
            for name, groups in (("alice", ["sales"]), ("bob", ["engineering"]))
        }
    blobs = LocalBlobStore(tmp_path)
    for name, (acl, data) in DOCS.items():
        async with ingest_session(sessionmaker, tenant_id=tenant_id) as s:
            reg = await register_document(
                s,
                blobs,
                tenant_id=tenant_id,
                document=DocumentInput(source="test", external_id=name, data=data, acl=acl),
            )
        await run_ingest_job(
            sessionmaker,
            blobs,
            IngestJob(
                tenant_id=tenant_id, document_id=reg.document_id, content_hash=reg.content_hash
            ),
            embedders=[HashingEmbedder()],
        )
    async with owner_engine.begin() as conn:
        for strategy in Strategy:
            await ensure_vector_index(conn, MODEL, strategy)
    return World(tenant_id, users, sessionmaker)


RETRIEVER = Retriever({MODEL: HashingEmbedder()}, OverlapReranker())
MODES = [
    SearchConfig(mode=SearchMode.LEXICAL),
    SearchConfig(mode=SearchMode.VECTOR, model=MODEL),
    SearchConfig(mode=SearchMode.HYBRID, model=MODEL),
    SearchConfig(mode=SearchMode.HYBRID, model=MODEL, rerank=True),
]


async def _search(world: World, user: str, query: str, config: SearchConfig) -> list[str]:
    async with reader_session(
        world.sessionmaker, tenant_id=world.tenant_id, user_id=world.users[user]
    ) as s:
        result = await RETRIEVER.search(s, query, config)
    return [c.external_id for c in result.chunks]


@pytest.mark.parametrize("config", MODES, ids=lambda c: c.label)
async def test_every_mode_finds_the_relevant_document(world: World, config: SearchConfig) -> None:
    hits = await _search(world, "bob", ROLLBACK_QUESTION, config)
    assert hits[0] == "rollback.md"


@pytest.mark.parametrize("config", MODES, ids=lambda c: c.label)
async def test_no_mode_returns_documents_outside_the_acl(
    world: World, config: SearchConfig
) -> None:
    """Alice (sales) asks with the runbook's exact words; she must not get the runbook."""
    hits = await _search(world, "alice", ROLLBACK_QUESTION, config)
    assert "rollback.md" not in hits
    assert set(hits) <= {"meals.md", "discounts.md"}


async def test_lexical_matches_any_term_not_all(world: World) -> None:
    hits = await _search(
        world, "alice", "reimbursable dinner limit", SearchConfig(mode=SearchMode.LEXICAL)
    )
    assert hits and hits[0] == "meals.md"  # "dinner" appears nowhere; OR semantics still match


async def test_vector_query_uses_the_partial_hnsw_index(world: World) -> None:
    async with reader_session(
        world.sessionmaker, tenant_id=world.tenant_id, user_id=world.users["bob"]
    ) as s:
        await s.execute(text("SET LOCAL enable_seqscan = off"))
        plan = "\n".join(
            row[0]
            for row in (
                await s.execute(
                    text(
                        "EXPLAIN SELECT chunk_id FROM chunk_embeddings "
                        "WHERE model = 'hashing-384' AND strategy = 'structure' "
                        "ORDER BY embedding::vector(384) <=> "
                        "CAST(:q AS vector(384)) LIMIT 5"
                    ),
                    {"q": str(HashingEmbedder().embed_query("rollback"))},
                )
            ).all()
        )
    assert index_name(MODEL, "structure") in plan


async def test_search_api(world: World, database_url: str, tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=SecretStr(database_url),
        storage_dir=tmp_path,
        ingest_queue=f"test.search.{uuid.uuid4().hex[:8]}",
        embedding_models=[MODEL],
        default_embedding_model=MODEL,
        reranker_model=None,
    )
    app = create_app(settings=settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as api,
    ):

        def headers(user: str) -> dict[str, str]:
            return {"X-Tenant-Id": str(world.tenant_id), "X-User-Id": str(world.users[user])}

        ok = await api.post("/v1/search", headers=headers("bob"), json={"query": ROLLBACK_QUESTION})
        assert ok.status_code == 200, ok.text
        body = ok.json()
        assert body["config"] == "structure · hybrid · hashing-384"
        assert body["hits"][0]["external_id"] == "rollback.md"
        assert body["hits"][0]["section"] == "Rollback"

        denied = await api.post(
            "/v1/search", headers=headers("alice"), json={"query": ROLLBACK_QUESTION}
        )
        assert "rollback.md" not in {h["external_id"] for h in denied.json()["hits"]}

        bad_model = await api.post(
            "/v1/search", headers=headers("bob"), json={"query": "x y", "model": "bge-base-en-v1.5"}
        )
        no_rerank = await api.post(
            "/v1/search", headers=headers("bob"), json={"query": "x y", "rerank": True}
        )
        assert bad_model.status_code == no_rerank.status_code == 422
