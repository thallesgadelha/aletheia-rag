"""Row-Level Security: what each role can see and do, proven against a real Postgres.

World (two tenants):

    acme   groups: all-employees, sales, engineering
           users:  alice (sales), bob (engineering), dana (no extra groups)
           docs:   handbook (all-employees) · playbook (sales) · runbook (engineering)
                   orphan (no ACL at all)
    globex groups: all-employees · users: carol · docs: globex-handbook (all-employees)
"""

import uuid
from dataclasses import dataclass, field
from typing import TypedDict

import pytest
from sqlalchemy import func, insert, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from aletheia.infra.models import (
    EVERYONE_GROUP,
    Chunk,
    Document,
    DocumentAcl,
    Group,
    GroupMembership,
    Tenant,
    User,
)
from aletheia.infra.tenancy import ingest_session, reader_session

pytestmark = pytest.mark.integration


@dataclass
class World:
    tenants: dict[str, uuid.UUID] = field(default_factory=dict)
    groups: dict[str, uuid.UUID] = field(default_factory=dict)  # "tenant/slug"
    users: dict[str, uuid.UUID] = field(default_factory=dict)
    docs: dict[str, uuid.UUID] = field(default_factory=dict)


class _TenantSpec(TypedDict):
    groups: list[str]
    users: dict[str, list[str]]  # user -> groups besides all-employees
    docs: dict[str, list[str]]  # document -> ACL groups


async def _seed(engine: AsyncEngine) -> World:
    w = World()
    spec: dict[str, _TenantSpec] = {
        "acme": {
            "groups": [EVERYONE_GROUP, "sales", "engineering"],
            "users": {"alice": ["sales"], "bob": ["engineering"], "dana": []},
            "docs": {
                "handbook": [EVERYONE_GROUP],
                "playbook": ["sales"],
                "runbook": ["engineering"],
                "orphan": [],
            },
        },
        "globex": {
            "groups": [EVERYONE_GROUP],
            "users": {"carol": []},
            "docs": {"globex-handbook": [EVERYONE_GROUP]},
        },
    }
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE tenants CASCADE"))
        for tenant, t in spec.items():
            tid = w.tenants[tenant] = uuid.uuid4()
            await conn.execute(insert(Tenant).values(id=tid, slug=tenant, name=tenant.title()))
            for slug in t["groups"]:
                gid = w.groups[f"{tenant}/{slug}"] = uuid.uuid4()
                await conn.execute(
                    insert(Group).values(id=gid, tenant_id=tid, slug=slug, name=slug)
                )
            for user, extra_groups in t["users"].items():
                uid = w.users[user] = uuid.uuid4()
                await conn.execute(
                    insert(User).values(
                        id=uid, tenant_id=tid, email=f"{user}@{tenant}.test", display_name=user
                    )
                )
                for slug in [EVERYONE_GROUP, *extra_groups]:
                    await conn.execute(
                        insert(GroupMembership).values(
                            tenant_id=tid, group_id=w.groups[f"{tenant}/{slug}"], user_id=uid
                        )
                    )
            for doc, acl in t["docs"].items():
                did = w.docs[doc] = uuid.uuid4()
                await conn.execute(
                    insert(Document).values(
                        id=did,
                        tenant_id=tid,
                        source="test",
                        external_id=doc,
                        title=doc,
                        mime_type="text/markdown",
                        content_hash="0" * 64,
                        byte_size=1,
                    )
                )
                await conn.execute(
                    insert(Chunk).values(
                        tenant_id=tid,
                        document_id=did,
                        strategy="fixed",
                        ordinal=0,
                        section=doc,
                        content=f"{doc}: how we deploy and roll back changes safely",
                        char_start=0,
                        char_end=10,
                        token_count=10,
                    )
                )
                for slug in acl:
                    await conn.execute(
                        insert(DocumentAcl).values(
                            tenant_id=tid, document_id=did, group_id=w.groups[f"{tenant}/{slug}"]
                        )
                    )
    return w


@pytest.fixture
async def world(owner_engine: AsyncEngine) -> World:
    return await _seed(owner_engine)


async def _visible_docs(session: AsyncSession) -> set[str]:
    return set((await session.scalars(select(Document.external_id))).all())


async def _visible_chunk_docs(session: AsyncSession) -> set[str]:
    rows = await session.scalars(
        select(Document.external_id).join(Chunk, Chunk.document_id == Document.id)
    )
    return set(rows.all())


# ------------------------------------------------------------------ reader: document ACL


@pytest.mark.parametrize(
    ("user", "expected"),
    [
        ("alice", {"handbook", "playbook"}),
        ("bob", {"handbook", "runbook"}),
        ("dana", {"handbook"}),
    ],
)
async def test_reader_sees_exactly_what_its_groups_allow(
    sessionmaker: async_sessionmaker[AsyncSession], world: World, user: str, expected: set[str]
) -> None:
    async with reader_session(
        sessionmaker, tenant_id=world.tenants["acme"], user_id=world.users[user]
    ) as s:
        assert await _visible_docs(s) == expected
        assert await _visible_chunk_docs(s) == expected


async def test_chunks_are_filtered_even_when_queried_alone(
    sessionmaker: async_sessionmaker[AsyncSession], world: World
) -> None:
    """Retrieval queries hit chunks directly; the ACL must hold without joining documents."""
    async with reader_session(
        sessionmaker, tenant_id=world.tenants["acme"], user_id=world.users["alice"]
    ) as s:
        doc_ids = set((await s.scalars(select(Chunk.document_id))).all())

    assert doc_ids == {world.docs["handbook"], world.docs["playbook"]}


async def test_document_without_acl_is_invisible_to_every_reader(
    sessionmaker: async_sessionmaker[AsyncSession], world: World
) -> None:
    for user in ("alice", "bob", "dana"):
        async with reader_session(
            sessionmaker, tenant_id=world.tenants["acme"], user_id=world.users[user]
        ) as s:
            assert "orphan" not in await _visible_docs(s)


# ------------------------------------------------------------------ tenant isolation


async def test_user_from_another_tenant_sees_nothing(
    sessionmaker: async_sessionmaker[AsyncSession], world: World
) -> None:
    """A globex user id inside an acme context matches no membership: nothing is visible."""
    async with reader_session(
        sessionmaker, tenant_id=world.tenants["acme"], user_id=world.users["carol"]
    ) as s:
        assert await _visible_docs(s) == set()

    async with reader_session(
        sessionmaker, tenant_id=world.tenants["globex"], user_id=world.users["alice"]
    ) as s:
        assert await _visible_docs(s) == set()


async def test_ingest_is_confined_to_its_tenant(
    sessionmaker: async_sessionmaker[AsyncSession], world: World
) -> None:
    async with ingest_session(sessionmaker, tenant_id=world.tenants["acme"]) as s:
        assert await _visible_docs(s) == {"handbook", "playbook", "runbook", "orphan"}
        tenants = set((await s.scalars(select(Tenant.slug))).all())

    assert tenants == {"acme"}


async def test_ingest_cannot_write_into_another_tenant(
    sessionmaker: async_sessionmaker[AsyncSession], world: World
) -> None:
    with pytest.raises(DBAPIError, match="row-level security"):
        async with ingest_session(sessionmaker, tenant_id=world.tenants["acme"]) as s:
            await s.execute(
                insert(Group).values(tenant_id=world.tenants["globex"], slug="spies", name="x")
            )


async def test_ingest_cannot_move_rows_to_another_tenant(
    sessionmaker: async_sessionmaker[AsyncSession], world: World
) -> None:
    with pytest.raises(DBAPIError, match="row-level security"):
        async with ingest_session(sessionmaker, tenant_id=world.tenants["acme"]) as s:
            group = await s.get_one(Group, world.groups["acme/sales"])
            group.tenant_id = world.tenants["globex"]
            await s.flush()


# ------------------------------------------------------------------ least privilege / fail closed


async def test_reader_cannot_write(
    sessionmaker: async_sessionmaker[AsyncSession], world: World
) -> None:
    with pytest.raises(DBAPIError, match="permission denied"):
        async with reader_session(
            sessionmaker, tenant_id=world.tenants["acme"], user_id=world.users["alice"]
        ) as s:
            await s.execute(
                insert(DocumentAcl).values(
                    tenant_id=world.tenants["acme"],
                    document_id=world.docs["runbook"],
                    group_id=world.groups["acme/sales"],
                )
            )


async def test_missing_context_fails_closed(
    sessionmaker: async_sessionmaker[AsyncSession], world: World
) -> None:
    async with sessionmaker() as s, s.begin():
        await s.execute(text("SET LOCAL ROLE aletheia_reader"))
        assert await _visible_docs(s) == set()
        assert (await s.scalars(select(Tenant.id))).all() == []


async def test_context_does_not_leak_to_the_next_transaction(
    sessionmaker: async_sessionmaker[AsyncSession], world: World
) -> None:
    async with reader_session(
        sessionmaker, tenant_id=world.tenants["acme"], user_id=world.users["alice"]
    ) as s:
        assert await _visible_docs(s)

    async with sessionmaker() as s:
        row = (
            await s.execute(
                select(
                    func.current_user(),
                    func.coalesce(func.current_setting("app.user_id", True), ""),
                )
            )
        ).one()

    assert row[0] not in {"aletheia_reader", "aletheia_ingest"}
    assert row[1] == ""


# ------------------------------------------------------------------ schema integrity


async def test_schema_rejects_cross_tenant_references_even_for_the_owner(
    owner_engine: AsyncEngine, world: World
) -> None:
    with pytest.raises(IntegrityError, match="foreign key"):
        async with owner_engine.begin() as conn:
            await conn.execute(
                insert(DocumentAcl).values(
                    tenant_id=world.tenants["acme"],
                    document_id=world.docs["handbook"],
                    group_id=world.groups["globex/all-employees"],
                )
            )


async def test_full_text_search_column_is_maintained_by_postgres(
    sessionmaker: async_sessionmaker[AsyncSession], world: World
) -> None:
    query = func.websearch_to_tsquery("english", "rolling back runbook")
    async with ingest_session(sessionmaker, tenant_id=world.tenants["acme"]) as s:
        hits = await s.scalars(select(Chunk.section).where(Chunk.search_vector.op("@@")(query)))

        assert hits.all() == ["runbook"]
