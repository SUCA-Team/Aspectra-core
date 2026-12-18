"""Bảng 5.56: catalogue and recommendations (UC01-UC04), public. GET /aspects is added for the
recommendation screen (UC04 step 2), see THAY_DOI_CAN_DUA_VAO_BAO_CAO.md."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from app.core.config import get_settings
from app.core.db import DbSession
from app.core.errors import ErrorResponse
from app.models.enums import Polarity
from app.repositories.catalog import CatalogRepository
from app.schemas.catalog import (
    AspectOut,
    BrandOut,
    ProductAspects,
    ProductCard,
    ProductDetail,
    Recommendation,
    ReviewOut,
)
from app.schemas.common import Page, PageParams, ReviewPageParams
from app.services.catalog import CatalogService
from app.services.recommendation import RecommendationService

router = APIRouter(tags=["catalog"])
_404 = {404: {"model": ErrorResponse}}

Price = Annotated[int | None, Query(ge=0)]


@router.get("/brands")
async def list_brands(db: DbSession) -> list[BrandOut]:
    return [BrandOut(id=b.id, name=b.name) for b in await CatalogRepository(db).brands()]


@router.get("/aspects")
async def list_aspects(db: DbSession) -> list[AspectOut]:
    return [
        AspectOut(code=a.code, name_vi=a.name_vi, sort_order=a.sort_order)
        for a in await CatalogRepository(db).aspects()
    ]


@router.get("/products")
async def list_products(
    db: DbSession,
    paging: Annotated[PageParams, Depends()],
    q: Annotated[str | None, Query(max_length=100)] = None,
    brand_id: int | None = None,
    price_min: Price = None,
    price_max: Price = None,
    sort: Literal["price_asc", "price_desc", "rating", "newest"] = "newest",
) -> Page[ProductCard]:
    items, total = await CatalogService(db).search(
        q=q.strip() if q else None,
        brand_id=brand_id,
        price_min=price_min,
        price_max=price_max,
        sort=sort,
        offset=paging.offset,
        limit=paging.size,
    )
    return Page(items=items, page=paging.page, size=paging.size, total=total)


@router.get("/products/{product_id}", responses=_404)
async def product_detail(product_id: int, db: DbSession) -> ProductDetail:
    return await CatalogService(db).detail(product_id)


@router.get("/products/{product_id}/aspects", responses=_404)
async def product_aspects(product_id: int, db: DbSession) -> ProductAspects:
    return await CatalogService(db).aspects(product_id)


@router.get("/products/{product_id}/reviews", responses=_404)
async def product_reviews(
    product_id: int,
    db: DbSession,
    paging: Annotated[ReviewPageParams, Depends()],
    aspect: str | None = None,
    polarity: Polarity | None = None,
) -> Page[ReviewOut]:
    items, total = await CatalogService(db).reviews(
        product_id, aspect, polarity, paging.offset, paging.size
    )
    return Page(items=items, page=paging.page, size=paging.size, total=total)


@router.get("/recommendations")
async def recommendations(
    db: DbSession,
    aspects: Annotated[list[str], Query()] = [],  # noqa: B006 (FastAPI query default)
    price_min: Price = None,
    price_max: Price = None,
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
) -> list[Recommendation]:
    codes = [c.strip() for value in aspects for c in value.split(",") if c.strip()]
    return await RecommendationService(db, get_settings()).recommend(
        codes, price_min, price_max, limit
    )
