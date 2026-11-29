"""Document upload and status."""

import uuid
from datetime import datetime
from pathlib import PurePosixPath
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Query, Request, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import func, select

from aletheia.api.auth import CurrentPrincipal
from aletheia.infra.messaging import publish_ingest_job
from aletheia.infra.models import Chunk, Document, Group, GroupMembership
from aletheia.infra.tenancy import ingest_session, reader_session
from aletheia.ingestion.chunking import ChunkingConfig
from aletheia.ingestion.parsing import UnsupportedFormatError
from aletheia.ingestion.service import (
    DocumentInput,
    IngestJob,
    Registration,
    UnknownGroupsError,
    pipeline_version,
    register_document,
)

router = APIRouter(prefix="/v1/documents", tags=["documents"])

UPLOAD_SOURCE = "upload"
_READ_SIZE = 1024 * 1024


class UploadAccepted(BaseModel):
    document_id: uuid.UUID
    outcome: Registration
    queued: bool


class DocumentView(BaseModel):
    id: uuid.UUID
    title: str
    source: str
    external_id: str
    mime_type: str
    byte_size: int
    status: str
    error: str | None
    created_at: datetime
    updated_at: datetime
    chunks: dict[str, int]


async def _read_limited(file: UploadFile, limit: int) -> bytes:
    parts: list[bytes] = []
    size = 0
    while chunk := await file.read(_READ_SIZE):
        size += len(chunk)
        if size > limit:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"file exceeds {limit} bytes")
        parts.append(chunk)
    return b"".join(parts)


@router.post("", status_code=status.HTTP_202_ACCEPTED, response_model=UploadAccepted)
async def upload_document(
    request: Request,
    principal: CurrentPrincipal,
    file: UploadFile,
    acl: Annotated[list[str], Form(description="Group slugs allowed to read the document")],
) -> UploadAccepted:
    state = request.app.state
    filename = PurePosixPath(file.filename or "").name
    if not filename:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "file needs a name")
    acl_groups = sorted({g.strip() for g in acl if g.strip()})
    if not acl_groups:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "acl needs at least one group")
    data = await _read_limited(file, state.settings.max_upload_bytes)

    async with ingest_session(state.sessionmaker, tenant_id=principal.tenant_id) as session:
        # You can only share a document with groups you belong to. Otherwise anyone could plant
        # content (including prompt-injection payloads) into another team's answers.
        own_groups = set(
            (
                await session.scalars(
                    select(Group.slug)
                    .join(GroupMembership, GroupMembership.group_id == Group.id)
                    .where(GroupMembership.user_id == principal.user_id)
                )
            ).all()
        )
        if not own_groups:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "unknown user for this tenant")
        if foreign := [g for g in acl_groups if g not in own_groups]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"not a member of: {', '.join(foreign)}")
        try:
            registered = await register_document(
                session,
                state.blob_store,
                tenant_id=principal.tenant_id,
                document=DocumentInput(
                    source=UPLOAD_SOURCE, external_id=filename, data=data, acl=acl_groups
                ),
                pipeline=pipeline_version(
                    ChunkingConfig(
                        state.settings.chunk_max_tokens, state.settings.chunk_overlap_tokens
                    )
                ),
            )
        except UnsupportedFormatError as exc:
            raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc)) from exc
        except UnknownGroupsError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    # Published after the registration commits, so the worker always finds the row.
    # If publishing fails the document stays "pending" and re-uploading the file retries it.
    if registered.needs_processing:
        await publish_ingest_job(
            state.publisher_channel,
            state.settings.ingest_queue,
            IngestJob(
                tenant_id=principal.tenant_id,
                document_id=registered.document_id,
                content_hash=registered.content_hash,
            ),
        )
    return UploadAccepted(
        document_id=registered.document_id,
        outcome=registered.outcome,
        queued=registered.needs_processing,
    )


class DocumentSummary(BaseModel):
    id: uuid.UUID
    title: str
    source: str
    external_id: str
    status: str
    error: str | None
    updated_at: datetime


@router.get("", response_model=list[DocumentSummary])
async def list_documents(
    request: Request,
    principal: CurrentPrincipal,
    source: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[DocumentSummary]:
    """Documents this user may read, most recently updated first."""
    stmt = select(Document).order_by(Document.updated_at.desc()).limit(limit)
    if source:
        stmt = stmt.where(Document.source == source)
    async with reader_session(
        request.app.state.sessionmaker,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
    ) as session:
        docs = (await session.scalars(stmt)).all()
    return [
        DocumentSummary(
            id=d.id,
            title=d.title,
            source=d.source,
            external_id=d.external_id,
            status=d.status,
            error=d.error,
            updated_at=d.updated_at,
        )
        for d in docs
    ]


@router.get("/{document_id}", response_model=DocumentView)
async def get_document(
    request: Request, principal: CurrentPrincipal, document_id: uuid.UUID
) -> DocumentView:
    async with reader_session(
        request.app.state.sessionmaker,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
    ) as session:
        doc = await session.get(Document, document_id)
        if doc is None:  # missing and forbidden look the same: no existence oracle
            raise HTTPException(status.HTTP_404_NOT_FOUND, "document not found")
        counts = (
            await session.execute(
                select(Chunk.strategy, func.count())
                .where(Chunk.document_id == document_id)
                .group_by(Chunk.strategy)
            )
        ).all()
    return DocumentView(
        id=doc.id,
        title=doc.title,
        source=doc.source,
        external_id=doc.external_id,
        mime_type=doc.mime_type,
        byte_size=doc.byte_size,
        status=doc.status,
        error=doc.error,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        chunks={strategy: n for strategy, n in counts},
    )
