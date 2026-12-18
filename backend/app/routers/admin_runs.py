"""Phụ lục C: /admin/runs (UC21, UC23) and /admin/models/{id}/monitoring (UC20)."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import DbSession
from app.core.deps import AdminPrincipal
from app.core.errors import ErrorResponse
from app.models import AnalysisRun, BatchSchedule
from app.models.enums import MonitorMetric
from app.schemas.common import Page, PageParams
from app.schemas.models import DecisionIn, ModelApproved, ModelOut, ModelsChanged, ModelsOverview
from app.schemas.runs import (
    DiffOut,
    MonitoringPoint,
    PublishIn,
    RejectIn,
    RunCreate,
    RunOut,
    ScheduleIn,
    ScheduleOut,
)
from app.services.models import ModelAdminService
from app.services.runs import RunService

router = APIRouter(prefix="/admin", tags=["admin: batch"])
_e = {r: {"model": ErrorResponse} for r in (401, 403)}
_e404 = {**_e, 404: {"model": ErrorResponse}}
_e409 = {**_e404, 409: {"model": ErrorResponse}}


def _worker(request: Request):
    return getattr(request.app.state, "batch_worker", None)


async def _runs_out(runs: list[AnalysisRun], db: AsyncSession, request: Request) -> list[RunOut]:
    info = await RunService(db, get_settings()).describe(runs)
    return [_run_out(r, *info[r.id], request) for r in runs]


async def _one(run: AnalysisRun, db: AsyncSession, request: Request) -> RunOut:
    return (await _runs_out([run], db, request))[0]


def _run_out(run: AnalysisRun, model_name: str, scheduled: bool, request: Request) -> RunOut:
    worker = _worker(request)
    progress = worker.progress(run.id) if worker else None
    return RunOut(
        id=run.id,
        model_version_id=run.model_version_id,
        model_name=model_name,
        scheduled=scheduled,
        scope="all" if run.full_rerun else "new",
        status=run.status,
        triggered_by=run.triggered_by,
        started_at=run.started_at,
        finished_at=run.finished_at,
        published_at=run.published_at,
        processed=progress.processed if progress else None,
        total=progress.total if progress else None,
    )


def _schedule_out(s: BatchSchedule) -> ScheduleOut:
    return ScheduleOut(
        enabled=s.enabled,
        interval_days=s.interval_days,
        run_time=s.run_time,
        next_run_at=s.next_run_at,
        set_by=s.set_by,
        updated_at=s.updated_at,
    )


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED, responses=_e409)
async def start_run(
    data: RunCreate, principal: AdminPrincipal, db: DbSession, request: Request
) -> RunOut:
    run = await RunService(db, get_settings()).create_run(data.scope, principal.user.id)
    worker = _worker(request)
    if worker is not None and worker.active:
        worker.submit(run.id)  # otherwise the lock-holding process picks it up on its next tick
    return await _one(run, db, request)


@router.get("/runs", responses=_e)
async def list_runs(
    _: AdminPrincipal, db: DbSession, request: Request, paging: Annotated[PageParams, Depends()]
) -> Page[RunOut]:
    runs, total = await RunService(db, get_settings()).list_runs(paging.offset, paging.size)
    return Page(
        items=await _runs_out(runs, db, request),
        page=paging.page,
        size=paging.size,
        total=total,
    )


@router.get("/runs/schedule", responses=_e)
async def get_schedule(_: AdminPrincipal, db: DbSession) -> ScheduleOut:
    return _schedule_out(await RunService(db, get_settings()).get_schedule())


@router.put("/runs/schedule", responses=_e)
async def set_schedule(data: ScheduleIn, principal: AdminPrincipal, db: DbSession) -> ScheduleOut:
    schedule = await RunService(db, get_settings()).set_schedule(
        principal.user, data.enabled, data.interval_days, data.run_time
    )
    return _schedule_out(schedule)


@router.get("/runs/{run_id}", responses=_e404)
async def get_run(run_id: int, _: AdminPrincipal, db: DbSession, request: Request) -> RunOut:
    return await _one(await RunService(db, get_settings()).get_run(run_id), db, request)


@router.get("/runs/{run_id}/diff", responses=_e404)
async def run_diff(run_id: int, _: AdminPrincipal, db: DbSession) -> DiffOut:
    return DiffOut(**await RunService(db, get_settings()).diff(run_id))


@router.post("/runs/{run_id}/publish", responses=_e409)
async def publish_run(
    run_id: int, data: PublishIn, principal: AdminPrincipal, db: DbSession, request: Request
) -> RunOut:
    run = await RunService(db, get_settings()).publish(
        principal.user, run_id, data.sample_checked, data.note
    )
    return await _one(run, db, request)


@router.post("/runs/{run_id}/reject", responses=_e409)
async def reject_run(
    run_id: int, data: RejectIn, principal: AdminPrincipal, db: DbSession, request: Request
) -> RunOut:
    run = await RunService(db, get_settings()).reject(principal.user, run_id, data.note)
    return await _one(run, db, request)


@router.get("/models/{model_id}/monitoring", responses=_e404)
async def monitoring(
    model_id: int,
    _: AdminPrincipal,
    db: DbSession,
    metric_code: MonitorMetric | None = None,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
) -> list[MonitoringPoint]:
    rows = await RunService(db, get_settings()).monitoring(
        model_id, metric_code, date_from, date_to
    )
    return [MonitoringPoint(**r) for r in rows]


# ---- UC20, UC22: model versions ----------------------------------------------------------------


@router.get("/models", responses=_e)
async def list_models(_: AdminPrincipal, db: DbSession) -> ModelsOverview:
    """Versions (active, candidate, then retired newest first), current smoothing constants and
    the QT-04 counters: author-corrected reviews against ~780, days since training."""
    return await ModelAdminService(db, get_settings()).overview()


@router.get("/models/{model_id}", responses=_e404)
async def get_model(model_id: int, _: AdminPrincipal, db: DbSession) -> ModelOut:
    return await ModelAdminService(db, get_settings()).get(model_id)


@router.post("/models/{model_id}/approve", responses=_e409)
async def approve_model(
    model_id: int, data: DecisionIn, principal: AdminPrincipal, db: DbSession, request: Request
) -> ModelApproved:
    """UC22: the candidate becomes active for new analyses, the old model is retired and a full
    rerun starts. Public figures keep reading the published run until UC23."""
    models, run = await ModelAdminService(db, get_settings()).approve(
        principal.user, model_id, data.note
    )
    worker = _worker(request)
    if worker is not None and worker.active:
        worker.submit(run.id)
    return ModelApproved(models=models, run=await _one(run, db, request))


@router.post("/models/{model_id}/reject", responses=_e409)
async def reject_model(
    model_id: int, data: DecisionIn, principal: AdminPrincipal, db: DbSession
) -> ModelsChanged:
    """UC22 3a: the current model stays; the candidate is retired."""
    models = await ModelAdminService(db, get_settings()).reject(principal.user, model_id, data.note)
    return ModelsChanged(models=models)


@router.post("/models/{model_id}/restore", responses=_e409)
async def restore_model(
    model_id: int, data: DecisionIn, principal: AdminPrincipal, db: DbSession
) -> ModelsChanged:
    """UC20 step 3: a retired version becomes the candidate again (409 INVALID_TRANSITION when
    it is not retired or a candidate exists)."""
    models = await ModelAdminService(db, get_settings()).restore(
        principal.user, model_id, data.note
    )
    return ModelsChanged(models=models)
