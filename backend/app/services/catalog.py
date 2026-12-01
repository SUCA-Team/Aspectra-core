"""UC01-UC03: product list, detail, aspect statistics, reviews by aspect."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.enums import AnomalyFlag, Polarity
from app.repositories.catalog import CatalogRepository, ProductRow
from app.schemas.catalog import (
    AspectStat,
    ProductAspects,
    ProductCard,
    ProductDetail,
    ReviewLabel,
    ReviewOut,
)
from app.services.scoring import enough_data, smoothed


def card(row: ProductRow) -> ProductCard:
    p = row.product
    return ProductCard(
        id=p.id,
        name=p.name,
        brand=row.brand,
        price=p.price,
        image_url=p.image_url,
        avg_star=row.avg_star,
        review_count=row.review_count,
    )


def not_found() -> AppError:
    return AppError(404, "NOT_FOUND", "Không tìm thấy sản phẩm.")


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
                fields={"price_min": "price_min phải nhỏ hơn hoặc bằng price_max"},
            )
        rows, total = await self.repo.search(**filters)
        return [card(r) for r in rows], total

    async def detail(self, product_id: int) -> ProductDetail:
        row = await self.repo.get(product_id)
        if row is None:
            raise not_found()
        p = row.product
        return ProductDetail(
            **card(row).model_dump(),
            brand_id=p.brand_id,
            specs=p.specs,
            data_group=p.data_group,
            stock=p.stock,
            status=p.status.value,
        )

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
                422, "VALIDATION_ERROR", "Khía cạnh không hợp lệ.", fields={"aspect": "unknown"}
            )
        if polarity is not None and aspect is None:
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Chọn khía cạnh trước khi lọc theo cực cảm xúc.",
                fields={"polarity": "requires aspect"},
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
                labels=[
                    ReviewLabel(aspect_code=code, polarity=pol)
                    for code, pol in sorted(labels.items(), key=lambda kv: order[kv[0]])
                ],
            )
            for r, labels in rows
        ], total
