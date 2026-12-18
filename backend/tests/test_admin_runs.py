"""Phụ lục C /admin/runs (UC21, UC23). Acceptance: TC-58, TC-59."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.models import AnalysisRun, AuditLog, BatchSchedule, Review
from app.models.enums import RunStatus, UserRole
from app.services.runs import RunService
from tests.batch_data import add_reviews, seed_catalog
from tests.conftest import ScriptedPredictor, bearer, login

pytestmark = pytest.mark.anyio


@pytest.fixture
async def admin(api, make_user):
    await make_user(UserRole.ADMIN, "admin@aspectra.vn")
    return bearer(await login(api, "admin@aspectra.vn"))


async def test_start_run_202_then_409(api, db, admin):
    await seed_catalog(db)
    r = await api.post("/admin/runs", json={"scope": "new"}, headers=admin)
    assert r.status_code == 202
    assert r.json()["status"] == "running" and r.json()["scope"] == "new"
    again = await api.post("/admin/runs", json={"scope": "all"}, headers=admin)
    assert again.status_code == 409 and again.json()["error"]["code"] == "RUN_IN_PROGRESS"
    listing = await api.get("/admin/runs", headers=admin)
    assert listing.json()["total"] == 1
    assert await db.scalar(select(AuditLog).where(AuditLog.action == "run.start"))


async def test_runs_forbidden_for_staff(api, make_user):
    await make_user(UserRole.CATEGORY_MANAGER, "nh@aspectra.vn")
    token = await login(api, "nh@aspectra.vn")
    r = await api.post("/admin/runs", json={"scope": "new"}, headers=bearer(token))
    assert r.status_code == 403


async def test_schedule_get_put(api, db, admin):
    r = await api.get("/admin/runs/schedule", headers=admin)
    assert r.status_code == 200 and r.json()["enabled"] is False
    r = await api.put(
        "/admin/runs/schedule",
        json={"enabled": True, "interval_days": 1, "run_time": "02:30"},
        headers=admin,
    )
    body = r.json()
    assert r.status_code == 200 and body["enabled"] and body["next_run_at"] is not None
    assert body["run_time"] == "02:30:00"
    log = await db.scalar(select(AuditLog).where(AuditLog.action == "batch.schedule_update"))
    assert log.detail["to"]["run_time"] == "02:30"
    bad = await api.put(
        "/admin/runs/schedule",
        json={"enabled": True, "interval_days": 0, "run_time": "02:30"},
        headers=admin,
    )
    assert bad.status_code == 422


async def _published_then_full_rerun(api, db, admin, make_runner, flipped: int):
    cat = await seed_catalog(db)
    texts = [f"r{i} BATTERY:positive:0.9" for i in range(100)]
    await add_reviews(db, cat["products"][0], texts)
    first = (await api.post("/admin/runs", json={"scope": "new"}, headers=admin)).json()
    await make_runner().run(first["id"])
    full = (await api.post("/admin/runs", json={"scope": "all"}, headers=admin)).json()
    model_b = ScriptedPredictor()
    model_b.override = {t: "BATTERY:negative:0.9" for t in texts[:flipped]}
    await make_runner(model_b).run(full["id"])
    return first["id"], full["id"]


async def test_tc58_tc59_sample_check_required_then_publish(api, db, admin, make_runner):
    first, full = await _published_then_full_rerun(api, db, admin, make_runner, flipped=10)
    diff = (await api.get(f"/admin/runs/{full}/diff", headers=admin)).json()
    assert diff["compared_with_run_id"] == first
    assert diff["reviews_compared"] == 100 and diff["reviews_flipped"] == 10
    assert diff["flip_rate"] == pytest.approx(0.10) and len(diff["flip_samples"]) == 10
    assert diff["flip_samples"][0]["changes"] == [
        {"aspect_code": "BATTERY", "old": "positive", "new": "negative"}
    ]

    product = await db.scalar(select(Review.product_id).limit(1))

    async def battery() -> tuple[int, int, int]:
        body = (await api.get(f"/products/{product}/aspects")).json()
        cell = next(a for a in body["aspects"] if a["code"] == "BATTERY")
        return body["run_id"], cell["n_pos"], cell["n_neg"]

    assert await battery() == (first, 100, 0)

    r = await api.post(f"/admin/runs/{full}/publish", json={}, headers=admin)  # TC-58
    assert r.status_code == 409 and r.json()["error"]["code"] == "SAMPLE_CHECK_REQUIRED"
    run = await db.get(AnalysisRun, full, populate_existing=True)
    assert run.status is RunStatus.PENDING_PUBLISH
    assert await battery() == (first, 100, 0)  # public figures unchanged

    r = await api.post(  # TC-59
        f"/admin/runs/{full}/publish", json={"sample_checked": True}, headers=admin
    )
    assert r.status_code == 200 and r.json()["status"] == "published"
    old = await db.get(AnalysisRun, first, populate_existing=True)
    assert old.status is RunStatus.SUPERSEDED
    assert await battery() == (full, 90, 10)  # the store now reads the new run


async def test_low_flip_rate_publishes_without_sample_check(api, db, admin, make_runner):
    _, full = await _published_then_full_rerun(api, db, admin, make_runner, flipped=2)
    r = await api.post(f"/admin/runs/{full}/publish", json={}, headers=admin)
    assert r.status_code == 200


async def test_reject_keeps_published_and_blocks_publish(api, db, admin, make_runner):
    first, full = await _published_then_full_rerun(api, db, admin, make_runner, flipped=0)
    r = await api.post(f"/admin/runs/{full}/reject", json={"note": "lệch"}, headers=admin)
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    again = await api.post(f"/admin/runs/{full}/publish", json={}, headers=admin)
    assert again.status_code == 409 and again.json()["error"]["code"] == "INVALID_TRANSITION"
    assert (await db.get(AnalysisRun, first, populate_existing=True)).status is RunStatus.PUBLISHED


async def test_tc62_scheduled_run_skipped_while_pending_publish(api, db, admin, make_runner):
    """TC-62: full rerun pending; schedule due -> no run, one batch.schedule_skipped row,
    next run moved one interval later; POST /admin/runs scope=new -> 409 PUBLISH_PENDING."""
    _, full = await _published_then_full_rerun(api, db, admin, make_runner, flipped=0)
    r = await api.put(
        "/admin/runs/schedule",
        json={"enabled": True, "interval_days": 1, "run_time": "02:00"},
        headers=admin,
    )
    assert r.status_code == 200
    schedule = await db.get(BatchSchedule, 1, populate_existing=True)
    due = datetime.now(UTC) - timedelta(minutes=5)
    schedule.next_run_at = due
    await db.commit()
    runs_before = await db.scalar(select(func.count()).select_from(AnalysisRun))

    assert await RunService(db, get_settings()).run_due_schedule() is None  # worker tick

    assert await db.scalar(select(func.count()).select_from(AnalysisRun)) == runs_before
    skipped = (
        await db.scalars(select(AuditLog).where(AuditLog.action == "batch.schedule_skipped"))
    ).all()
    assert len(skipped) == 1
    schedule = await db.get(BatchSchedule, 1, populate_existing=True)
    assert schedule.next_run_at == due + timedelta(days=1)

    r = await api.post("/admin/runs", json={"scope": "new"}, headers=admin)
    assert r.status_code == 409 and r.json()["error"]["code"] == "PUBLISH_PENDING"
    assert (await db.get(AnalysisRun, full, populate_existing=True)).status is (
        RunStatus.PENDING_PUBLISH
    )


async def test_tc63_invalid_interval_keeps_schedule_and_writes_no_audit(api, db, admin):
    """TC-63: schedule off; PUT interval_days = 0 -> 422; schedule unchanged; no audit row."""
    before = (await api.get("/admin/runs/schedule", headers=admin)).json()
    assert before["enabled"] is False
    audits_before = await db.scalar(select(func.count()).select_from(AuditLog))

    r = await api.put(
        "/admin/runs/schedule",
        json={"enabled": True, "interval_days": 0, "run_time": "03:00"},
        headers=admin,
    )
    assert r.status_code == 422 and "interval_days" in r.json()["error"]["fields"]
    assert (await api.get("/admin/runs/schedule", headers=admin)).json() == before
    assert await db.scalar(select(func.count()).select_from(AuditLog)) == audits_before


async def test_run_shows_model_name_and_schedule_flag(api, db, admin, make_runner):
    """BE-13: triggered_by is the same admin in both cases; only `scheduled` tells them apart."""
    await seed_catalog(db)
    manual = (await api.post("/admin/runs", json={"scope": "new"}, headers=admin)).json()
    assert manual["scheduled"] is False and manual["model_name"] == "test-model"
    await make_runner().run(manual["id"])
    await api.put(
        "/admin/runs/schedule",
        json={"enabled": True, "interval_days": 1, "run_time": "02:00"},
        headers=admin,
    )
    schedule = await db.get(BatchSchedule, 1, populate_existing=True)
    schedule.next_run_at = datetime.now(UTC) - timedelta(minutes=5)
    await db.commit()
    await RunService(db, get_settings()).run_due_schedule()
    items = (await api.get("/admin/runs", headers=admin)).json()["items"]
    assert [r["scheduled"] for r in items] == [True, False]
    assert items[0]["triggered_by"] == items[1]["triggered_by"]
    one = (await api.get(f"/admin/runs/{items[0]['id']}", headers=admin)).json()
    assert one["scheduled"] is True and one["model_name"] == "test-model"
