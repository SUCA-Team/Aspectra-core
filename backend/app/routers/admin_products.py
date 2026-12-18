"""Phụ lục C: /admin/products (UC15). Category managers only."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.core.db import DbSession
from app.core.deps import CategoryPrincipal
from app.core.errors import ErrorResponse
from app.models.enums import ProductStatus
from app.schemas.admin_products import (
    ProductColumn,
    ProductIn,
    ProductStatusIn,
    StockMovementCreated,
    StockMovementIn,
    StockMovementOut,
    StockState,
)
from app.schemas.catalog import ProductDetail
from app.schemas.common import Page, PageParams, SortOrder
from app.services.admin_products import ProductAdminService

router = APIRouter(prefix="/admin/products", tags=["admin: products"])


def _e(*codes: int) -> dict:
    return {c: {"model": ErrorResponse} for c in (401, 403, *codes)}


@router.get("", responses=_e())
async def list_products(
    _: CategoryPrincipal,
    db: DbSession,
    paging: Annotated[PageParams, Depends()],
    q: Annotated[str | None, Query(max_length=160, description="Name or SKU")] = None,
    brand_id: int | None = None,
    stock_state: StockState | None = None,
    status: ProductStatus | None = None,
    sort_by: ProductColumn | None = None,
    order: SortOrder = "asc",
) -> Page[ProductDetail]:
    """Discontinued products included. stock_state: low = 1..5 units, out = 0."""
    items, total = await ProductAdminService(db).search(
        q=q,
        brand_id=brand_id,
        stock_state=stock_state,
        status=status,
        sort_by=sort_by,
        order=order,
        offset=paging.offset,
        limit=paging.size,
    )
    return Page(items=items, page=paging.page, size=paging.size, total=total)


@router.post("", status_code=status.HTTP_201_CREATED, responses=_e(409))
async def create_product(data: ProductIn, _: CategoryPrincipal, db: DbSession) -> ProductDetail:
    """New products start with no stock (restock to add) and the "new product" label."""
    return await ProductAdminService(db).create(data)


@router.get("/{product_id}", responses=_e(404))
async def get_product(product_id: int, _: CategoryPrincipal, db: DbSession) -> ProductDetail:
    return await ProductAdminService(db).get(product_id)


@router.put("/{product_id}", responses=_e(404, 409))
async def update_product(
    product_id: int, data: ProductIn, _: CategoryPrincipal, db: DbSession
) -> ProductDetail:
    return await ProductAdminService(db).update(product_id, data)


@router.patch("/{product_id}/status", responses=_e(404))
async def set_product_status(
    product_id: int, data: ProductStatusIn, _: CategoryPrincipal, db: DbSession
) -> ProductDetail:
    return await ProductAdminService(db).set_status(product_id, data.status)


@router.get("/{product_id}/stock-movements", responses=_e(404))
async def stock_movements(
    product_id: int, _: CategoryPrincipal, db: DbSession
) -> list[StockMovementOut]:
    """Newest first, including the movements made by orders."""
    return await ProductAdminService(db).movements(product_id)


@router.post(
    "/{product_id}/stock-movements", status_code=status.HTTP_201_CREATED, responses=_e(404, 409)
)
async def adjust_stock(
    product_id: int, data: StockMovementIn, p: CategoryPrincipal, db: DbSession
) -> StockMovementCreated:
    return await ProductAdminService(db).adjust(p.user, product_id, data)
