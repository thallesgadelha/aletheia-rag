"""Shared integration scenario: tenant "acme", alice (sales), bob (engineering), three small
documents with different ACLs, ingested and embedded with the hashing embedder."""

import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from aletheia.admin.bootstrap import ensure_tenant, ensure_user
from aletheia.infra.storage import LocalBlobStore
from aletheia.infra.tenancy import ingest_session
from aletheia.ingestion.chunking import Strategy
from aletheia.ingestion.service import DocumentInput, IngestJob, register_document, run_ingest_job
from aletheia.retrieval.embeddings import HashingEmbedder
from aletheia.retrieval.indexes import ensure_vector_index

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


async def seed_world(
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
