"""UC12 (Bảng B.2): feedback dashboard for category managers.

Only the published run is read (UC12 rule). The period filter works on the posting date, so the
counts are recomputed from that run's labels (at or above tau) instead of read from
product_aspect_summary, which holds all-time counts. With period = all the numbers equal the
summary table. Smoothing and IQR use ScoringService, as in the batch.

Periods count back from the latest posting date among the counted reviews, capped at today
(decision 18/12/2026): the UIT-ViSFD sample ends in 08/2020, so "the last 7 days before today"
would always be empty. Once buyers write reviews, that date is today. The response says which
date was used (as_of).
"""

import statistics
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.batch.runner import effective_results_query
from app.core.config import Settings
from app.models import AspectSentiment, Brand, Product, Review
from app.models.enums import FeedbackTarget, ModerationStatus, Polarity, ProductStatus
from app.repositories.catalog import CatalogRepository
from app.schemas.catalog import BrandOut
from app.schemas.dashboard import (
    AspectMedian,
    DashboardCell,
    DashboardOut,
    DashboardPeriod,
    DashboardProduct,
    DashboardRow,
    DashboardSummary,
)
from app.services.scoring import enough_data, iqr_flags, smoothed

PERIOD_DAYS = {"7d": 7, "30d": 30, "90d": 90}


def period_start(period: DashboardPeriod, as_of: date | None) -> date | None:
    """The last N days up to as_of, as_of included; None for all (or when nothing is dated)."""
    days = PERIOD_DAYS.get(period)
    return None if days is None or as_of is None else as_of - timedelta(days=days - 1)


class DashboardService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.s = settings
        self.catalog = CatalogRepository(db)

    async def aspects(self, period: DashboardPeriod, brand_id: int | None) -> DashboardOut:
        aspects = [a.code for a in await self.catalog.aspects()]
        run = await self.catalog.published_run()
        if run is None:
            return DashboardOut(
                run_id=None,
                as_of=None,
                summary=DashboardSummary(review_count=0, product_count=0, negative_rate=0),
                rows=[],
                aspect_medians=[AspectMedian(aspect=a, median_negative=None) for a in aspects],
            )
        # Reviews counted: visible, about the product (Bảng 5.8; GĐ1 leaves the target empty),
        # posted in the period. Products shown: active, with at least one such review.
        counted = [
            Review.moderation_status == ModerationStatus.VISIBLE,
            or_(Review.feedback_target.is_(None), Review.feedback_target == FeedbackTarget.PRODUCT),
        ]
        today = datetime.now(ZoneInfo(self.s.batch_timezone)).date()
        latest = await self.db.scalar(
            select(func.max(Review.posted_at)).where(*counted, Review.posted_at <= today)
        )
        start = period_start(period, latest)
        if start is not None:
            counted.append(Review.posted_at.between(start, latest))

        products = (
            await self.db.execute(
                select(Product, Brand, func.count(Review.id))
                .join(Brand, Brand.id == Product.brand_id)
                .join(Review, Review.product_id == Product.id)
                .where(Product.status == ProductStatus.ACTIVE, *counted)
                .group_by(Product.id, Brand.id)
                .order_by(Product.id)
            )
        ).all()

        eff = effective_results_query(run).subquery()
        counts = (
            await self.db.execute(
                select(
                    Review.product_id,
                    AspectSentiment.aspect_code,
                    func.count().filter(AspectSentiment.polarity == Polarity.POSITIVE),
                    func.count().filter(AspectSentiment.polarity == Polarity.NEGATIVE),
                    func.count().filter(AspectSentiment.polarity == Polarity.NEUTRAL),
                )
                .select_from(eff)
                .join(Review, Review.id == eff.c.review_id)
                .join(AspectSentiment, AspectSentiment.result_id == eff.c.result_id)
                .where(AspectSentiment.below_tau.is_(False), *counted)
                .group_by(Review.product_id, AspectSentiment.aspect_code)
            )
        ).all()
        by_cell = {(pid, a): (pos, neg, neu) for pid, a, pos, neg, neu in counts}
        priors = await self.catalog.priors()

        cells: dict[tuple[int, str], DashboardCell] = {}
        for aspect in aspects:
            prior = priors[aspect]
            scores: dict[int, float] = {}
            totals: dict[int, int] = {}
            for product, _, _ in products:
                pos, neg, neu = by_cell.get((product.id, aspect), (0, 0, 0))
                total = pos + neg + neu
                scores[product.id] = smoothed(neg, total, prior.p_global_neg, prior.c_value)
                totals[product.id] = total
                cells[product.id, aspect] = DashboardCell(
                    aspect=aspect,
                    smoothed_negative=scores[product.id],
                    n_pos=pos,
                    n_neg=neg,
                    n_neu=neu,
                    n_total=total,
                    enough_data=enough_data(total, prior.c_value),
                    anomaly="none",
                )
            # IQR per data_group over every shown product, before the brand filter, so that
            # choosing a brand does not change which products count as unusual.
            for group in {p.data_group for p, _, _ in products}:
                members = [p.id for p, _, _ in products if p.data_group == group]
                flags = iqr_flags(
                    {m: scores[m] for m in members},
                    {m: totals[m] for m in members},
                    prior.c_value,
                )
                for pid, flag in flags.items():
                    cells[pid, aspect].anomaly = flag

        shown = [(p, b, n) for p, b, n in products if brand_id is None or p.brand_id == brand_id]
        rows = [
            DashboardRow(
                product=DashboardProduct(
                    id=p.id, name=p.name, brand=BrandOut(id=b.id, name=b.name)
                ),
                cells=[cells[p.id, a] for a in aspects],
            )
            for p, b, _ in shown
        ]
        all_cells = [c for r in rows for c in r.cells]
        mentions = sum(c.n_total for c in all_cells)
        medians = []
        for aspect in aspects:
            values = [
                c.smoothed_negative for c in all_cells if c.aspect == aspect and c.enough_data
            ]
            medians.append(
                AspectMedian(
                    aspect=aspect, median_negative=statistics.median(values) if values else None
                )
            )
        return DashboardOut(
            run_id=run.id,
            as_of=latest,
            summary=DashboardSummary(
                review_count=sum(n for _, _, n in shown),
                product_count=len(rows),
                negative_rate=sum(c.n_neg for c in all_cells) / mentions if mentions else 0,
            ),
            rows=rows,
            aspect_medians=medians,
        )
