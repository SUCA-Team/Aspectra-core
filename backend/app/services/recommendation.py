"""RecommendationService (UC04, mục 5.3.6). Reads only the published run; scoring rules come
from ScoringService, so the ranking uses the same formula as the product page."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.repositories.catalog import CatalogRepository
from app.schemas.catalog import Recommendation, RecommendedAspect
from app.services.catalog import card
from app.services.scoring import composite, enough_data, smoothed


def interleave(ready: list, exploring: list, every: int) -> list:
    """UC04 step 5: rank by score, but every `every`-th slot (5, 10, ...) goes to the best
    remaining product without enough data, so new products still get shown."""
    out, ready, exploring = [], list(ready), list(exploring)
    while ready or exploring:
        slot = len(out) + 1
        if exploring and (not ready or (every > 0 and slot % every == 0)):
            out.append(exploring.pop(0))
        else:
            out.append(ready.pop(0))
    return out


class RecommendationService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.repo = CatalogRepository(db)
        self.s = settings

    async def recommend(
        self,
        aspect_codes: list[str],
        price_min: int | None,
        price_max: int | None,
        limit: int,
    ) -> list[Recommendation]:
        aspects = {a.code: a for a in await self.repo.aspects()}
        chosen = list(dict.fromkeys(aspect_codes))  # keep order, drop duplicates
        if not chosen:  # TC-15
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Hãy chọn ít nhất một khía cạnh.",
                fields={"aspects": "at least one aspect"},
            )
        unknown = [c for c in chosen if c not in aspects]
        if unknown:
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Khía cạnh không hợp lệ.",
                fields={"aspects": f"unknown: {', '.join(unknown)}"},
            )
        products = await self.repo.active_in_price_range(price_min, price_max)
        if not products:  # TC-16
            return []
        run = await self.repo.published_run()
        cells = (
            await self.repo.cells(run.id, [p.product.id for p in products], chosen) if run else {}
        )
        priors = await self.repo.priors()

        scored: list[tuple[float, bool, Recommendation]] = []
        for row in products:
            items, parts = [], []
            for code in chosen:
                prior = priors[code]
                cell = cells.get((row.product.id, code))
                n_pos, n_total = (cell.n_pos, cell.n_total) if cell else (0, 0)
                score = (
                    cell.smoothed_score if cell else smoothed(0, 0, prior.p_global, prior.c_value)
                )
                ok = enough_data(n_total, prior.c_value)
                rate = n_pos / n_total if n_total else None
                items.append(
                    RecommendedAspect(
                        code=code,
                        smoothed_score=score,
                        positive_rate=rate,
                        n_total=n_total,
                        enough_data=ok,
                    )
                )
                name = aspects[code].name_vi.lower()
                if ok:  # TC-14: raw rate and mentions, as in the statistics table
                    parts.append(
                        f"{round(rate * 100)}% đánh giá khen {name} trên {n_total} lượt nhắc"
                    )
                else:  # UC04 6a
                    parts.append(f"chưa đủ dữ liệu thống kê về {name} ({n_total} lượt nhắc)")
            all_ok = all(i.enough_data for i in items)
            prefix = "Được xếp cao vì " if all_ok else "Sản phẩm còn ít đánh giá: "
            total_score = composite([i.smoothed_score for i in items])
            scored.append(
                (
                    total_score,
                    all_ok,
                    Recommendation(
                        product=card(row),
                        score=total_score,
                        enough_data=all_ok,
                        explanation=prefix + "; ".join(parts) + ".",
                        aspects=items,
                    ),
                )
            )
        scored.sort(key=lambda x: (-x[0], x[2].product.id))
        ready = [r for _, ok, r in scored if ok]
        exploring = [r for _, ok, r in scored if not ok]
        return interleave(ready, exploring, self.s.recommend_explore_every)[:limit]
