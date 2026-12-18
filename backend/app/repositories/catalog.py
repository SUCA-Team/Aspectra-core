"""Catalogue reads (UC01-UC04). Statistics always come from the published run (UC21 rule:
the UI only reads the published run)."""

from dataclasses import dataclass

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.batch.runner import effective_results_query
from app.models import (
    AnalysisRun,
    Aspect,
    AspectPrior,
    AspectSentiment,
    Brand,
    Product,
    ProductAspectSummary,
    Review,
)
from app.models.enums import ModerationStatus, Polarity, ProductStatus, RunStatus

LOW_STOCK_MAX = 5  # "sắp hết": 1..5 units (UC15, MH-16)


@dataclass(frozen=True)
class ProductRow:
    product: Product
    brand: str
    avg_star: float | None
    review_count: int


@dataclass(frozen=True)
class Cell:
    n_pos: int
    n_neg: int
    n_neu: int
    n_total: int
    smoothed_score: float
    anomaly: str


def _review_stats():
    return (
        select(
            Review.product_id,
            func.avg(Review.star).label("avg_star"),
            func.count().label("review_count"),
        )
        .where(Review.moderation_status == ModerationStatus.VISIBLE)
        .group_by(Review.product_id)
        .subquery()
    )


class CatalogRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def brands(self) -> list[Brand]:
        return list(await self.db.scalars(select(Brand).order_by(Brand.name)))

    async def aspects(self) -> list[Aspect]:
        return list(await self.db.scalars(select(Aspect).order_by(Aspect.sort_order)))

    async def priors(self) -> dict[str, AspectPrior]:
        return {p.aspect_code: p for p in await self.db.scalars(select(AspectPrior))}

    def _product_query(self) -> tuple[Select, object]:
        stats = _review_stats()
        query = (
            select(Product, Brand.name, stats.c.avg_star, stats.c.review_count)
            .join(Brand, Brand.id == Product.brand_id)
            .outerjoin(stats, stats.c.product_id == Product.id)
        )
        return query, stats

    @staticmethod
    def _row(r) -> ProductRow:
        avg = None if r[2] is None else round(float(r[2]), 2)
        return ProductRow(r[0], r[1], avg, r[3] or 0)

    async def search(
        self,
        q: str | None,
        brand_id: int | None,
        price_min: int | None,
        price_max: int | None,
        sort: str,
        offset: int,
        limit: int,
    ) -> tuple[list[ProductRow], int]:
        query, stats = self._product_query()
        query = query.where(Product.status == ProductStatus.ACTIVE)
        if q:
            query = query.where(Product.name.icontains(q, autoescape=True))
        if brand_id is not None:
            query = query.where(Product.brand_id == brand_id)
        if price_min is not None:
            query = query.where(Product.price >= price_min)
        if price_max is not None:
            query = query.where(Product.price <= price_max)
        total = await self.db.scalar(select(func.count()).select_from(query.subquery()))
        order = {
            "price_asc": [Product.price.asc(), Product.id],
            "price_desc": [Product.price.desc(), Product.id],
            "rating": [
                stats.c.avg_star.desc().nulls_last(),
                stats.c.review_count.desc(),
                Product.id,
            ],
            "newest": [Product.created_at.desc(), Product.id.desc()],
        }[sort]
        rows = (await self.db.execute(query.order_by(*order).offset(offset).limit(limit))).all()
        return [self._row(r) for r in rows], total or 0

    async def admin_search(
        self,
        *,
        q: str | None,
        brand_id: int | None,
        stock_state: str | None,
        status: ProductStatus | None,
        sort_by: str | None,
        descending: bool,
        offset: int,
        limit: int,
    ) -> tuple[list[ProductRow], int]:
        """UC15 list: discontinued products included; `q` matches name or SKU."""
        query, stats = self._product_query()
        if q:
            query = query.where(
                Product.name.icontains(q, autoescape=True)
                | Product.sku.icontains(q, autoescape=True)
            )
        if brand_id is not None:
            query = query.where(Product.brand_id == brand_id)
        if stock_state == "low":
            query = query.where(Product.stock.between(1, LOW_STOCK_MAX))
        elif stock_state == "out":
            query = query.where(Product.stock == 0)
        if status is not None:
            query = query.where(Product.status == status)
        total = await self.db.scalar(select(func.count()).select_from(query.subquery()))
        column = {
            None: Product.id,
            "name": Product.name,
            "price": Product.price,
            "stock": Product.stock,
            "avg_star": stats.c.avg_star,
            "status": Product.status,
        }[sort_by]
        first = column.desc() if descending else column.asc()
        query = query.order_by(first.nulls_last(), Product.id.desc() if descending else Product.id)
        rows = (await self.db.execute(query.offset(offset).limit(limit))).all()
        return [self._row(r) for r in rows], total or 0

    async def get(self, product_id: int) -> ProductRow | None:
        query, _ = self._product_query()
        row = (await self.db.execute(query.where(Product.id == product_id))).first()
        return None if row is None else self._row(row)

    async def active_in_price_range(
        self, price_min: int | None, price_max: int | None
    ) -> list[ProductRow]:
        rows, _ = await self.search(None, None, price_min, price_max, "newest", 0, 10_000)
        return rows

    async def published_run(self) -> AnalysisRun | None:
        return await self.db.scalar(
            select(AnalysisRun).where(AnalysisRun.status == RunStatus.PUBLISHED)
        )

    async def cells(
        self, run_id: int, product_ids: list[int], aspect_codes: list[str] | None = None
    ) -> dict[tuple[int, str], Cell]:
        query = select(ProductAspectSummary).where(
            ProductAspectSummary.run_id == run_id,
            ProductAspectSummary.product_id.in_(product_ids),
        )
        if aspect_codes:
            query = query.where(ProductAspectSummary.aspect_code.in_(aspect_codes))
        return {
            (s.product_id, s.aspect_code): Cell(
                s.n_pos, s.n_neg, s.n_neu, s.n_total, s.smoothed_score, s.anomaly.value
            )
            for s in await self.db.scalars(query)
        }

    async def reviews(
        self,
        run: AnalysisRun | None,
        product_id: int,
        aspect: str | None,
        polarity: Polarity | None,
        offset: int,
        limit: int,
    ) -> tuple[list[tuple[Review, dict[str, Polarity]]], int]:
        """Visible reviews of a product, newest first, with their labels from the published run
        (only labels at or above tau, as in the statistics). Filter by aspect and polarity."""
        query = select(Review).where(
            Review.product_id == product_id, Review.moderation_status == ModerationStatus.VISIBLE
        )
        eff = effective_results_query(run).subquery() if run is not None else None
        if aspect is not None:
            if eff is None:
                return [], 0
            cond = [AspectSentiment.aspect_code == aspect, AspectSentiment.below_tau.is_(False)]
            if polarity is not None:
                cond.append(AspectSentiment.polarity == polarity)
            matching = (
                select(eff.c.review_id)
                .join(AspectSentiment, AspectSentiment.result_id == eff.c.result_id)
                .where(*cond)
            )
            query = query.where(Review.id.in_(matching))
        total = await self.db.scalar(select(func.count()).select_from(query.subquery()))
        page = list(
            await self.db.scalars(
                query.order_by(Review.posted_at.desc().nulls_last(), Review.id.desc())
                .offset(offset)
                .limit(limit)
            )
        )
        labels: dict[int, dict[str, Polarity]] = {r.id: {} for r in page}
        if page and eff is not None:
            rows = await self.db.execute(
                select(eff.c.review_id, AspectSentiment.aspect_code, AspectSentiment.polarity)
                .join(AspectSentiment, AspectSentiment.result_id == eff.c.result_id)
                .where(eff.c.review_id.in_(list(labels)), AspectSentiment.below_tau.is_(False))
            )
            for rid, code, pol in rows:
                labels[rid][code] = pol
        return [(r, labels[r.id]) for r in page], total or 0
