import uuid
from pathlib import Path

import httpx2
import pytest
from pydantic import SecretStr

from aletheia.core.config import Settings
from aletheia.main import create_app
from tests.integration.scenario import MODEL, World

pytestmark = pytest.mark.integration


def _settings(database_url: str, tmp_path: Path, env: str = "test") -> Settings:
    return Settings(
        _env_file=None,
        env=env,
        database_url=SecretStr(database_url),
        storage_dir=tmp_path,
        ingest_queue=f"test.identity.{uuid.uuid4().hex[:8]}",
        embedding_models=[MODEL],
        default_embedding_model=MODEL,
        reranker_model=None,
        llm_provider="extractive",
    )


async def _get(
    settings: Settings, path: str, headers: dict[str, str] | None = None
) -> httpx2.Response:
    app = create_app(settings=settings)
    async with app.router.lifespan_context(app):
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://t") as api:
            return await api.get(path, headers=headers or {})


def _h(world: World, user: str) -> dict[str, str]:
    return {"X-Tenant-Id": str(world.tenant_id), "X-User-Id": str(world.users[user])}


async def test_me_returns_groups_seen_through_rls(
    world: World, database_url: str, tmp_path: Path
) -> None:
    body = (await _get(_settings(database_url, tmp_path), "/v1/me", _h(world, "alice"))).json()
    assert body["groups"] == ["all-employees", "sales"]


async def test_document_list_respects_acl(world: World, database_url: str, tmp_path: Path) -> None:
    settings = _settings(database_url, tmp_path)
    alice = {
        d["external_id"] for d in (await _get(settings, "/v1/documents", _h(world, "alice"))).json()
    }
    bob = {
        d["external_id"] for d in (await _get(settings, "/v1/documents", _h(world, "bob"))).json()
    }

    assert alice == {"meals.md", "discounts.md"}
    assert bob == {"meals.md", "rollback.md"}


async def test_dev_identities_lists_personas_only_in_dev(
    world: World, database_url: str, tmp_path: Path
) -> None:
    dev = await _get(_settings(database_url, tmp_path), "/v1/dev/identities")
    (tenant,) = dev.json()
    assert tenant["slug"] == "acme"
    assert {u["email"]: u["groups"] for u in tenant["users"]} == {
        "alice@acme.test": ["all-employees", "sales"],
        "bob@acme.test": ["all-employees", "engineering"],
    }

    prod = await _get(_settings(database_url, tmp_path, env="production"), "/v1/dev/identities")
    assert prod.status_code == 404
