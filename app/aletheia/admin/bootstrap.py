"""Tenant provisioning: tenants, groups, users and memberships.

These are platform-admin operations (creating a tenant cannot be scoped to that tenant), so they
run on a plain connection as the owner role — from scripts and tests only, never from the API.
All functions are idempotent.
"""

import uuid
from collections.abc import Iterable

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from aletheia.infra.models import EVERYONE_GROUP, Group, GroupMembership, Tenant, User


async def ensure_tenant(conn: AsyncConnection, slug: str, name: str) -> uuid.UUID:
    stmt = (
        insert(Tenant)
        .values(slug=slug, name=name)
        .on_conflict_do_update(index_elements=[Tenant.slug], set_={"name": name})
        .returning(Tenant.id)
    )
    return (await conn.execute(stmt)).scalar_one()


async def ensure_groups(
    conn: AsyncConnection, tenant_id: uuid.UUID, slugs: Iterable[str]
) -> dict[str, uuid.UUID]:
    wanted = sorted({EVERYONE_GROUP, *slugs})
    await conn.execute(
        insert(Group)
        .values(
            [
                {"tenant_id": tenant_id, "slug": s, "name": s.replace("-", " ").title()}
                for s in wanted
            ]
        )
        .on_conflict_do_nothing(index_elements=[Group.tenant_id, Group.slug])
    )
    rows = await conn.execute(
        select(Group.slug, Group.id).where(Group.tenant_id == tenant_id, Group.slug.in_(wanted))
    )
    return {slug: gid for slug, gid in rows.all()}


async def ensure_user(
    conn: AsyncConnection,
    tenant_id: uuid.UUID,
    *,
    email: str,
    display_name: str,
    groups: Iterable[str],
) -> uuid.UUID:
    """Create or update a user; memberships become exactly ``groups`` + all-employees."""
    existing = await conn.scalar(
        select(User.id).where(User.tenant_id == tenant_id, User.email == email.lower())
    )
    if existing is None:
        user_id: uuid.UUID = (
            await conn.execute(
                insert(User)
                .values(tenant_id=tenant_id, email=email.lower(), display_name=display_name)
                .returning(User.id)
            )
        ).scalar_one()
    else:
        user_id = existing
    group_ids = await ensure_groups(conn, tenant_id, groups)
    await conn.execute(delete(GroupMembership).where(GroupMembership.user_id == user_id))
    await conn.execute(
        insert(GroupMembership).values(
            [
                {"tenant_id": tenant_id, "group_id": g, "user_id": user_id}
                for g in group_ids.values()
            ]
        )
    )
    return user_id
