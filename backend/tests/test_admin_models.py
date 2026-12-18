"""Phụ lục C /admin/models (UC20, UC22) and the rollback after a rejected or failed full rerun.
Acceptance: TC-57."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.batch.worker import BatchWorker
from app.core.config import get_settings
from app.models import (
    AnalysisRun,
    AuditLog,
    ModelVersion,
    Review,
    ReviewAspectFeedback,
)
from app.models.enums import ModelStatus, Polarity, ReviewSource, RunStatus, UserRole
from tests.batch_data import add_reviews, seed_catalog
from tests.conftest import ScriptedPredictor, bearer, login, session_on

pytestmark = pytest.mark.anyio

TEXTS = [f"r{i} BATTERY:positive:0.9" for i in range(20)]


@pytest.fixture
async def admin(api, make_user):
    await make_user(UserRole.ADMIN, "admin@aspectra.vn", name="Quản trị A")
    return bearer(await login(api, "admin@aspectra.vn"))


async def add_candidate(db, name: str = "v2") -> ModelVersion:
    model = ModelVersion(
        name=name,
        encoder="vinai/phobert-base-v2",
        artifact_path=f"models/{name}",
        temperature=0.59,
        tau=0.8,
        others_threshold=0.39,
        f1_aspect=0.9,
        f1_sentiment=0.7,
        metrics={"ece": 0.03, "bootstrap": {"sentiment_f1_diff_ci95": [-0.01, 0.02]}},
        status=ModelStatus.CANDIDATE,
    )
    db.add(model)
    await db.commit()
    return model


async def published_world(api, db, admin, make_runner) -> dict:
    """Model v1 active with one published run; candidate v2 waiting."""
    cat = await seed_catalog(db)
    await add_reviews(db, cat["products"][0], TEXTS)
    first = (await api.post("/admin/runs", json={"scope": "new"}, headers=admin)).json()
    await make_runner().run(first["id"])
    return {
        "v1": cat["model"].id,
        "v2": (await add_candidate(db)).id,
        "first": first["id"],
        "product": cat["products"][0],
    }


async def statuses(db) -> dict[str, str]:
    rows = await db.execute(
        select(ModelVersion.name, ModelVersion.status).execution_options(populate_existing=True)
    )
    return {name: status.value for name, status in rows}


async def status_of(db, model_id: int) -> ModelStatus:
    return (await db.get(ModelVersion, model_id, populate_existing=True)).status


async def actions(db) -> list[str]:
    return list(await db.scalars(select(AuditLog.action).order_by(AuditLog.id)))


async def test_tc57_approve_keeps_public_figures_until_publish(api, db, admin, make_runner):
    w = await published_world(api, db, admin, make_runner)
    url = f"/products/{w['product']}/aspects"
    before = (await api.get(url)).json()

    r = await api.post(
        f"/admin/models/{w['v2']}/approve", json={"note": "F1 tốt hơn"}, headers=admin
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert {m["name"]: m["status"] for m in body["models"]} == {
        "v2": "active",
        "test-model": "retired",
    }
    v2 = next(m for m in body["models"] if m["name"] == "v2")
    assert v2["approved_by"] == "Quản trị A" and v2["approved_at"] is not None
    run = body["run"]
    assert (run["scope"], run["status"], run["model_version_id"]) == ("all", "running", w["v2"])
    log = await db.scalar(select(AuditLog).where(AuditLog.action == "model.approve"))
    assert log.detail == {"note": "F1 tốt hơn", "previous": w["v1"]}

    assert (await api.get(url)).json() == before  # still the old published run
    await make_runner().run(run["id"])
    rerun = await db.get(AnalysisRun, run["id"], populate_existing=True)
    assert rerun.status is RunStatus.PENDING_PUBLISH
    assert (await api.get(url)).json() == before  # until UC23

    r = await api.post(
        f"/admin/runs/{run['id']}/publish", json={"sample_checked": True}, headers=admin
    )
    assert r.status_code == 200, r.text
    assert await statuses(db) == {"test-model": "retired", "v2": "active"}


async def test_approve_conflicts_change_nothing(api, db, admin, make_runner):
    w = await published_world(api, db, admin, make_runner)
    r = await api.post(f"/admin/models/{w['v1']}/approve", json={}, headers=admin)
    assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_TRANSITION"
    assert (await api.post("/admin/models/9999/approve", json={}, headers=admin)).status_code == 404

    running = (await api.post("/admin/runs", json={"scope": "new"}, headers=admin)).json()
    r = await api.post(f"/admin/models/{w['v2']}/approve", json={}, headers=admin)
    assert r.status_code == 409 and r.json()["error"]["code"] == "RUN_IN_PROGRESS"
    assert await statuses(db) == {"test-model": "active", "v2": "candidate"}
    assert "model.approve" not in await actions(db)

    await make_runner().run(running["id"])
    full = (await api.post("/admin/runs", json={"scope": "all"}, headers=admin)).json()
    await make_runner().run(full["id"])  # same model, waiting for UC23
    r = await api.post(f"/admin/models/{w['v2']}/approve", json={}, headers=admin)
    assert r.status_code == 409 and r.json()["error"]["code"] == "PUBLISH_PENDING"
    assert await statuses(db) == {"test-model": "active", "v2": "candidate"}


async def test_reject_candidate_then_restore(api, db, admin, make_runner):
    w = await published_world(api, db, admin, make_runner)
    r = await api.post(f"/admin/models/{w['v2']}/reject", json={"note": "Pin giảm"}, headers=admin)
    assert r.status_code == 200, r.text
    assert [(m["name"], m["status"]) for m in r.json()["models"]] == [("v2", "retired")]
    assert await statuses(db) == {"test-model": "active", "v2": "retired"}
    again = await api.post(f"/admin/models/{w['v2']}/reject", json={}, headers=admin)
    assert again.status_code == 409

    r = await api.post(f"/admin/models/{w['v2']}/restore", json={}, headers=admin)
    assert r.status_code == 200, r.text
    assert r.json()["models"][0]["status"] == "candidate"
    # Only retired versions, and only when there is no candidate (UC20 3a).
    for model_id in (w["v2"], w["v1"]):
        r = await api.post(f"/admin/models/{model_id}/restore", json={}, headers=admin)
        assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_TRANSITION"
    v3 = ModelVersion(
        name="v0",
        encoder="x",
        artifact_path="x",
        temperature=1,
        tau=0.8,
        others_threshold=0.4,
        status=ModelStatus.RETIRED,
        approved_at=datetime.now(UTC),
    )
    db.add(v3)
    await db.commit()
    r = await api.post(f"/admin/models/{v3.id}/restore", json={}, headers=admin)
    assert r.status_code == 409 and "ứng viên" in r.json()["error"]["message"]
    assert await actions(db) == ["run.start", "model.reject", "model.restore"]


async def test_uc23_reject_brings_old_model_back(api, db, admin, make_runner):
    w = await published_world(api, db, admin, make_runner)
    run = (await api.post(f"/admin/models/{w['v2']}/approve", json={}, headers=admin)).json()["run"]
    await make_runner().run(run["id"])
    r = await api.post(
        f"/admin/runs/{run['id']}/reject", json={"note": "Lệch nhiều"}, headers=admin
    )
    assert r.status_code == 200, r.text
    assert await statuses(db) == {"test-model": "active", "v2": "retired"}
    log = await db.scalar(select(AuditLog).where(AuditLog.action == "model.rollback"))
    assert log.target_id == w["v1"]
    assert log.detail == {"retired": w["v2"], "run_id": run["id"], "reason": "run_rejected"}
    # New analyses run on v1 again: a scheduled-style run uses the active model.
    nxt = (await api.post("/admin/runs", json={"scope": "new"}, headers=admin)).json()
    assert nxt["model_version_id"] == w["v1"]


async def test_failed_rerun_brings_old_model_back(api, db, admin, make_runner):
    w = await published_world(api, db, admin, make_runner)
    run = (await api.post(f"/admin/models/{w['v2']}/approve", json={}, headers=admin)).json()["run"]
    assert await make_runner(ScriptedPredictor(fail_on="r3 ")).run(run["id"]) is None
    assert (await db.get(AnalysisRun, run["id"], populate_existing=True)).status is RunStatus.FAILED
    assert await statuses(db) == {"test-model": "active", "v2": "retired"}
    log = await db.scalar(select(AuditLog).where(AuditLog.action == "model.rollback"))
    assert log.actor_id is None and log.detail["reason"] == "run_failed"


async def test_interrupted_rerun_brings_old_model_back(api, db, db_conn, admin, make_runner):
    w = await published_world(api, db, admin, make_runner)
    await api.post(f"/admin/models/{w['v2']}/approve", json={}, headers=admin)
    worker = BatchWorker(None, lambda: session_on(db_conn), None, get_settings())
    assert await worker.recover() == 1  # the process died during the rerun
    assert await statuses(db) == {"test-model": "active", "v2": "retired"}


async def test_rerun_of_same_model_rejected_keeps_models(api, db, admin, make_runner):
    w = await published_world(api, db, admin, make_runner)
    full = (await api.post("/admin/runs", json={"scope": "all"}, headers=admin)).json()
    await make_runner().run(full["id"])
    r = await api.post(f"/admin/runs/{full['id']}/reject", json={}, headers=admin)
    assert r.status_code == 200
    assert await statuses(db) == {"test-model": "active", "v2": "candidate"}
    assert "model.rollback" not in await actions(db)
    assert w


async def test_overview(api, db, admin, make_runner):
    w = await published_world(api, db, admin, make_runner)
    v1 = await db.get(ModelVersion, w["v1"])
    v1.created_at = datetime.now(UTC) - timedelta(days=40)
    old = ModelVersion(
        name="v0",
        encoder="x",
        artifact_path="x",
        temperature=1,
        tau=0.8,
        others_threshold=0.4,
        status=ModelStatus.RETIRED,
        approved_at=datetime.now(UTC),
    )
    db.add(old)
    await db.commit()
    # Author feedback: two reviews with a correction, one only confirming the model.
    ids = list(await db.scalars(select(Review.id).where(Review.source == ReviewSource.VISFD)))
    rows = [
        (ids[0], Polarity.NEGATIVE, Polarity.POSITIVE),
        (ids[1], None, Polarity.POSITIVE),  # aspect removed
        (ids[2], Polarity.POSITIVE, Polarity.POSITIVE),  # confirmed
    ]
    for rid, pol, model_pol in rows:
        db.add(
            ReviewAspectFeedback(
                review_id=rid,
                aspect_code="BATTERY",
                polarity=pol,
                model_polarity=model_pol,
                model_confidence=0.9,
            )
        )
    await db.commit()

    r = await api.get("/admin/models", headers=admin)
    assert r.status_code == 200, r.text
    body = r.json()
    assert [(m["name"], m["status"]) for m in body["items"]] == [
        ("test-model", "active"),
        ("v2", "candidate"),
        ("v0", "retired"),
    ]
    assert body["items"][1]["metrics"]["bootstrap"] == {"sentiment_f1_diff_ci95": [-0.01, 0.02]}
    assert (body["corrected_reviews"], body["corrected_target"]) == (2, 780)
    assert (body["days_since_training"], body["retrain_after_days"]) == (40, 90)
    assert len(body["aspect_priors"]) == 10
    assert body["aspect_priors"][0]["c_value"] == 8

    one = await api.get(f"/admin/models/{w['v2']}", headers=admin)
    assert one.status_code == 200 and one.json()["tau"] == pytest.approx(0.8)
    assert (await api.get("/admin/models/9999", headers=admin)).status_code == 404


async def test_models_admin_only(api, make_user):
    assert (await api.get("/admin/models")).status_code == 401
    await make_user(UserRole.CATEGORY_MANAGER, "nh@aspectra.vn")
    manager = bearer(await login(api, "nh@aspectra.vn"))
    assert (await api.get("/admin/models", headers=manager)).status_code == 403
    r = await api.post("/admin/models/1/approve", json={}, headers=manager)
    assert r.status_code == 403
