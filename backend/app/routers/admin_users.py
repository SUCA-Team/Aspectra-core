"""Phụ lục C: /admin/users (UC19)."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.core.db import DbSession
from app.core.deps import AdminPrincipal
from app.core.errors import ErrorResponse
from app.models import User
from app.models.enums import UserRole
from app.schemas.common import Page, PageParams, SortOrder
from app.schemas.users import UserColumn, UserCreate, UserOut, UserUpdate
from app.services.users import UserAdminService

router = APIRouter(prefix="/admin/users", tags=["admin: users"])
_errors = {r: {"model": ErrorResponse} for r in (401, 403)}


def _out(u: User, last_login_at: datetime | None = None) -> UserOut:
    return UserOut(
        id=u.id,
        email=u.email,
        full_name=u.full_name,
        role=u.role,
        is_locked=not u.is_active,
        created_at=u.created_at,
        last_login_at=last_login_at,
    )


@router.get("", responses=_errors)
async def list_users(
    _: AdminPrincipal,
    db: DbSession,
    paging: Annotated[PageParams, Depends()],
    role: UserRole | None = None,
    sort_by: UserColumn | None = None,
    order: SortOrder = "asc",
) -> Page[UserOut]:
    """Creation order without sort_by. Accounts that never logged in come last by last_login_at."""
    users, total = await UserAdminService(db).list(
        role, sort_by, order == "desc", paging.offset, paging.size
    )
    items = [_out(u, at) for u, at in users]
    return Page(items=items, page=paging.page, size=paging.size, total=total)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={**_errors, 409: {"model": ErrorResponse}},
)
async def create_user(data: UserCreate, principal: AdminPrincipal, db: DbSession) -> UserOut:
    return _out(await UserAdminService(db).create(principal.user, data))


@router.patch(
    "/{user_id}",
    responses={**_errors, 404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
async def update_user(
    user_id: int, data: UserUpdate, principal: AdminPrincipal, db: DbSession
) -> UserOut:
    service = UserAdminService(db)
    user = await service.update(principal.user, user_id, data)
    return _out(user, await service.last_login(user.id))
