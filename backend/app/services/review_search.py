"""UC16 (Bảng B.6): customer service and category managers look up reviews by aspect, polarity
and confidence, and open the related order read-only. Nothing is written."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.enums import Polarity, ReviewSource
from app.repositories.reviews import ReviewRepository
from app.schemas.common import SortOrder
from app.schemas.reviews import (
    OrderLineRef,
    ProductRef,
    ReviewColumn,
    ReviewOrderSummary,
    ReviewSearchItem,
    SearchLabel,
)


class ReviewSearchService:
    def __init__(self, db: AsyncSession) -> None:
        self.repo = ReviewRepository(db)

    async def search(
        self,
        *,
        product_id: int | None,
        aspect: str | None,
        polarity: Polarity | None,
        below_tau: bool | None,
        source: ReviewSource | None,
        q: str | None,
        sort_by: ReviewColumn | None,
        order: SortOrder,
        offset: int,
        limit: int,
    ) -> tuple[list[ReviewSearchItem], int]:
        rows, total = await self.repo.search(
            product_id=product_id,
            aspect=aspect,
            polarity=polarity,
            below_tau=below_tau,
            source=source,
            q=q.strip() if q and q.strip() else None,
            sort_by=sort_by,
            descending=order == "desc",
            offset=offset,
            limit=limit,
        )
        items = [
            ReviewSearchItem(
                id=r.review.id,
                content=r.review.content,
                star=r.review.star,
                posted_at=r.review.posted_at,
                source=r.review.source,
                product=ProductRef(id=r.review.product_id, name=r.product_name),
                has_order=r.review.order_item_id is not None,
                labels=[
                    SearchLabel(
                        aspect_code=lb.aspect_code,
                        polarity=lb.polarity,
                        confidence=lb.confidence,
                        below_tau=lb.below_tau,
                    )
                    for lb in r.labels
                ],
            )
            for r in rows
        ]
        return items, total

    async def order(self, review_id: int) -> ReviewOrderSummary:
        found = await self.repo.order_of(review_id)
        if found is None:  # unknown review, or a UIT-ViSFD review (no order)
            raise AppError(404, "NOT_FOUND", "Đánh giá này không gắn với đơn hàng nào.")
        order, item = found.order, found.item
        return ReviewOrderSummary(
            order_code=order.code,
            order_status=order.status,
            delivered_at=found.delivered_at,
            payment_method=order.payment_method,
            payment_status=found.payment.status if found.payment else None,
            product=OrderLineRef(
                id=item.product_id,
                name=item.product_name,
                unit_price=int(item.unit_price),
                quantity=item.quantity,
            ),
        )
