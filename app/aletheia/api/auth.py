"""Request identity.

v1 ships **development authentication only**: the caller states its tenant and user in headers.
It is enabled solely when ``ALETHEIA_ENV`` is ``local`` or ``test``; in any other environment
every protected endpoint answers 401 until real authentication (OIDC, v2) is configured.

Even in development, a stated identity grants nothing by itself: Row-Level Security derives what
the user can read from their memberships in the database, and a user id that does not belong to
the stated tenant matches no rows.
"""

import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status


@dataclass(frozen=True)
class Principal:
    tenant_id: uuid.UUID
    user_id: uuid.UUID


async def get_principal(
    request: Request,
    x_tenant_id: Annotated[uuid.UUID | None, Header()] = None,
    x_user_id: Annotated[uuid.UUID | None, Header()] = None,
) -> Principal:
    if not request.app.state.settings.dev_auth_enabled:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "authentication is not configured")
    if x_tenant_id is None or x_user_id is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "send X-Tenant-Id and X-User-Id headers (dev auth)"
        )
    return Principal(tenant_id=x_tenant_id, user_id=x_user_id)


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]
