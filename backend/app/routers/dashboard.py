"""Phụ lục C: /dashboard/aspects (UC12). Category managers only."""

from fastapi import APIRouter

from app.core.config import get_settings
from app.core.db import DbSession
from app.core.deps import CategoryPrincipal
from app.core.errors import ErrorResponse
from app.schemas.dashboard import DashboardOut, DashboardPeriod
from app.services.dashboard import DashboardService

router = APIRouter(prefix="/dashboard", tags=["admin: dashboard"])


@router.get("/aspects", responses={c: {"model": ErrorResponse} for c in (401, 403)})
async def dashboard_aspects(
    _: CategoryPrincipal,
    db: DbSession,
    period: DashboardPeriod = "all",
    brand_id: int | None = None,
) -> DashboardOut:
    """Smoothed negative score per product and aspect from the published run, filtered by posting
    date and brand: the last 7, 30 or 90 days up to as_of (the latest posting date, at most today),
    as_of included, or all. run_id is null before the first
    published run."""
    return await DashboardService(db, get_settings()).aspects(period, brand_id)
