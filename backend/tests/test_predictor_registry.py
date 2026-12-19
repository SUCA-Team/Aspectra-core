"""PredictorRegistry: one predictor per model version (artifact_path), at most two in memory;
approval (UC22) and rollback switch the model used by /analyze; a batch run uses its own model."""

import pytest
from sqlalchemy import select

from app.core import predictor as predictor_module
from app.core.config import get_settings
from app.core.predictor import STUB, PredictorRegistry
from app.models import AnalysisResult, AspectSentiment, ModelVersion
from app.models.enums import ModelStatus, UserRole
from tests.batch_data import add_reviews, seed_catalog
from tests.conftest import ScriptedPredictor, bearer, login

pytestmark = pytest.mark.anyio


class Named(ScriptedPredictor):
    def __init__(self, name: str) -> None:
        super().__init__()
        self.name = name


@pytest.fixture
def registry(monkeypatch):
    """Real-model mode with a fake loader that records what it loads."""
    settings = get_settings().model_copy(update={"acsa_predictor": "phobert"})
    reg = PredictorRegistry(settings)
    loads: list[str] = []

    def fake_load(key: str):
        loads.append(key)
        return Named(key)

    monkeypatch.setattr(reg, "_load", fake_load)
    monkeypatch.setattr(predictor_module, "_registry", reg)
    reg.loads = loads
    return reg


def test_stub_mode_serves_the_stand_in_for_every_version():
    reg = PredictorRegistry(get_settings().model_copy(update={"acsa_predictor": "stub"}))
    assert reg._key("phobert-base-v2-s42") == STUB
    assert reg._key("builtin:stub") == STUB


def test_builtin_versions_use_the_stand_in_even_in_real_mode(registry):
    assert registry._key("builtin:stub") == STUB
    assert registry._key("phobert-base-v2-s42") == "phobert-base-v2-s42"


def test_cached_and_at_most_two_models_keeping_the_active_one(registry):
    registry.activate("a")
    assert registry.active().name == "a"
    assert registry.get("a") is registry.active()  # loaded once
    registry.get("b")
    registry.get("c")  # drops b (oldest, not active), keeps a
    assert list(registry._loaded) == ["a", "c"]
    assert registry.loads == ["a", "b", "c"]


@pytest.fixture
async def admin(api, make_user):
    await make_user(UserRole.ADMIN, "admin@aspectra.vn")
    return bearer(await login(api, "admin@aspectra.vn"))


async def add_candidate(db, artifact: str) -> ModelVersion:
    model = ModelVersion(
        name=artifact,
        encoder="vinai/phobert-base-v2",
        artifact_path=artifact,
        temperature=1.16,
        tau=0.8,
        others_threshold=0.22,
        status=ModelStatus.CANDIDATE,
    )
    db.add(model)
    await db.commit()
    return model


async def test_approval_and_rollback_switch_the_active_model(api, db, admin, registry, make_runner):
    cat = await seed_catalog(db)  # active version: artifact "builtin:test"
    await add_reviews(db, cat["products"][0], ["BATTERY:positive:0.9"] * 3)
    first = (await api.post("/admin/runs", json={"scope": "new"}, headers=admin)).json()
    await make_runner().run(first["id"])
    registry.activate(cat["model"].artifact_path)
    assert registry.active_artifact == STUB

    candidate = await add_candidate(db, "phobert-base-v2-s42")
    r = await api.post(f"/admin/models/{candidate.id}/approve", json={}, headers=admin)
    assert r.status_code == 200, r.text
    assert registry.active_artifact == "phobert-base-v2-s42"

    # The full rerun runs on the approved model, not on the one /analyze used before.
    rerun = r.json()["run"]["id"]
    await make_runner(registry).run(rerun)
    assert registry.loads[-1] == "phobert-base-v2-s42"
    labels = await db.scalar(
        select(AspectSentiment.aspect_code)
        .join(AnalysisResult)
        .where(AnalysisResult.run_id == rerun)
        .limit(1)
    )
    assert labels == "BATTERY"

    # UC23 rejects the rerun: the previous model is active again (decision 02/12).
    r = await api.post(f"/admin/runs/{rerun}/reject", json={}, headers=admin)
    assert r.status_code == 200, r.text
    assert registry.active_artifact == STUB


async def test_startup_without_any_model_uses_the_stand_in(db):
    reg = PredictorRegistry(get_settings())
    assert reg.active_artifact == STUB
    assert await db.scalar(select(ModelVersion.id)) is None


async def test_run_uses_the_monitoring_baseline_of_its_model(tmp_path, registry, make_runner):
    import json

    folder = tmp_path / "phobert-base-v2-s42"
    folder.mkdir()
    dist = {a: [0.6, 0.25, 0.1, 0.05] for a in ["BATTERY", "CAMERA"]}
    (folder / "monitoring_baseline.json").write_text(json.dumps({"prediction_distribution": dist}))
    runner = make_runner(registry, models_root=tmp_path)
    monitor = runner._monitor_for("phobert-base-v2-s42")
    assert monitor.baseline.prediction_distribution["BATTERY"] == (0.6, 0.25, 0.1, 0.05)
    assert runner._monitor_for("builtin:stub") is runner.monitor
    assert runner._monitor_for("missing-folder") is runner.monitor
