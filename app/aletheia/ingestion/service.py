"""Ingestion use cases.

Two steps, so the API can answer fast and heavy work happens in a worker:

1. ``register_document`` — store the original, upsert the document row and its ACL. Cheap.
   Re-registering identical bytes for a document that is already processed is a no-op.
2. ``process_document`` — parse, chunk with every strategy, replace the chunks atomically.
   Safe to run twice for the same job (duplicate delivery) and safe to run late (a newer
   version was registered meanwhile): both cases are detected and skipped.

``run_ingest_job`` wraps step 2 with failure handling; the worker and the corpus loader use it.
"""

import asyncio
import logging
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import PurePosixPath

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aletheia.infra.models import Chunk, Document, DocumentAcl, DocumentStatus, Group
from aletheia.infra.storage import BlobStore, blob_key, sha256_hex
from aletheia.infra.tenancy import ingest_session
from aletheia.ingestion.chunking import (
    CHUNKER_VERSION,
    ChunkDraft,
    ChunkingConfig,
    Strategy,
    chunk,
)
from aletheia.ingestion.parsing import (
    PARSER_VERSION,
    ParsedDocument,
    ParseError,
    UnsupportedFormatError,
    mime_type_for,
    parse,
)
from aletheia.retrieval.embeddings import Embedder
from aletheia.retrieval.indexing import embed_chunks

logger = logging.getLogger(__name__)

ALL_STRATEGIES: tuple[Strategy, ...] = tuple(Strategy)


def pipeline_version(config: ChunkingConfig | None = None) -> str:
    """Everything that determines a document's chunks besides its bytes (ADR-0014)."""
    c = config or ChunkingConfig()
    return (
        f"parser-{PARSER_VERSION}.chunker-{CHUNKER_VERSION}"
        f".max-{c.max_tokens}.ov-{c.overlap_tokens}"
    )


class EmptyAclError(ValueError):
    """A document nobody may read is a mistake, not a feature."""


class UnknownGroupsError(ValueError):
    def __init__(self, slugs: Sequence[str]) -> None:
        super().__init__(f"unknown groups: {', '.join(sorted(slugs))}")
        self.slugs = list(slugs)


class DocumentNotFoundError(LookupError):
    pass


class PermanentIngestError(Exception):
    """Retrying will not help (bad file); the document is marked failed."""


# ---------------------------------------------------------------- register


class Registration(StrEnum):
    CREATED = "created"
    UPDATED = "updated"  # new content, or a previous attempt did not finish
    REPROCESS = "reprocess"  # same content, processed by an older pipeline; still served
    UNCHANGED = "unchanged"


@dataclass(frozen=True)
class DocumentInput:
    source: str
    external_id: str  # stable id within the source; its extension selects the parser
    data: bytes
    acl: Sequence[str]  # group slugs


@dataclass(frozen=True)
class Registered:
    document_id: uuid.UUID
    outcome: Registration
    content_hash: str

    @property
    def needs_processing(self) -> bool:
        return self.outcome is not Registration.UNCHANGED


async def _resolve_groups(session: AsyncSession, slugs: Sequence[str]) -> list[uuid.UUID]:
    wanted = set(slugs)
    rows = (await session.execute(select(Group.slug, Group.id).where(Group.slug.in_(wanted)))).all()
    found = {slug: gid for slug, gid in rows}
    if missing := wanted - found.keys():
        raise UnknownGroupsError(sorted(missing))
    return [found[s] for s in sorted(wanted)]


async def register_document(
    session: AsyncSession,
    blob_store: BlobStore,
    *,
    tenant_id: uuid.UUID,
    document: DocumentInput,
    pipeline: str | None = None,
) -> Registered:
    """Must run inside ``ingest_session`` for ``tenant_id``.

    ``pipeline`` is the running :func:`pipeline_version`: identical bytes processed by another
    pipeline are re-processed, while the old chunks keep serving until the new ones are ready.
    ``None`` skips the check (content hash only).
    """
    if not document.acl:
        raise EmptyAclError("a document needs at least one group on its ACL")
    mime_type = mime_type_for(document.external_id)  # reject unsupported types before queueing
    group_ids = await _resolve_groups(session, document.acl)
    content_hash = sha256_hex(document.data)
    await blob_store.put(tenant_id, document.data)

    existing = await session.scalar(
        select(Document)
        .where(
            Document.tenant_id == tenant_id,
            Document.source == document.source,
            Document.external_id == document.external_id,
        )
        .with_for_update()
    )
    if existing is None:
        doc = Document(
            tenant_id=tenant_id,
            source=document.source,
            external_id=document.external_id,
            title=PurePosixPath(document.external_id).stem,
            mime_type=mime_type,
            content_hash=content_hash,
            byte_size=len(document.data),
            status=DocumentStatus.PENDING,
        )
        session.add(doc)
        await session.flush()
        outcome = Registration.CREATED
    elif existing.content_hash == content_hash and existing.status in (
        DocumentStatus.READY,
        DocumentStatus.FAILED,  # same bytes would fail the same way; retry via new content or DLQ
    ):
        current = pipeline is None or existing.pipeline == pipeline
        # A stale failure is retried too: the newer parser may succeed where the old one failed.
        doc, outcome = existing, Registration.UNCHANGED if current else Registration.REPROCESS
    else:
        doc = existing
        doc.mime_type = mime_type
        doc.content_hash = content_hash
        doc.byte_size = len(document.data)
        doc.status = DocumentStatus.PENDING
        doc.error = None
        outcome = Registration.UPDATED

    await session.execute(delete(DocumentAcl).where(DocumentAcl.document_id == doc.id))
    await session.execute(
        insert(DocumentAcl),
        [{"tenant_id": tenant_id, "document_id": doc.id, "group_id": g} for g in group_ids],
    )
    return Registered(document_id=doc.id, outcome=outcome, content_hash=content_hash)


# ---------------------------------------------------------------- process


class IngestJob(BaseModel):
    """Message body on the ingestion queue."""

    model_config = ConfigDict(frozen=True)

    tenant_id: uuid.UUID
    document_id: uuid.UUID
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class ProcessOutcome(StrEnum):
    PROCESSED = "processed"
    ALREADY_DONE = "already_done"  # duplicate delivery
    SUPERSEDED = "superseded"  # a newer version was registered; its own job handles it
    UNCHANGED_CHUNKS = "unchanged_chunks"  # re-processed; chunks and embeddings kept as they were


@dataclass(frozen=True)
class ProcessResult:
    outcome: ProcessOutcome
    chunks: dict[str, int] = field(default_factory=dict)


def _parse_and_chunk(
    data: bytes, filename: str, strategies: Sequence[Strategy], config: ChunkingConfig
) -> tuple[ParsedDocument, dict[Strategy, list[ChunkDraft]]]:
    parsed = parse(data, filename=filename)
    return parsed, {s: chunk(parsed.text, s, config) for s in strategies}


async def process_document(
    session: AsyncSession,
    *,
    job: IngestJob,
    data: bytes,
    strategies: Sequence[Strategy] = ALL_STRATEGIES,
    config: ChunkingConfig | None = None,
    parse_timeout: float = 60.0,
    embedders: Sequence[Embedder] = (),
) -> ProcessResult:
    """Must run inside ``ingest_session`` for ``job.tenant_id``."""
    doc = await session.get(Document, job.document_id, with_for_update=True)
    if doc is None:
        raise DocumentNotFoundError(str(job.document_id))
    if doc.content_hash != job.content_hash:
        return ProcessResult(ProcessOutcome.SUPERSEDED)
    version = pipeline_version(config)
    if doc.status == DocumentStatus.READY and doc.pipeline == version:
        return ProcessResult(ProcessOutcome.ALREADY_DONE)

    # CPU-bound and fed untrusted input: off the event loop, with a time limit.
    parsed, drafts = await asyncio.wait_for(
        asyncio.to_thread(
            _parse_and_chunk, data, doc.external_id, strategies, config or ChunkingConfig()
        ),
        timeout=parse_timeout,
    )

    rows = [
        {
            "tenant_id": doc.tenant_id,
            "document_id": doc.id,
            "strategy": strategy.value,
            "ordinal": ordinal,
            "section": d.section,
            "content": d.content,
            "char_start": d.char_start,
            "char_end": d.char_end,
            "token_count": d.token_count,
        }
        for strategy, ds in drafts.items()
        for ordinal, d in enumerate(ds)
    ]
    counts = {s.value: len(ds) for s, ds in drafts.items()}
    if await _same_chunks(session, doc.id, rows):
        # Re-processing produced identical chunks (e.g. only the title changed): keep the rows
        # and their embeddings — a parser bump must not cost a full re-embedding.
        _mark_ready(doc, parsed, version)
        return ProcessResult(ProcessOutcome.UNCHANGED_CHUNKS, counts)

    await session.execute(delete(Chunk).where(Chunk.document_id == doc.id))
    if rows:
        inserted = await session.execute(
            insert(Chunk).returning(Chunk.id, Chunk.strategy, Chunk.content, Chunk.section),
            rows,
        )
        to_embed = [
            {
                "id": cid,
                "tenant_id": doc.tenant_id,
                "document_id": doc.id,
                "strategy": st,
                "content": content,
                "section": section,
            }
            for cid, st, content, section in inserted.all()
        ]
        for embedder in embedders:
            await embed_chunks(session, embedder, to_embed)
    _mark_ready(doc, parsed, version)
    return ProcessResult(ProcessOutcome.PROCESSED, counts)


_CHUNK_KEY = ("strategy", "ordinal", "section", "content", "char_start", "char_end")


async def _same_chunks(
    session: AsyncSession, document_id: uuid.UUID, rows: Sequence[Mapping[str, object]]
) -> bool:
    existing = (
        await session.execute(
            select(
                Chunk.strategy,
                Chunk.ordinal,
                Chunk.section,
                Chunk.content,
                Chunk.char_start,
                Chunk.char_end,
            ).where(Chunk.document_id == document_id)
        )
    ).all()
    if not existing or len(existing) != len(rows):
        return False
    return {tuple(r) for r in existing} == {tuple(row[k] for k in _CHUNK_KEY) for row in rows}


def _mark_ready(doc: Document, parsed: ParsedDocument, version: str) -> None:
    doc.title = parsed.title[:500]
    doc.status = DocumentStatus.READY
    doc.error = None
    doc.pipeline = version


async def _mark_failed(
    sessionmaker: async_sessionmaker[AsyncSession],
    job: IngestJob,
    error: str,
    pipeline: str | None = None,
) -> None:
    try:
        async with ingest_session(sessionmaker, tenant_id=job.tenant_id) as session:
            doc = await session.get(Document, job.document_id, with_for_update=True)
            if doc is not None and doc.content_hash == job.content_hash:
                doc.status = DocumentStatus.FAILED
                doc.error = error[:1000]
                doc.pipeline = pipeline
    except Exception:
        logger.exception(
            "could not mark document failed", extra={"document_id": str(job.document_id)}
        )


async def run_ingest_job(
    sessionmaker: async_sessionmaker[AsyncSession],
    blob_store: BlobStore,
    job: IngestJob,
    *,
    strategies: Sequence[Strategy] = ALL_STRATEGIES,
    config: ChunkingConfig | None = None,
    parse_timeout: float = 60.0,
    embedders: Sequence[Embedder] = (),
) -> ProcessResult:
    """Process one job. Raises ``PermanentIngestError`` for bad input (document marked failed);
    any other exception is transient or a bug, and is re-raised after marking the document."""
    try:
        data = await blob_store.get(blob_key(job.tenant_id, job.content_hash))
        async with ingest_session(sessionmaker, tenant_id=job.tenant_id) as session:
            return await process_document(
                session,
                job=job,
                data=data,
                strategies=strategies,
                config=config,
                parse_timeout=parse_timeout,
                embedders=embedders,
            )
    except (ParseError, UnsupportedFormatError, TimeoutError) as exc:
        reason = "parsing timed out" if isinstance(exc, TimeoutError) else str(exc)
        # Recording the pipeline makes the failure final for this version: re-registering the
        # same bytes is a no-op until the parser changes.
        await _mark_failed(sessionmaker, job, reason, pipeline_version(config))
        raise PermanentIngestError(reason) from exc
    except Exception as exc:
        await _mark_failed(sessionmaker, job, f"internal error: {type(exc).__name__}")
        raise
