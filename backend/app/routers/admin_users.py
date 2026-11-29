"""Phụ lục C: /admin/users (UC19)."""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.core.db import DbSession
from app.core.deps import AdminPrincipal
from app.core.errors import ErrorResponse
from app.models import User
from app.models.enums import UserRole
from app.schemas.common import Page, PageParams
from app.schemas.users import UserCreate, UserOut, UserUpdate
from app.services.users import UserAdminService

router = APIRouter(prefix="/admin/users", tags=["admin: users"])
_errors = {r: {"model": ErrorResponse} for r in (401, 403)}


def _out(u: User) -> UserOut:
    return UserOut(
        id=u.id,
        email=u.email,
        full_name=u.full_name,
        role=u.role,
        is_locked=not u.is_active,
        created_at=u.created_at,
    )


@router.get("", responses=_errors)
async def list_users(
    _: AdminPrincipal,
    db: DbSession,
    paging: Annotated[PageParams, Depends()],
    role: UserRole | None = None,
) -> Page[UserOut]:
    users, total = await UserAdminService(db).list(role, paging.offset, paging.size)
    return Page(items=[_out(u) for u in users], page=paging.page, size=paging.size, total=total)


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
    user = await UserAdminService(db).update(principal.user, user_id, data)
    return _out(user)
