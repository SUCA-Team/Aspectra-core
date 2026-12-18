"""Bảng 5.56: writing a review after delivery (UC10, buyers). Phụ lục C: review search and the
related order (UC16, customer service and category managers)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.core.config import get_settings
from app.core.db import DbSession
from app.core.deps import BuyerPrincipal, ReviewDeskPrincipal
from app.core.errors import ErrorResponse
from app.core.predictor import get_predictor
from app.models.enums import Polarity, ReviewSource
from app.schemas.common import Page, ReviewPageParams, SortOrder
from app.schemas.reviews import (
    AspectFeedbackIn,
    AspectFeedbackOut,
    ReviewColumn,
    ReviewIn,
    ReviewOrderSummary,
    ReviewSearchItem,
    ReviewWritten,
)
from app.services.review_search import ReviewSearchService
from app.services.reviews import ReviewService

router = APIRouter(tags=["reviews"])


def _e(*codes: int) -> dict:
    return {c: {"model": ErrorResponse} for c in (401, 403, 404, *codes)}


def _service(db: DbSession) -> ReviewService:
    return ReviewService(db, get_settings(), get_predictor())


@router.post(
    "/order-items/{order_item_id}/review", status_code=status.HTTP_201_CREATED, responses=_e(409)
)
async def write_review(
    order_item_id: int, data: ReviewIn, p: BuyerPrincipal, db: DbSession
) -> ReviewWritten:
    """Only for a line of the buyer's own delivered order, once per line. The analysis is shown to
    the author right away; public statistics change at the next published batch run."""
    return await _service(db).write(p.user, order_item_id, data)


@router.put("/reviews/{review_id}/aspect-feedback", responses=_e(409))
async def confirm_aspects(
    review_id: int, data: AspectFeedbackIn, p: BuyerPrincipal, db: DbSession
) -> AspectFeedbackOut:
    """One time only (409 FEEDBACK_EXISTS). Stored apart from the model labels."""
    return await _service(db).confirm_aspects(p.user, review_id, data)


@router.get("/reviews/search", responses=_e())
async def search_reviews(
    _: ReviewDeskPrincipal,
    db: DbSession,
    paging: Annotated[ReviewPageParams, Depends()],
    product_id: int | None = None,
    aspect: Annotated[str | None, Query(max_length=12)] = None,
    polarity: Polarity | None = None,
    below_tau: Annotated[
        bool | None, Query(description="true: labels below tau only; false: at or above tau")
    ] = None,
    source: ReviewSource | None = None,
    q: Annotated[str | None, Query(max_length=200, description="Keyword in the content")] = None,
    sort_by: ReviewColumn | None = None,
    order: SortOrder = "asc",
) -> Page[ReviewSearchItem]:
    """Every label of the published run, below tau included. aspect, polarity and below_tau must
    hold for the same label. Without sort_by: newest first. sort_by=confidence: the lowest
    confidence among the review's labels."""
    items, total = await ReviewSearchService(db).search(
        product_id=product_id,
        aspect=aspect,
        polarity=polarity,
        below_tau=below_tau,
        source=source,
        q=q,
        sort_by=sort_by,
        order=order,
        offset=paging.offset,
        limit=paging.size,
    )
    return Page(items=items, page=paging.page, size=paging.size, total=total)


@router.get("/reviews/{review_id}/order", responses=_e())
async def review_order(review_id: int, _: ReviewDeskPrincipal, db: DbSession) -> ReviewOrderSummary:
    """Read-only summary without recipient details. 404 when the review has no order."""
    return await ReviewSearchService(db).order(review_id)
