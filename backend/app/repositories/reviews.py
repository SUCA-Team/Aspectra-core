"""Review search for staff (UC16). Labels come from the published run, like every other read of
the analysis results (UC21 rule), but here labels below tau are included and flagged."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.batch.runner import effective_results_query
from app.models import (
    AnalysisRun,
    AspectSentiment,
    Order,
    OrderItem,
    OrderStatusHistory,
    Payment,
    Product,
    Review,
)
from app.models.enums import OrderStatus, Polarity, ReviewSource, RunStatus


@dataclass(frozen=True)
class Label:
    aspect_code: str
    polarity: Polarity
    confidence: float
    below_tau: bool


@dataclass(frozen=True)
class SearchRow:
    review: Review
    product_name: str
    labels: list[Label]


@dataclass(frozen=True)
class OrderRow:
    order: Order
    item: OrderItem
    delivered_at: datetime | None
    payment: Payment | None


class ReviewRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _published_run(self) -> AnalysisRun | None:
        return await self.db.scalar(
            select(AnalysisRun).where(AnalysisRun.status == RunStatus.PUBLISHED)
        )

    async def search(
        self,
        *,
        product_id: int | None,
        aspect: str | None,
        polarity: Polarity | None,
        below_tau: bool | None,
        source: ReviewSource | None,
        q: str | None,
        sort_by: str | None,
        descending: bool,
        offset: int,
        limit: int,
    ) -> tuple[list[SearchRow], int]:
        run = await self._published_run()
        eff = effective_results_query(run).subquery() if run is not None else None

        query = select(Review, Product.name).join(Product, Product.id == Review.product_id)
        if product_id is not None:
            query = query.where(Review.product_id == product_id)
        if source is not None:
            query = query.where(Review.source == source)
        if q:
            query = query.where(Review.content.icontains(q, autoescape=True))

        # Aspect, polarity and confidence must hold for the same label (TC-54).
        label_filter = []
        if aspect is not None:
            label_filter.append(AspectSentiment.aspect_code == aspect)
        if polarity is not None:
            label_filter.append(AspectSentiment.polarity == polarity)
        if below_tau is not None:
            label_filter.append(AspectSentiment.below_tau.is_(below_tau))
        if label_filter:
            if eff is None:  # nothing published yet: no labels to match
                return [], 0
            matching = (
                select(eff.c.review_id)
                .join(AspectSentiment, AspectSentiment.result_id == eff.c.result_id)
                .where(*label_filter)
            )
            query = query.where(Review.id.in_(matching))

        total = await self.db.scalar(select(func.count()).select_from(query.subquery()))

        if sort_by is None:  # newest first
            order_by = [Review.posted_at.desc().nulls_last(), Review.id.desc()]
        else:
            if sort_by == "confidence":
                query, key = self._lowest_confidence(query, eff)
            else:
                key = {
                    "created_at": Review.posted_at,
                    "star": Review.star,
                    "product": Product.name,
                    "source": Review.source,
                }[sort_by]
            order_by = [] if key is None else [(key.desc() if descending else key).nulls_last()]
            order_by.append(Review.id.desc() if descending else Review.id)

        rows = (await self.db.execute(query.order_by(*order_by).offset(offset).limit(limit))).all()
        labels: dict[int, list[Label]] = {r.id: [] for r, _ in rows}
        if labels and eff is not None:
            found = await self.db.execute(
                select(
                    eff.c.review_id,
                    AspectSentiment.aspect_code,
                    AspectSentiment.polarity,
                    AspectSentiment.confidence,
                    AspectSentiment.below_tau,
                )
                .join(AspectSentiment, AspectSentiment.result_id == eff.c.result_id)
                .where(eff.c.review_id.in_(list(labels)))
                .order_by(AspectSentiment.aspect_code)
            )
            for rid, code, pol, conf, below in found:
                labels[rid].append(Label(code, pol, conf, below))
        return [SearchRow(r, name, labels[r.id]) for r, name in rows], total or 0

    @staticmethod
    def _lowest_confidence(query, eff):
        """Sort key for `confidence`: the lowest confidence among the review's labels (BE-12).
        Reviews without labels go last."""
        if eff is None:
            return query, None
        lowest = (
            select(eff.c.review_id, func.min(AspectSentiment.confidence).label("lowest"))
            .join(AspectSentiment, AspectSentiment.result_id == eff.c.result_id)
            .group_by(eff.c.review_id)
            .subquery()
        )
        return query.outerjoin(lowest, lowest.c.review_id == Review.id), lowest.c.lowest

    async def order_of(self, review_id: int) -> OrderRow | None:
        """The order line a buyer's review was written for; None for UIT-ViSFD reviews."""
        row = (
            await self.db.execute(
                select(Order, OrderItem)
                .join(OrderItem, OrderItem.order_id == Order.id)
                .join(Review, Review.order_item_id == OrderItem.id)
                .where(Review.id == review_id)
            )
        ).first()
        if row is None:
            return None
        order, item = row
        delivered_at = await self.db.scalar(
            select(func.max(OrderStatusHistory.created_at)).where(
                OrderStatusHistory.order_id == order.id,
                OrderStatusHistory.to_status == OrderStatus.DELIVERED,
            )
        )
        payment = await self.db.scalar(
            select(Payment).where(Payment.order_id == order.id).order_by(Payment.id.desc()).limit(1)
        )
        return OrderRow(order, item, delivered_at, payment)
