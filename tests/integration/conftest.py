"""Integration fixtures: a throwaway database per test session, migrated to head.

The database is created next to the one in ALETHEIA_DATABASE_URL (same server, same login),
migrated up, and on teardown migrated back down to base before being dropped — so every run
also exercises the downgrade path.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.ext.asyncio import create_async_engine as _create_async_engine

from aletheia.core.config import Settings
from tests.integration.scenario import World, seed_world

REPO_ROOT = Path(__file__).resolve().parents[2]


def _alembic_config(url: str) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.attributes["database_url"] = url
    cfg.attributes["configure_logger"] = False
    return cfg


async def _run_admin(url: str, sql: str) -> None:
    engine = _create_async_engine(url, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as conn:
            await conn.execute(text(sql))
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    base = make_url(Settings().database_url.get_secret_value())
    name = f"aletheia_test_{uuid.uuid4().hex[:10]}"
    admin_url = base.set(database="postgres").render_as_string(hide_password=False)
    url = base.set(database=name).render_as_string(hide_password=False)

    asyncio.run(_run_admin(admin_url, f'CREATE DATABASE "{name}"'))
    try:
        command.upgrade(_alembic_config(url), "head")
        yield url
        command.downgrade(_alembic_config(url), "base")
    finally:
        asyncio.run(_run_admin(admin_url, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


@pytest.fixture
async def owner_engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    """Connects as the login (owner) role: used only to seed and inspect, never by app code."""
    engine = _create_async_engine(database_url)
    yield engine
    await engine.dispose()


@pytest.fixture
def sessionmaker(owner_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(owner_engine, expire_on_commit=False)


@pytest.fixture
async def world(
    owner_engine: AsyncEngine, sessionmaker: async_sessionmaker[AsyncSession], tmp_path: Path
) -> World:
    return await seed_world(owner_engine, sessionmaker, tmp_path)
