"""BatchRunner + RunService (UC21, Hình 5.12) and rules 3a/3b (decisions 30/11/2026).
Acceptance: TC-23."""

from datetime import UTC, datetime, time, timedelta

import pytest
from sqlalchemy import func, select, update

from app.batch.worker import BatchWorker
from app.core.config import get_settings
from app.core.errors import AppError
from app.models import (
    AnalysisResult,
    AnalysisRun,
    AuditLog,
    BatchSchedule,
    ProductAspectSummary,
    Review,
    User,
)
from app.models.enums import AnomalyFlag, ModerationStatus, RunStatus, UserRole
from app.services.runs import RunService
from tests.batch_data import add_reviews, seed_catalog
from tests.conftest import ScriptedPredictor

pytestmark = pytest.mark.anyio


def service(db) -> RunService:
    return RunService(db, get_settings())


async def summary(db, run_id, product_id, aspect="BATTERY") -> ProductAspectSummary:
    return await db.get(ProductAspectSummary, (run_id, product_id, aspect))


async def results_count(db, run_id) -> int:
    return await db.scalar(
        select(func.count()).select_from(AnalysisResult).where(AnalysisResult.run_id == run_id)
    )


async def test_tc23_200_reviews_below_tau_not_counted(db, make_runner):
    cat = await seed_catalog(db)
    p = cat["products"][0]
    # 150 confident positives, 50 positives below tau (0.6 < 0.80)
    await add_reviews(db, p, ["BATTERY:positive:0.95"] * 150 + ["BATTERY:positive:0.60"] * 50)
    run = await service(db).create_run("new", None)
    outcome = await make_runner().run(run.id)

    assert outcome.status is RunStatus.PUBLISHED and outcome.reviews_analysed == 200
    assert outcome.below_tau_labels == 50
    assert await results_count(db, run.id) == 200
    cell = await summary(db, run.id, p)
    assert (cell.n_pos, cell.n_total) == (150, 150)  # below-tau labels excluded
    # every product x aspect has a row (products without reviews get the prior)
    assert (
        await db.scalar(
            select(func.count())
            .select_from(ProductAspectSummary)
            .where(ProductAspectSummary.run_id == run.id)
        )
        == 3 * 10
    )


async def test_new_run_analyses_only_new_reviews_but_counts_all(db, make_runner):
    cat = await seed_catalog(db)
    p = cat["products"][0]
    await add_reviews(db, p, ["BATTERY:negative:0.9"] * 10)
    first = await service(db).create_run("new", None)
    await make_runner().run(first.id)
    await add_reviews(db, p, ["BATTERY:positive:0.9"] * 2)

    second = await service(db).create_run("new", None)
    await make_runner().run(second.id)
    assert await results_count(db, second.id) == 2
    cell = await summary(db, second.id, p)
    assert (cell.n_neg, cell.n_pos, cell.n_total) == (10, 2, 12)
    await db.refresh(first)
    assert first.status is RunStatus.SUPERSEDED
    published = (
        await db.scalars(select(AnalysisRun.id).where(AnalysisRun.status == RunStatus.PUBLISHED))
    ).all()
    assert published == [second.id]


async def test_3a_3b_review_written_during_pending_publish(db, make_runner):
    cat = await seed_catalog(db)
    p = cat["products"][0]
    admin = User(email="admin@aspectra.vn", password_hash="x", full_name="A", role=UserRole.ADMIN)
    db.add(admin)
    await db.commit()
    await add_reviews(db, p, ["BATTERY:positive:0.9"] * 5)
    first = await service(db).create_run("new", None)
    await make_runner().run(first.id)

    full = await service(db).create_run("all", admin.id)
    outcome = await make_runner().run(full.id)
    assert outcome.status is RunStatus.PENDING_PUBLISH
    [late] = await add_reviews(db, p, ["BATTERY:negative:0.9"])

    # 3b: scheduled run skipped while a full rerun waits for UC23; manual run refused.
    assert await service(db).create_run("new", None, scheduled=True) is None
    assert await db.scalar(select(AuditLog).where(AuditLog.action == "batch.schedule_skipped"))
    with pytest.raises(AppError) as exc:
        await service(db).create_run("new", admin.id)
    assert exc.value.code == "PUBLISH_PENDING"

    await service(db).publish(admin, full.id, sample_checked=False, note=None)
    nxt = await service(db).create_run("new", None, scheduled=True)
    await make_runner().run(nxt.id)
    analysed = (
        await db.scalars(select(AnalysisResult.review_id).where(AnalysisResult.run_id == nxt.id))
    ).all()
    assert analysed == [late]
    cell = await summary(db, nxt.id, p)
    assert (cell.n_pos, cell.n_neg) == (5, 1)


async def test_one_run_at_a_time_including_uc22(db):
    cat = await seed_catalog(db)
    await service(db).create_run("new", None)
    for scope, kwargs in (("new", {}), ("all", {"model_version_id": cat["model"].id})):
        with pytest.raises(AppError) as exc:
            await service(db).create_run(scope, None, **kwargs)
        assert exc.value.status_code == 409 and exc.value.code == "RUN_IN_PROGRESS"


async def test_failure_marks_failed_and_keeps_published(db, make_runner):
    cat = await seed_catalog(db)
    p = cat["products"][0]
    await add_reviews(db, p, ["BATTERY:positive:0.9"] * 3)
    first = await service(db).create_run("new", None)
    await make_runner().run(first.id)
    await add_reviews(db, p, ["boom BATTERY:positive:0.9"])

    second = await service(db).create_run("new", None)
    assert await make_runner(ScriptedPredictor(fail_on="boom")).run(second.id) is None
    await db.refresh(second)
    await db.refresh(first)
    assert second.status is RunStatus.FAILED and second.finished_at is not None
    assert first.status is RunStatus.PUBLISHED


async def test_held_reviews_not_analysed_or_counted(db, make_runner):
    cat = await seed_catalog(db)
    p = cat["products"][0]
    ids = await add_reviews(db, p, ["BATTERY:negative:0.9"] * 3)
    await db.execute(
        update(Review).where(Review.id == ids[0]).values(moderation_status=ModerationStatus.HELD)
    )
    await db.commit()
    run = await service(db).create_run("new", None)
    await make_runner().run(run.id)
    assert await results_count(db, run.id) == 2
    assert (await summary(db, run.id, p)).n_neg == 2


async def test_anomaly_flag_written(db, make_runner):
    cat = await seed_catalog(db, n_products=5)
    ps = cat["products"]
    for pid in ps[:4]:
        await add_reviews(db, pid, ["BATTERY:positive:0.9"] * 18 + ["BATTERY:negative:0.9"] * 2)
    await add_reviews(db, ps[4], ["BATTERY:negative:0.9"] * 20)
    run = await service(db).create_run("new", None)
    await make_runner().run(run.id)
    assert (await summary(db, run.id, ps[4])).anomaly is AnomalyFlag.HIGH_NEGATIVE
    assert (await summary(db, run.id, ps[0])).anomaly is AnomalyFlag.NONE


async def test_worker_marks_interrupted_runs_failed(db, db_conn):
    await seed_catalog(db)
    run = await service(db).create_run("new", None)
    from tests.conftest import session_on

    worker = BatchWorker(None, lambda: session_on(db_conn), None, get_settings())
    assert await worker.recover() == 1
    await db.refresh(run)
    assert run.status is RunStatus.FAILED


async def test_schedule_due_creates_run_and_advances(db):
    await seed_catalog(db)
    admin = User(email="admin@aspectra.vn", password_hash="x", full_name="A", role=UserRole.ADMIN)
    db.add(admin)
    await db.commit()
    sched = await service(db).set_schedule(admin, True, 7, time(2, 0))
    assert sched.next_run_at > datetime.now(UTC)
    local = sched.next_run_at.astimezone(__import__("zoneinfo").ZoneInfo("Asia/Ho_Chi_Minh"))
    assert (local.hour, local.minute) == (2, 0)

    assert await service(db).run_due_schedule() is None  # not due yet
    due = sched.next_run_at
    run = await service(db).run_due_schedule(now=due + timedelta(minutes=1))
    assert run is not None and run.triggered_by == admin.id and not run.full_rerun
    sched = await db.get(BatchSchedule, 1)
    await db.refresh(sched)
    assert sched.next_run_at == due + timedelta(days=7)
