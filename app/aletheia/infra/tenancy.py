"""Tenant-scoped database sessions.

Application code never touches tenant data with the login role directly. Each unit of work runs
in a transaction that first assumes a restricted role and sets the request context; Postgres
Row-Level Security does the rest (see ADR-0006 and migration 0003).

    async with reader_session(sessionmaker, tenant_id=t, user_id=u) as session:
        ...  # only documents/chunks this user may read, only in this tenant

    async with ingest_session(sessionmaker, tenant_id=t) as session:
        ...  # full CRUD, but only inside this tenant
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from enum import StrEnum

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


class DbRole(StrEnum):
    READER = "aletheia_reader"
    INGEST = "aletheia_ingest"


@asynccontextmanager
async def _scoped_session(
    sessionmaker: async_sessionmaker[AsyncSession],
    role: DbRole,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID | None,
) -> AsyncIterator[AsyncSession]:
    async with sessionmaker() as session, session.begin():
        # SET ROLE cannot take bind parameters; the value comes from a closed enum, never input.
        await session.execute(text(f"SET LOCAL ROLE {DbRole(role).value}"))
        # set_config(..., is_local => true) scopes the value to this transaction, so a pooled
        # connection never carries one request's context into the next.
        await session.execute(select(func.set_config("app.tenant_id", str(tenant_id), True)))
        if user_id is not None:
            await session.execute(select(func.set_config("app.user_id", str(user_id), True)))
        yield session


@asynccontextmanager
async def reader_session(
    sessionmaker: async_sessionmaker[AsyncSession],
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
) -> AsyncIterator[AsyncSession]:
    """Read-only session that sees only what ``user_id`` may read inside ``tenant_id``."""
    async with _scoped_session(sessionmaker, DbRole.READER, tenant_id, user_id) as session:
        yield session


@asynccontextmanager
async def ingest_session(
    sessionmaker: async_sessionmaker[AsyncSession],
    *,
    tenant_id: uuid.UUID,
) -> AsyncIterator[AsyncSession]:
    """Read-write session confined to ``tenant_id`` (ingestion, admin)."""
    async with _scoped_session(sessionmaker, DbRole.INGEST, tenant_id, None) as session:
        yield session
