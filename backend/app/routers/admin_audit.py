"""Phụ lục C: GET /admin/audit-logs (UC19, MH-21). Administrators only; read-only."""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.db import DbSession
from app.core.deps import AdminPrincipal
from app.core.errors import ErrorResponse
from app.repositories.audit import audit_page
from app.schemas.common import Page, PageParams, SortOrder
from app.schemas.users import AuditLogColumn, AuditLogOut

router = APIRouter(prefix="/admin/audit-logs", tags=["admin: users"])


@router.get("", responses={c: {"model": ErrorResponse} for c in (401, 403)})
async def list_audit_logs(
    _: AdminPrincipal,
    db: DbSession,
    paging: Annotated[PageParams, Depends()],
    sort_by: AuditLogColumn | None = None,
    order: SortOrder = "asc",
) -> Page[AuditLogOut]:
    """Newest first without sort_by. actor and target are display names."""
    rows, total = await audit_page(db, sort_by, order == "desc", paging.offset, paging.size)
    items = [
        AuditLogOut(
            id=log.id,
            actor_id=log.actor_id,
            actor=actor,
            action=log.action,
            target_type=log.target_type,
            target_id=log.target_id,
            target=target,
            detail=log.detail,
            created_at=log.created_at,
        )
        for log, actor, target in rows
    ]
    return Page(items=items, page=paging.page, size=paging.size, total=total)
