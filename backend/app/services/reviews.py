"""ReviewService (report 5.3.3 Hình 5.14, 5.3.4): UC10, writing a review for a delivered order line
and the author's one-time confirmation of the aspects the model found.

Neither step changes public statistics: those only come from a published batch run (UC10 rule).
The model is called before anything is written, so a failing model leaves no half-saved review
that the buyer could not write again.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

import anyio
from aspectra_ml import AcsaPredictor, Prediction
from sqlalchemy import exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models import Aspect, Order, OrderItem, Review, ReviewAspectFeedback, User
from app.models.enums import OrderStatus, ReviewSource
from app.schemas.catalog import ReviewOut
from app.schemas.reviews import (
    AspectFeedbackIn,
    AspectFeedbackOut,
    FeedbackItemOut,
    ReviewIn,
    ReviewWritten,
)
from app.services.analysis import to_response


def _forbidden(message: str) -> AppError:
    return AppError(403, "FORBIDDEN", message)


def _invalid_items(message: str) -> AppError:
    return AppError(
        422, "VALIDATION_ERROR", "Phần xác nhận chưa hợp lệ.", fields={"items": message}
    )


class ReviewService:
    def __init__(self, db: AsyncSession, settings: Settings, predictor: AcsaPredictor) -> None:
        self.db = db
        self.s = settings
        self.predictor = predictor

    async def _predict(self, text: str) -> Prediction:
        # CPU work (and the VnCoreNLP JVM): keep it off the event loop, like POST /analyze.
        [p] = await anyio.to_thread.run_sync(self.predictor.predict, [text])
        return p

    # ---- POST /order-items/{id}/review ------------------------------------------------------

    async def write(self, user: User, order_item_id: int, data: ReviewIn) -> ReviewWritten:
        row = (
            await self.db.execute(
                select(OrderItem, Order).join(Order).where(OrderItem.id == order_item_id)
            )
        ).first()
        if row is None:
            raise AppError(404, "NOT_FOUND", "Không tìm thấy sản phẩm trong đơn hàng.")
        item, order = row
        if order.user_id != user.id:  # 3a
            raise _forbidden("Sản phẩm này không thuộc đơn hàng của bạn.")
        if order.status != OrderStatus.DELIVERED:  # 3b, TC-45
            raise AppError(
                409, "ORDER_NOT_DELIVERED", "Bạn chỉ có thể đánh giá sau khi đã nhận hàng."
            )
        if await self._reviewed(item.id):  # 3b, TC-46
            raise already_reviewed()

        prediction = await self._predict(data.content)  # step 5 (UC-A1)
        review = Review(
            product_id=item.product_id,
            order_item_id=item.id,
            source=ReviewSource.USER,
            content=data.content,
            star=data.star,
            posted_at=datetime.now(ZoneInfo(self.s.batch_timezone)).date(),  # day of writing
        )
        self.db.add(review)
        try:
            await self.db.flush()
        except IntegrityError:  # the same line reviewed by a request that finished first
            await self.db.rollback()
            raise already_reviewed() from None
        await self.db.commit()
        return ReviewWritten(
            review=ReviewOut(
                id=review.id,
                content=review.content,
                star=review.star,
                posted_at=review.posted_at,
                source=review.source,
                labels=[],
            ),
            analysis=to_response(prediction),
        )

    async def _reviewed(self, order_item_id: int) -> bool:
        return bool(
            await self.db.scalar(select(exists().where(Review.order_item_id == order_item_id)))
        )

    # ---- PUT /reviews/{id}/aspect-feedback --------------------------------------------------

    async def confirm_aspects(
        self, user: User, review_id: int, data: AspectFeedbackIn
    ) -> AspectFeedbackOut:
        row = (
            await self.db.execute(
                select(Review, Order.user_id)
                .outerjoin(OrderItem, OrderItem.id == Review.order_item_id)
                .outerjoin(Order, Order.id == OrderItem.order_id)
                .where(Review.id == review_id)
            )
        ).first()
        if row is None:
            raise AppError(404, "NOT_FOUND", "Không tìm thấy đánh giá.")
        review, author_id = row
        if author_id != user.id:  # UIT-ViSFD reviews have no author
            raise _forbidden("Bạn không phải người viết đánh giá này.")
        if await self._has_feedback(review.id):  # 5c: one time only, TC-49
            raise feedback_exists()

        codes = set(await self.db.scalars(select(Aspect.code)))
        unknown = [i.aspect_code for i in data.items if i.aspect_code not in codes]
        if unknown:
            raise _invalid_items(f"Mã khía cạnh không hợp lệ: {', '.join(unknown)}.")
        # The labels the author saw: the same model on the same text gives the same result,
        # so they are computed again instead of being stored at POST time.
        model = (await self._predict(review.content)).aspects
        missing = [
            i.aspect_code for i in data.items if i.polarity is None and i.aspect_code not in model
        ]
        if missing:  # nothing to remove (CHECK: polarity or model_polarity)
            raise _invalid_items(
                f"Không thể bỏ khía cạnh hệ thống không nhận ra: {', '.join(missing)}."
            )

        out = []
        for i in data.items:
            m = model.get(i.aspect_code)
            row = ReviewAspectFeedback(
                review_id=review.id,
                aspect_code=i.aspect_code,
                polarity=i.polarity,
                model_polarity=m.polarity if m else None,
                model_confidence=m.confidence if m else None,
            )
            self.db.add(row)
            out.append(
                FeedbackItemOut(
                    aspect_code=i.aspect_code,
                    polarity=i.polarity,
                    model_polarity=row.model_polarity,
                    model_confidence=row.model_confidence,
                    differs_from_model=i.polarity != row.model_polarity,
                )
            )
        try:
            await self.db.flush()
        except IntegrityError:  # sent twice at the same time
            await self.db.rollback()
            raise feedback_exists() from None
        await self.db.commit()
        return AspectFeedbackOut(review_id=review.id, items=out)

    async def _has_feedback(self, review_id: int) -> bool:
        return bool(
            await self.db.scalar(
                select(exists().where(ReviewAspectFeedback.review_id == review_id))
            )
        )


def already_reviewed() -> AppError:
    return AppError(409, "ALREADY_REVIEWED", "Bạn đã đánh giá sản phẩm này.")


def feedback_exists() -> AppError:
    return AppError(409, "FEEDBACK_EXISTS", "Bạn đã xác nhận khía cạnh cho đánh giá này.")
