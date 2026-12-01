"""Bảng 5.56: cart (UC24), orders and payment (UC25, UC26), my orders (UC27). Buyers only."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, status

from app.core.config import get_settings
from app.core.db import DbSession
from app.core.deps import BuyerPrincipal
from app.core.errors import ErrorResponse
from app.models.enums import OrderStatus
from app.schemas.common import Page, PageParams
from app.schemas.orders import (
    CancelIn,
    CartItemIn,
    CartOut,
    CartQuantityIn,
    CheckoutIn,
    CheckoutOut,
    MockPayIn,
    MockPayOut,
    MockPayPage,
    OrderDetail,
    OrderSummary,
)
from app.services.cart import CartService
from app.services.orders import OrderService

router = APIRouter(tags=["shopping"])


def _e(*codes: int) -> dict:
    return {c: {"model": ErrorResponse} for c in (401, 403, *codes)}


# ---- UC24 cart -------------------------------------------------------------------------------


@router.get("/cart", responses=_e())
async def get_cart(p: BuyerPrincipal, db: DbSession) -> CartOut:
    return await CartService(db).view(p.user.id)


@router.post("/cart/items", responses=_e(404, 409))
async def add_to_cart(data: CartItemIn, p: BuyerPrincipal, db: DbSession) -> CartOut:
    return await CartService(db).add(p.user.id, data.product_id, data.quantity)


@router.patch("/cart/items/{product_id}", responses=_e(404, 409))
async def set_cart_quantity(
    product_id: int, data: CartQuantityIn, p: BuyerPrincipal, db: DbSession
) -> CartOut:
    return await CartService(db).set_quantity(p.user.id, product_id, data.quantity)


@router.delete(
    "/cart/items/{product_id}", status_code=status.HTTP_204_NO_CONTENT, responses=_e(404)
)
async def remove_from_cart(product_id: int, p: BuyerPrincipal, db: DbSession) -> None:
    await CartService(db).remove(p.user.id, product_id)


# ---- UC25, UC26 checkout and payment ---------------------------------------------------------


@router.post("/orders", status_code=status.HTTP_201_CREATED, responses=_e(409))
async def checkout(
    data: CheckoutIn,
    p: BuyerPrincipal,
    db: DbSession,
    idempotency_key: Annotated[uuid.UUID, Header(alias="Idempotency-Key")],
) -> CheckoutOut:
    """Resending the same Idempotency-Key returns the order already created (NF-07)."""
    return await OrderService(db, get_settings()).checkout(p.user, data, idempotency_key)


@router.get("/mock-pay/{payment_id}", responses=_e(404))
async def payment_page(payment_id: int, p: BuyerPrincipal, db: DbSession) -> MockPayPage:
    return await OrderService(db, get_settings()).payment_page(p.user, payment_id)


@router.post("/mock-pay/{payment_id}", responses=_e(404, 409))
async def payment_result(
    payment_id: int, data: MockPayIn, p: BuyerPrincipal, db: DbSession
) -> MockPayOut:
    return await OrderService(db, get_settings()).payment_result(p.user, payment_id, data.success)


# ---- UC27 my orders --------------------------------------------------------------------------


@router.get("/me/orders", responses=_e())
async def my_orders(
    p: BuyerPrincipal,
    db: DbSession,
    paging: Annotated[PageParams, Depends()],
    status: OrderStatus | None = None,
) -> Page[OrderSummary]:
    items, total = await OrderService(db, get_settings()).my_orders(
        p.user, status, paging.offset, paging.size
    )
    return Page(items=items, page=paging.page, size=paging.size, total=total)


@router.get("/me/orders/{order_id}", responses=_e(404))
async def my_order(order_id: int, p: BuyerPrincipal, db: DbSession) -> OrderDetail:
    return await OrderService(db, get_settings()).my_order(p.user, order_id)


@router.post("/me/orders/{order_id}/cancel", responses=_e(404, 409))
async def cancel_my_order(
    order_id: int, data: CancelIn, p: BuyerPrincipal, db: DbSession
) -> OrderDetail:
    return await OrderService(db, get_settings()).cancel_by_buyer(p.user, order_id, data.reason)
