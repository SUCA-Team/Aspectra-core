"""Bảng 5.56: writing a review after delivery (UC10). Buyers only."""

from fastapi import APIRouter, status

from app.core.config import get_settings
from app.core.db import DbSession
from app.core.deps import BuyerPrincipal
from app.core.errors import ErrorResponse
from app.core.predictor import get_predictor
from app.schemas.reviews import AspectFeedbackIn, AspectFeedbackOut, ReviewIn, ReviewWritten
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
