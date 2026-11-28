"""Who am I, and — in development only — who could I be.

``GET /v1/me`` answers from the reader role: the caller's groups as Row-Level Security sees them.

``GET /v1/dev/identities`` lists tenants, users and their groups so the demo UI can switch
personas. It exists only when development authentication is on (``ALETHEIA_ENV`` local/test) and
answers 404 otherwise; it reads with the owner connection because listing *other* tenants is, by
design, impossible through the restricted roles.
"""

import uuid
from collections import defaultdict

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select

from aletheia.api.auth import CurrentPrincipal
from aletheia.infra.models import Group, GroupMembership, Tenant, User
from aletheia.infra.tenancy import reader_session

router = APIRouter(tags=["identity"])


class Me(BaseModel):
    tenant_id: uuid.UUID
    user_id: uuid.UUID
    groups: list[str]


class DevUser(BaseModel):
    user_id: uuid.UUID
    email: str
    display_name: str
    groups: list[str]


class DevTenant(BaseModel):
    tenant_id: uuid.UUID
    slug: str
    name: str
    users: list[DevUser]


@router.get("/v1/me", response_model=Me)
async def me(request: Request, principal: CurrentPrincipal) -> Me:
    async with reader_session(
        request.app.state.sessionmaker,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
    ) as session:
        groups = (
            await session.scalars(
                select(Group.slug)
                .join(GroupMembership, GroupMembership.group_id == Group.id)
                .where(GroupMembership.user_id == principal.user_id)
                .order_by(Group.slug)
            )
        ).all()
    if not groups:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown user for this tenant")
    return Me(tenant_id=principal.tenant_id, user_id=principal.user_id, groups=list(groups))


@router.get("/v1/dev/identities", response_model=list[DevTenant])
async def dev_identities(request: Request) -> list[DevTenant]:
    if not request.app.state.settings.dev_auth_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    async with request.app.state.engine.connect() as conn:
        tenants = (
            await conn.execute(select(Tenant.id, Tenant.slug, Tenant.name).order_by(Tenant.slug))
        ).all()
        users = (
            await conn.execute(
                select(User.tenant_id, User.id, User.email, User.display_name)
                .where(~User.email.like("eval-%"))  # benchmark users are noise in a picker
                .order_by(User.display_name)
            )
        ).all()
        memberships = (
            await conn.execute(
                select(GroupMembership.user_id, Group.slug).join(
                    Group, Group.id == GroupMembership.group_id
                )
            )
        ).all()
    groups: dict[uuid.UUID, list[str]] = defaultdict(list)
    for user_id, slug in memberships:
        groups[user_id].append(slug)
    by_tenant: dict[uuid.UUID, list[DevUser]] = defaultdict(list)
    for tenant_id, user_id, email, name in users:
        by_tenant[tenant_id].append(
            DevUser(user_id=user_id, email=email, display_name=name, groups=sorted(groups[user_id]))
        )
    return [
        DevTenant(tenant_id=tid, slug=slug, name=name, users=by_tenant[tid])
        for tid, slug, name in tenants
    ]
