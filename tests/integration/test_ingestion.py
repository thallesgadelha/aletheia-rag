"""Ingestion against real Postgres and RabbitMQ: service semantics and the full API → queue →
worker → reader path."""

import uuid
from dataclasses import dataclass
from pathlib import Path

import aio_pika
import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from aletheia.admin.bootstrap import ensure_tenant, ensure_user
from aletheia.core.config import Settings
from aletheia.infra.database import create_engine, create_sessionmaker
from aletheia.infra.messaging import declare_ingest_topology, publish_ingest_job
from aletheia.infra.models import Chunk, Document, DocumentStatus
from aletheia.infra.storage import LocalBlobStore
from aletheia.infra.tenancy import ingest_session, reader_session
from aletheia.ingestion.chunking import ChunkingConfig
from aletheia.ingestion.parsing import UnsupportedFormatError
from aletheia.ingestion.service import (
    DocumentInput,
    EmptyAclError,
    IngestJob,
    PermanentIngestError,
    ProcessOutcome,
    Registered,
    Registration,
    UnknownGroupsError,
    pipeline_version,
    register_document,
    run_ingest_job,
)
from aletheia.main import create_app
from aletheia.retrieval.embeddings import HashingEmbedder
from aletheia.worker import IngestHandler

pytestmark = pytest.mark.integration

V1 = (
    b"# Deal desk\n\nQuotes expire after 30 days.\n\n"
    b"## Approvals\n\nDiscounts over 20% need the CRO."
)
V2 = b"# Deal desk\n\nQuotes expire after 45 days."


@dataclass
class Acme:
    tenant_id: uuid.UUID
    users: dict[str, uuid.UUID]
    sessionmaker: async_sessionmaker[AsyncSession]
    blobs: LocalBlobStore


@pytest.fixture
async def acme(
    owner_engine: AsyncEngine, sessionmaker: async_sessionmaker[AsyncSession], tmp_path: Path
) -> Acme:
    async with owner_engine.begin() as conn:
        await conn.execute(text("TRUNCATE tenants CASCADE"))
        tenant_id = await ensure_tenant(conn, "acme", "Acme")
        users = {
            "alice": await ensure_user(
                conn, tenant_id, email="alice@acme.test", display_name="Alice", groups=["sales"]
            ),
            "bob": await ensure_user(
                conn, tenant_id, email="bob@acme.test", display_name="Bob", groups=["engineering"]
            ),
        }
    return Acme(tenant_id, users, sessionmaker, LocalBlobStore(tmp_path / "blobs"))


async def _register(
    acme: Acme,
    data: bytes,
    acl: list[str] | None = None,
    name: str = "deal.md",
    pipeline: str | None = None,
) -> Registered:
    async with ingest_session(acme.sessionmaker, tenant_id=acme.tenant_id) as s:
        return await register_document(
            s,
            acme.blobs,
            tenant_id=acme.tenant_id,
            document=DocumentInput(
                source="test",
                external_id=name,
                data=data,
                acl=acl if acl is not None else ["sales"],
            ),
            pipeline=pipeline,
        )


def _job(acme: Acme, registered: Registered) -> IngestJob:
    return IngestJob(
        tenant_id=acme.tenant_id,
        document_id=registered.document_id,
        content_hash=registered.content_hash,
    )


async def _chunks(acme: Acme) -> list[tuple[str, str]]:
    async with ingest_session(acme.sessionmaker, tenant_id=acme.tenant_id) as s:
        rows = await s.execute(
            select(Chunk.strategy, Chunk.content).order_by(Chunk.strategy, Chunk.ordinal)
        )
        return [(st, c) for st, c in rows.all()]


# ------------------------------------------------------------------ service


async def test_new_document_is_chunked_with_every_strategy_and_respects_acl(acme: Acme) -> None:
    registered = await _register(acme, V1)
    result = await run_ingest_job(acme.sessionmaker, acme.blobs, _job(acme, registered))

    assert registered.outcome is Registration.CREATED
    assert result.outcome is ProcessOutcome.PROCESSED
    assert set(result.chunks) == {"fixed", "recursive", "structure"}

    for user, visible in (("alice", True), ("bob", False)):
        async with reader_session(
            acme.sessionmaker, tenant_id=acme.tenant_id, user_id=acme.users[user]
        ) as s:
            doc = await s.get(Document, registered.document_id)
            n_chunks = len((await s.scalars(select(Chunk.id))).all())
        assert (doc is not None) is visible
        assert (n_chunks == sum(result.chunks.values())) is visible
        assert (n_chunks == 0) is not visible


async def test_identical_bytes_are_a_no_op(acme: Acme) -> None:
    first = await _register(acme, V1)
    await run_ingest_job(acme.sessionmaker, acme.blobs, _job(acme, first))
    before = await _chunks(acme)

    again = await _register(acme, V1)

    assert again.outcome is Registration.UNCHANGED
    assert not again.needs_processing
    assert await _chunks(acme) == before


async def _stale(acme: Acme, document_id: uuid.UUID) -> None:
    """Pretend an older pipeline produced this document's chunks."""
    async with ingest_session(acme.sessionmaker, tenant_id=acme.tenant_id) as s:
        doc = await s.get(Document, document_id)
        assert doc is not None
        doc.pipeline = "parser-1.chunker-1.max-256.ov-32"


async def _embedding_ids(acme: Acme) -> set[uuid.UUID]:
    async with ingest_session(acme.sessionmaker, tenant_id=acme.tenant_id) as s:
        rows = await s.execute(text("SELECT chunk_id FROM chunk_embeddings"))
        return {r[0] for r in rows.all()}


async def test_processing_records_the_pipeline_and_same_pipeline_is_a_no_op(acme: Acme) -> None:
    current = pipeline_version()
    first = await _register(acme, V1, pipeline=current)
    await run_ingest_job(acme.sessionmaker, acme.blobs, _job(acme, first))
    async with ingest_session(acme.sessionmaker, tenant_id=acme.tenant_id) as s:
        doc = await s.get(Document, first.document_id)
        assert doc is not None and doc.pipeline == current

    again = await _register(acme, V1, pipeline=current)
    assert again.outcome is Registration.UNCHANGED


async def test_stale_pipeline_reprocesses_and_keeps_identical_chunks_and_embeddings(
    acme: Acme,
) -> None:
    first = await _register(acme, V1)
    await run_ingest_job(
        acme.sessionmaker, acme.blobs, _job(acme, first), embedders=[HashingEmbedder()]
    )
    embedded = await _embedding_ids(acme)
    await _stale(acme, first.document_id)

    again = await _register(acme, V1, pipeline=pipeline_version())
    async with ingest_session(acme.sessionmaker, tenant_id=acme.tenant_id) as s:
        served = await s.get(Document, first.document_id)
        assert served is not None and served.status == DocumentStatus.READY  # still served
    result = await run_ingest_job(acme.sessionmaker, acme.blobs, _job(acme, again))

    assert again.outcome is Registration.REPROCESS and again.needs_processing
    assert result.outcome is ProcessOutcome.UNCHANGED_CHUNKS
    assert await _embedding_ids(acme) == embedded  # nothing to re-embed


async def test_changed_chunking_settings_rebuild_the_chunks(acme: Acme) -> None:
    first = await _register(acme, V1)
    await run_ingest_job(acme.sessionmaker, acme.blobs, _job(acme, first))
    smaller = ChunkingConfig(max_tokens=8, overlap_tokens=2)

    again = await _register(acme, V1, pipeline=pipeline_version(smaller))
    result = await run_ingest_job(acme.sessionmaker, acme.blobs, _job(acme, again), config=smaller)

    assert again.outcome is Registration.REPROCESS
    assert result.outcome is ProcessOutcome.PROCESSED


async def test_new_version_replaces_chunks(acme: Acme) -> None:
    v1 = await _register(acme, V1)
    await run_ingest_job(acme.sessionmaker, acme.blobs, _job(acme, v1))

    v2 = await _register(acme, V2)
    await run_ingest_job(acme.sessionmaker, acme.blobs, _job(acme, v2))

    assert v2.outcome is Registration.UPDATED
    assert v2.document_id == v1.document_id
    contents = " ".join(c for _, c in await _chunks(acme))
    assert "45 days" in contents and "30 days" not in contents and "CRO" not in contents


async def test_late_and_duplicate_jobs_are_skipped(acme: Acme) -> None:
    v1 = await _register(acme, V1)
    v2 = await _register(acme, V2)  # registered before v1's job ran

    late = await run_ingest_job(acme.sessionmaker, acme.blobs, _job(acme, v1))
    current = await run_ingest_job(acme.sessionmaker, acme.blobs, _job(acme, v2))
    duplicate = await run_ingest_job(acme.sessionmaker, acme.blobs, _job(acme, v2))

    assert late.outcome is ProcessOutcome.SUPERSEDED
    assert current.outcome is ProcessOutcome.PROCESSED
    assert duplicate.outcome is ProcessOutcome.ALREADY_DONE
    assert "45 days" in " ".join(c for _, c in await _chunks(acme))


async def test_unparseable_file_fails_permanently_with_a_reason(acme: Acme) -> None:
    registered = await _register(acme, b"%PDF-1.4 not really", name="broken.pdf")

    with pytest.raises(PermanentIngestError):
        await run_ingest_job(acme.sessionmaker, acme.blobs, _job(acme, registered))

    async with ingest_session(acme.sessionmaker, tenant_id=acme.tenant_id) as s:
        doc = await s.get_one(Document, registered.document_id)
    assert doc.status == DocumentStatus.FAILED
    assert doc.error is not None and "pdf" in doc.error
    # Same bytes again: no pointless retry.
    assert (await _register(acme, b"%PDF-1.4 not really", name="broken.pdf")).outcome is (
        Registration.UNCHANGED
    )


@pytest.mark.parametrize(
    ("acl", "name", "error"),
    [
        ([], "a.md", EmptyAclError),
        (["sales", "spies"], "a.md", UnknownGroupsError),
        (["sales"], "a.exe", UnsupportedFormatError),
    ],
)
async def test_invalid_registrations_are_rejected_before_anything_is_written(
    acme: Acme, acl: list[str], name: str, error: type[Exception]
) -> None:
    with pytest.raises(error):
        await _register(acme, V1, acl=acl, name=name)

    async with ingest_session(acme.sessionmaker, tenant_id=acme.tenant_id) as s:
        assert (await s.scalars(select(Document.id))).all() == []


# ------------------------------------------------------------------ API → queue → worker


def _headers(acme: Acme, user: str) -> dict[str, str]:
    return {"X-Tenant-Id": str(acme.tenant_id), "X-User-Id": str(acme.users[user])}


async def _worker_take_one(settings: Settings) -> None:
    """Run the real worker handler on exactly one message from the test queue."""
    engine = create_engine(settings)
    handler = IngestHandler(
        create_sessionmaker(engine), LocalBlobStore(settings.storage_dir), settings
    )
    connection = await aio_pika.connect(settings.rabbitmq_url.get_secret_value())
    try:
        channel = await connection.channel()
        queue = await declare_ingest_topology(channel, settings.ingest_queue)
        message = await queue.get(timeout=5, fail=True)
        assert message is not None
        await handler(message)
    finally:
        await connection.close()
        await engine.dispose()


async def _delete_topology(settings: Settings) -> int:
    """Delete the test queues; returns how many messages were dead-lettered."""
    connection = await aio_pika.connect(settings.rabbitmq_url.get_secret_value())
    try:
        channel = await connection.channel()
        dlq = await channel.declare_queue(f"{settings.ingest_queue}.dlq", passive=True)
        dead = dlq.declaration_result.message_count or 0
        await channel.queue_delete(settings.ingest_queue)
        await channel.queue_delete(f"{settings.ingest_queue}.dlq")
        await channel.exchange_delete(f"{settings.ingest_queue}.dlx")
        return dead
    finally:
        await connection.close()


@pytest.fixture
def api_settings(database_url: str, tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        env="test",
        database_url=SecretStr(database_url),
        storage_dir=tmp_path / "api-blobs",
        ingest_queue=f"test.ingest.{uuid.uuid4().hex[:8]}",
        embedding_models=["hashing-384"],
        default_embedding_model="hashing-384",
        reranker_model=None,
    )


async def test_upload_is_processed_by_the_worker_and_read_with_acl(
    acme: Acme, api_settings: Settings
) -> None:
    app = create_app(settings=api_settings)
    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as api,
        ):
            upload = await api.post(
                "/v1/documents",
                headers=_headers(acme, "alice"),
                files={"file": ("deal-desk.md", V1, "text/markdown")},
                data={"acl": ["sales"]},
            )
            assert upload.status_code == 202, upload.text
            body = upload.json()
            assert body["outcome"] == "created" and body["queued"] is True
            url = f"/v1/documents/{body['document_id']}"

            assert (await api.get(url, headers=_headers(acme, "alice"))).json()[
                "status"
            ] == "pending"

            await _worker_take_one(api_settings)

            seen = (await api.get(url, headers=_headers(acme, "alice"))).json()
            assert seen["status"] == "ready"
            assert seen["title"] == "Deal desk"
            assert set(seen["chunks"]) == {"fixed", "recursive", "structure"}

            # Not in the ACL: indistinguishable from a missing document.
            assert (await api.get(url, headers=_headers(acme, "bob"))).status_code == 404

            again = await api.post(
                "/v1/documents",
                headers=_headers(acme, "alice"),
                files={"file": ("deal-desk.md", V1, "text/markdown")},
                data={"acl": ["sales"]},
            )
            assert again.json() == {**body, "outcome": "unchanged", "queued": False}
    finally:
        assert await _delete_topology(api_settings) == 0


async def test_upload_guards(acme: Acme, api_settings: Settings) -> None:
    app = create_app(settings=api_settings)
    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as api,
        ):

            async def post(user: str | None, name: str, acl: list[str]) -> int:
                response = await api.post(
                    "/v1/documents",
                    headers=_headers(acme, user) if user else {},
                    files={"file": (name, V1)},
                    data={"acl": acl},
                )
                return response.status_code

            assert await post(None, "a.md", ["sales"]) == 401
            assert await post("bob", "a.md", ["sales"]) == 403  # bob is not in sales
            assert await post("alice", "a.exe", ["sales"]) == 415
            assert await post("alice", "a.md", ["   "]) == 422
    finally:
        await _delete_topology(api_settings)


async def test_unexpected_failures_are_dead_lettered(acme: Acme, api_settings: Settings) -> None:
    connection = await aio_pika.connect(api_settings.rabbitmq_url.get_secret_value())
    try:
        channel = await connection.channel()
        await declare_ingest_topology(channel, api_settings.ingest_queue)
        await publish_ingest_job(
            channel,
            api_settings.ingest_queue,
            IngestJob(tenant_id=acme.tenant_id, document_id=uuid.uuid4(), content_hash="a" * 64),
        )
    finally:
        await connection.close()

    await _worker_take_one(api_settings)  # blob does not exist → unexpected → reject

    assert await _delete_topology(api_settings) == 1
