"""RecommendationService (UC04, mục 5.3.6). Reads only the published run; scoring rules come
from ScoringService, so the ranking uses the same formula as the product page."""

import math

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.repositories.catalog import CatalogRepository
from app.schemas.catalog import Recommendation, RecommendedAspect
from app.services.catalog import GENERAL, card
from app.services.scoring import composite, enough_data, smoothed

# "Được xếp cao vì" is kept for at most this many products, and at most half of the list.
TOP_RANKS = 3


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


def percent(x: float) -> int:
    """Half rounds up, like Math.round in the Frontend; Python's round(12.5) is 12."""
    return math.floor(x * 100 + 0.5)


def _rank_key(r: Recommendation) -> tuple[int, int, int]:
    """Score as shown to buyers (0-100); on a tie, more mentions first (UC04 step 5)."""
    return (
        -percent(r.score),
        -sum(a.n_total for a in r.aspects),
        r.product.id,
    )


def explain(r: Recommendation, names: dict[str, str], praised: bool) -> str:
    """UC04 step 6: raw rates and mentions, as in the statistics table (TC-14); aspects without
    enough data are named with their count instead of a rate (6a, TC-66)."""
    sentences = []
    rated = [
        f"{percent(a.positive_rate)}% đánh giá khen "
        f"{'chung' if a.code == GENERAL else names[a.code].lower()} trên {a.n_total} lượt nhắc"
        for a in r.aspects
        if a.enough_data
    ]
    if rated:
        lead = "Được xếp cao vì" if praised else "Xếp hạng như vậy vì"
        sentences.append(f"{lead} {', '.join(rated)}.")
    thin = [
        f"{names[a.code].lower()} ({a.n_total} lượt nhắc)" for a in r.aspects if not a.enough_data
    ]
    if thin:
        sentences.append(f"Chưa đủ dữ liệu ở {', '.join(thin)}.")
    return " ".join(sentences)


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
                fields={"aspects": "Chọn ít nhất một khía cạnh."},
            )
        unknown = [c for c in chosen if c not in aspects]
        if unknown:
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Khía cạnh không hợp lệ.",
                fields={"aspects": f"Mã khía cạnh không hợp lệ: {', '.join(unknown)}."},
            )
        products = await self.repo.active_in_price_range(price_min, price_max)
        if not products:  # TC-16
            return []
        run = await self.repo.published_run()
        cells = await self.repo.cells(run.id, [p.product.id for p in products]) if run else {}
        priors = await self.repo.priors()

        ranked: list[Recommendation] = []
        for row in products:
            items = []
            for code in chosen:
                prior = priors[code]
                cell = cells.get((row.product.id, code))
                n_pos, n_total = (cell.n_pos, cell.n_total) if cell else (0, 0)
                items.append(
                    RecommendedAspect(
                        code=code,
                        smoothed_score=cell.smoothed_score
                        if cell
                        else smoothed(0, 0, prior.p_global, prior.c_value),
                        positive_rate=n_pos / n_total if n_total else None,
                        n_total=n_total,
                        enough_data=enough_data(n_total, prior.c_value),
                    )
                )
            ranked.append(
                Recommendation(
                    product=card(row, cells),
                    score=composite([i.smoothed_score for i in items]),
                    enough_data=all(i.enough_data for i in items),
                    explanation="",  # depends on the final position, set below
                    aspects=items,
                )
            )
        ranked.sort(key=_rank_key)
        result = interleave(
            [r for r in ranked if r.enough_data],
            [r for r in ranked if not r.enough_data],
            self.s.recommend_explore_every,
        )[:limit]
        names = {code: a.name_vi for code, a in aspects.items()}
        top = min(TOP_RANKS, len(result) // 2)
        for i, r in enumerate(result):
            r.explanation = explain(r, names, praised=i < top and r.enough_data)
        return result
