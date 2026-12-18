"""UC01-UC03: product list, detail, aspect statistics, reviews by aspect."""

from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.batch.reference_data import SMOOTHING_C
from app.core.errors import AppError
from app.models.enums import AnomalyFlag, Polarity
from app.repositories.catalog import CatalogRepository, Cell, ProductRow
from app.schemas.catalog import (
    AspectHighlight,
    AspectStat,
    ProductAspects,
    ProductCard,
    ProductDetail,
    ReviewLabel,
    ReviewOut,
)
from app.services.scoring import enough_data, smoothed

GENERAL = "GENERAL"  # "Đánh giá chung": never a highlight


def _highlight(cells: dict[str, Cell], count: Literal["n_pos", "n_neg"]) -> AspectHighlight | None:
    """Highest share; on a tie, more mentions. None when nothing was praised (or criticised)."""
    best = max(
        (
            (getattr(c, count) / c.n_total, c.n_total, code)
            for code, c in cells.items()
            if code != GENERAL and enough_data(c.n_total, SMOOTHING_C) and getattr(c, count) > 0
        ),
        default=None,
    )
    if best is None:
        return None
    return AspectHighlight(aspect_code=best[2], ratio=best[0], n_total=best[1])


def card(row: ProductRow, cells: dict[tuple[int, str], Cell]) -> ProductCard:
    """`cells`: published statistics, at least every aspect of this product."""
    p = row.product
    own = {code: c for (pid, code), c in cells.items() if pid == p.id}
    return ProductCard(
        id=p.id,
        name=p.name,
        brand=row.brand,
        brand_id=p.brand_id,
        price=p.price,
        image_url=p.image_url,
        avg_star=row.avg_star,
        review_count=row.review_count,
        stock=p.stock,
        is_new=not any(enough_data(c.n_total, SMOOTHING_C) for c in own.values()),
        top_praise=_highlight(own, "n_pos"),
        top_complaint=_highlight(own, "n_neg"),
    )


def not_found() -> AppError:
    return AppError(404, "NOT_FOUND", "Không tìm thấy sản phẩm.")


def detail(row: ProductRow, cells: dict[tuple[int, str], Cell]) -> ProductDetail:
    p = row.product
    return ProductDetail(
        **card(row, cells).model_dump(),
        sku=p.sku,
        description=p.description,
        images=p.images,
        specs=p.specs,
        data_group=p.data_group,
        status=p.status.value,
    )


class CatalogService:
    def __init__(self, db: AsyncSession) -> None:
        self.repo = CatalogRepository(db)

    async def search(self, **filters) -> tuple[list[ProductCard], int]:
        if (
            filters["price_min"] is not None
            and filters["price_max"] is not None
            and filters["price_min"] > filters["price_max"]
        ):
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Khoảng giá không hợp lệ.",
                fields={"price_min": "Giá từ phải nhỏ hơn hoặc bằng giá đến."},
            )
        rows, total = await self.repo.search(**filters)
        cells = await self._published_cells([r.product.id for r in rows])
        return [card(r, cells) for r in rows], total

    async def _published_cells(self, product_ids: list[int]) -> dict[tuple[int, str], Cell]:
        run = await self.repo.published_run()
        return await self.repo.cells(run.id, product_ids) if run else {}

    async def detail(self, product_id: int) -> ProductDetail:
        row = await self.repo.get(product_id)
        if row is None:
            raise not_found()
        return detail(row, await self._published_cells([row.product.id]))

    async def details(self, rows: list[ProductRow]) -> list[ProductDetail]:
        cells = await self._published_cells([r.product.id for r in rows])
        return [detail(r, cells) for r in rows]

    async def aspects(self, product_id: int) -> ProductAspects:
        if await self.repo.get(product_id) is None:
            raise not_found()
        run = await self.repo.published_run()
        cells = await self.repo.cells(run.id, [product_id]) if run else {}
        priors = await self.repo.priors()
        stats = []
        for a in await self.repo.aspects():
            cell = cells.get((product_id, a.code))
            prior = priors.get(a.code)
            if cell is None:  # before the first published run: prior only (UC02 3b)
                score = smoothed(0, 0, prior.p_global, prior.c_value) if prior else 0.0
                n = (0, 0, 0, 0)
                anomaly = AnomalyFlag.NONE
            else:
                score = cell.smoothed_score
                n = (cell.n_pos, cell.n_neg, cell.n_neu, cell.n_total)
                anomaly = AnomalyFlag(cell.anomaly)
            c = prior.c_value if prior else 8.0
            stats.append(
                AspectStat(
                    code=a.code,
                    name_vi=a.name_vi,
                    n_pos=n[0],
                    n_neg=n[1],
                    n_neu=n[2],
                    n_total=n[3],
                    smoothed_score=score,
                    enough_data=enough_data(n[3], c),
                    anomaly=anomaly,
                )
            )
        return ProductAspects(product_id=product_id, run_id=run.id if run else None, aspects=stats)

    async def reviews(
        self,
        product_id: int,
        aspect: str | None,
        polarity: Polarity | None,
        offset: int,
        limit: int,
    ) -> tuple[list[ReviewOut], int]:
        if await self.repo.get(product_id) is None:
            raise not_found()
        codes = {a.code for a in await self.repo.aspects()}
        if aspect is not None and aspect not in codes:
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Khía cạnh không hợp lệ.",
                fields={"aspect": "Mã khía cạnh không có trong hệ thống."},
            )
        if polarity is not None and aspect is None:
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Chọn khía cạnh trước khi lọc theo cực cảm xúc.",
                fields={"polarity": "Cần chọn khía cạnh trước."},
            )
        run = await self.repo.published_run()
        rows, total = await self.repo.reviews(run, product_id, aspect, polarity, offset, limit)
        order = {a.code: a.sort_order for a in await self.repo.aspects()}
        return [
            ReviewOut(
                id=r.id,
                content=r.content,
                star=r.star,
                posted_at=r.posted_at,
                source=r.source,
                labels=[
                    ReviewLabel(aspect_code=code, polarity=pol)
                    for code, pol in sorted(labels.items(), key=lambda kv: order[kv[0]])
                ],
            )
            for r, labels in rows
        ], total
