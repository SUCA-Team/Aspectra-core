"""Bảng 5.56: /admin/orders (UC28). Sales staff only."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.core.config import get_settings
from app.core.db import DbSession
from app.core.deps import SalesPrincipal
from app.core.errors import ErrorResponse
from app.models.enums import OrderStatus
from app.schemas.common import PageParams, SortOrder
from app.schemas.orders import (
    OrderDetail,
    OrderPaymentIn,
    OrderStatusIn,
    StaffOrderColumn,
    StaffOrderPage,
    StaffOrderSort,
)
from app.services.orders import OrderService

router = APIRouter(prefix="/admin/orders", tags=["admin: orders"])


def _e(*codes: int) -> dict:
    return {c: {"model": ErrorResponse} for c in (401, 403, *codes)}


@router.get("", responses=_e())
async def list_orders(
    _: SalesPrincipal,
    db: DbSession,
    paging: Annotated[PageParams, Depends()],
    status: OrderStatus | None = None,
    q: Annotated[str | None, Query(max_length=40, description="Order code")] = None,
    sort: StaffOrderSort = "waiting_longest",
    sort_by: Annotated[StaffOrderColumn | None, Query(description="Overrides `sort`")] = None,
    order: SortOrder = "asc",
) -> StaffOrderPage:
    """Orders waiting for payment are not listed."""
    items, total, counts = await OrderService(db, get_settings()).staff_orders(
        status=status,
        q=q,
        sort=sort,
        sort_by=sort_by,
        order=order,
        offset=paging.offset,
        limit=paging.size,
    )
    return StaffOrderPage(
        items=items, page=paging.page, size=paging.size, total=total, counts=counts
    )


@router.get("/{order_id}", responses=_e(404))
async def get_order(order_id: int, _: SalesPrincipal, db: DbSession) -> OrderDetail:
    return await OrderService(db, get_settings()).staff_order(order_id)


@router.patch("/{order_id}/status", responses=_e(404, 409))
async def change_status(
    order_id: int, data: OrderStatusIn, p: SalesPrincipal, db: DbSession
) -> OrderDetail:
    return await OrderService(db, get_settings()).staff_change_status(
        p.user, order_id, data.to_status, data.note
    )


@router.patch("/{order_id}/payment", responses=_e(404, 409))
async def mark_refunded(
    order_id: int, data: OrderPaymentIn, p: SalesPrincipal, db: DbSession
) -> OrderDetail:
    return await OrderService(db, get_settings()).mark_refunded(p.user, order_id, data.note)
