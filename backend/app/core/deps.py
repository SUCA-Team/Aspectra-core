"""Request dependencies: current user from the Bearer token, and role checks (NF-04)."""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.db import DbSession
from app.core.errors import AppError
from app.models import AuthSession, User
from app.models.enums import UserRole
from app.services.auth import AuthService

_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    user: User
    session: AuthSession


async def get_principal(
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    token = credentials.credentials if credentials else None
    user, session = await AuthService(db).authenticate(token)
    return Principal(user, session)


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]


def require_roles(*roles: UserRole):
    """Dependency: 401 without a valid session, 403 when the role is not allowed (TC-56)."""

    async def check(principal: CurrentPrincipal) -> Principal:
        if principal.user.role not in roles:
            raise AppError(403, "FORBIDDEN", "Bạn không có quyền thực hiện thao tác này.")
        return principal

    return check


AdminPrincipal = Annotated[Principal, Depends(require_roles(UserRole.ADMIN))]
BuyerPrincipal = Annotated[Principal, Depends(require_roles(UserRole.BUYER))]
SalesPrincipal = Annotated[Principal, Depends(require_roles(UserRole.SALES_STAFF))]
CategoryPrincipal = Annotated[Principal, Depends(require_roles(UserRole.CATEGORY_MANAGER))]
# UC16: review search and the read-only order summary.
ReviewDeskPrincipal = Annotated[
    Principal, Depends(require_roles(UserRole.CS_AGENT, UserRole.CATEGORY_MANAGER))
]
