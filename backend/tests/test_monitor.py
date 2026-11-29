"""ModelMonitor (Bảng 5.55). Acceptance: TC-60, TC-61."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import insert

from app.batch.monitor import MonitorBaseline, psi
from app.core.config import get_settings
from app.core.latency import LatencyRecorder
from app.models import (
    AnalysisRun,
    Order,
    OrderItem,
    Review,
    ReviewAspectFeedback,
    RunMetric,
    User,
)
from app.models.enums import (
    MonitorMetric,
    OrderStatus,
    PaymentMethod,
    Polarity,
    ReviewSource,
    RunStatus,
    UserRole,
)
from app.services.runs import RunService
from tests.batch_data import add_reviews, seed_catalog
from tests.conftest import bearer, login

pytestmark = pytest.mark.anyio


def test_tc61_psi_value():
    value = psi((0.60, 0.25, 0.10, 0.05), (0.40, 0.30, 0.20, 0.10))
    assert abs(value - 0.194) <= 0.001


def test_psi_zero_share_replaced():
    assert psi((1.0, 0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0)) == 0.0
    assert psi((0.5, 0.5, 0.0, 0.0), (0.5, 0.4, 0.1, 0.0)) > 0  # 0 -> 0.0001, no division error


async def metric(db, run_id, code: MonitorMetric) -> RunMetric:
    return await db.get(RunMetric, (run_id, code))


async def run_once(db, make_runner, **kwargs):
    run = await RunService(db, get_settings()).create_run("new", None)
    await make_runner(**kwargs).run(run.id)
    return run


async def test_tc61_psi_through_batch(db, make_runner):
    cat = await seed_catalog(db)
    p = cat["products"][0]
    scripts = (
        ["none"] * 400
        + ["BATTERY:positive:0.9"] * 300
        + ["BATTERY:negative:0.9"] * 200
        + ["BATTERY:neutral:0.9"] * 100
    )
    await add_reviews(db, p, [f"r{i} {s}" for i, s in enumerate(scripts)])
    from app.batch.reference_data import ASPECTS

    dist = {code: (1.0, 0.0, 0.0, 0.0) for code, _ in ASPECTS}
    dist["BATTERY"] = (0.60, 0.25, 0.10, 0.05)
    base = MonitorBaseline(frozenset(), None, None, dist)
    run = await run_once(db, make_runner, baseline=base)
    m = await metric(db, run.id, MonitorMetric.PREDICTION_PSI)
    assert abs(m.value - 0.194) <= 0.001 and m.sample_size == 1000
    assert m.threshold == pytest.approx(0.25) and m.flagged is False


async def test_psi_without_baseline_is_recorded_unflagged(db, make_runner):
    cat = await seed_catalog(db)
    await add_reviews(db, cat["products"][0], ["BATTERY:positive:0.9"] * 3)
    run = await run_once(db, make_runner)
    m = await metric(db, run.id, MonitorMetric.PREDICTION_PSI)
    assert m.baseline is None and m.threshold is None and m.flagged is False


async def test_below_tau_band_and_minimum_sample(db, make_runner):
    cat = await seed_catalog(db)
    p = cat["products"][0]
    await add_reviews(db, p, ["BATTERY:positive:0.5"] * 50)  # 50 labels, all below tau
    small = await run_once(db, make_runner)
    m = await metric(db, small.id, MonitorMetric.BELOW_TAU_RATE)
    assert m.value == 1.0 and m.sample_size == 50
    assert m.threshold is None and m.flagged is False  # chưa đủ mẫu (< 200)

    await add_reviews(db, p, ["BATTERY:positive:0.5"] * 150 + ["BATTERY:positive:0.9"] * 150)
    big = await run_once(db, make_runner)
    m = await metric(db, big.id, MonitorMetric.BELOW_TAU_RATE)
    assert m.value == pytest.approx(0.5) and m.sample_size == 300
    assert m.threshold == pytest.approx(0.2773) and m.flagged is True


async def test_latency_p95_flag(db, make_runner):
    cat = await seed_catalog(db)
    await add_reviews(db, cat["products"][0], ["BATTERY:positive:0.9"])
    rec = LatencyRecorder()
    for _ in range(90):
        rec.record(80.0)
    for _ in range(10):
        rec.record(300.0)
    run = await run_once(db, make_runner, latency=rec)
    m = await metric(db, run.id, MonitorMetric.LATENCY_P95_MS)
    assert m.value == 300.0 and m.sample_size == 100 and m.flagged is True


async def test_oov_and_mean_length(db, make_runner):
    cat = await seed_catalog(db)
    await add_reviews(db, cat["products"][0], ["pin trâu lạ BATTERY:positive:0.9"] * 200)
    base = MonitorBaseline(frozenset({"pin", "trâu"}), 0.10, 4.0, None)
    run = await run_once(db, make_runner, baseline=base)
    oov = await metric(db, run.id, MonitorMetric.OOV_RATE)
    assert oov.value == pytest.approx(0.5) and oov.threshold == pytest.approx(0.15)
    assert oov.flagged is True  # 2 of 4 words not in vocab
    length = await metric(db, run.id, MonitorMetric.MEAN_LENGTH)
    # normalize() splits glued punctuation: "BATTERY:positive:0.9" -> 2 syllables, 5 in total;
    # 5.0 lies inside 4.0 +/- 30% -> not flagged.
    assert length.value == pytest.approx(5.0) and length.flagged is False
    assert length.threshold == pytest.approx(5.2)


async def _user_reviews(db, product_ids: list[int], scripts: list[str]) -> list[int]:
    buyer = User(email="buyer@example.com", password_hash="x", full_name="B", role=UserRole.BUYER)
    db.add(buyer)
    await db.flush()
    review_ids = []
    for i, script in enumerate(scripts):
        order = Order(
            code=f"DH{i:05d}",
            user_id=buyer.id,
            idempotency_key=uuid.uuid4(),
            status=OrderStatus.DELIVERED,
            payment_method=PaymentMethod.COD,
            subtotal=1_000_000,
            shipping_fee=0,
            total=1_000_000,
            recipient_name="B",
            phone="090",
            address="HCM",
        )
        db.add(order)
        await db.flush()
        pid = product_ids[i % len(product_ids)]
        item = OrderItem(
            order_id=order.id, product_id=pid, product_name="x", unit_price=1_000_000, quantity=1
        )
        db.add(item)
        await db.flush()
        review = Review(
            product_id=pid, order_item_id=item.id, source=ReviewSource.USER, content=script, star=4
        )
        db.add(review)
        await db.flush()
        review_ids.append(review.id)
    await db.commit()
    return review_ids


async def test_tc60_author_correction_flag_and_monitoring_api(db, make_runner, api, make_user):
    cat = await seed_catalog(db)
    model_id = cat["model"].id
    now = datetime.now(UTC)
    # Four earlier scheduled runs of this model with author_correction_rate = 0.10 (baseline).
    for _ in range(4):
        prev = AnalysisRun(
            model_version_id=model_id,
            status=RunStatus.SUPERSEDED,
            finished_at=now,
            published_at=now,
        )
        db.add(prev)
        await db.flush()
        db.add(
            RunMetric(
                run_id=prev.id,
                metric_code=MonitorMetric.AUTHOR_CORRECTION_RATE,
                value=0.10,
                baseline=None,
                sample_size=300,
            )
        )
    await db.commit()

    script = "BATTERY:positive:0.9 CAMERA:positive:0.9 SCREEN:positive:0.9"
    ids = await _user_reviews(db, cat["products"], [script] * 100)  # 300 model aspects
    feedback = (
        [  # 60 corrections + 5 confirmations (same polarity: not a correction)
            {
                "review_id": rid,
                "aspect_code": "BATTERY",
                "polarity": Polarity.NEGATIVE,
                "model_polarity": Polarity.POSITIVE,
                "model_confidence": 0.9,
            }
            for rid in ids[:60]
        ]
        + [
            {
                "review_id": rid,
                "aspect_code": "CAMERA",
                "polarity": Polarity.POSITIVE,
                "model_polarity": Polarity.POSITIVE,
                "model_confidence": 0.9,
            }
            for rid in ids[60:65]
        ]
    )
    await db.execute(insert(ReviewAspectFeedback), feedback)
    await db.commit()

    run = await run_once(db, make_runner)
    m = await metric(db, run.id, MonitorMetric.AUTHOR_CORRECTION_RATE)
    assert m.value == pytest.approx(0.20) and m.sample_size == 300
    assert m.baseline == pytest.approx(0.10) and m.threshold == pytest.approx(0.15)
    assert m.flagged is True

    await make_user(UserRole.ADMIN, "admin@aspectra.vn")
    token = await login(api, "admin@aspectra.vn")
    r = await api.get(
        f"/admin/models/{model_id}/monitoring",
        params={"metric_code": "author_correction_rate"},
        headers=bearer(token),
    )
    assert r.status_code == 200
    last = r.json()[-1]
    assert last["run_id"] == run.id and last["flagged"] is True
    assert last["threshold"] == pytest.approx(0.15) and last["value"] == pytest.approx(0.20)
    assert len(r.json()) == 5


async def test_monitoring_unknown_model_404(api, make_user):
    await make_user(UserRole.ADMIN, "admin@aspectra.vn")
    token = await login(api, "admin@aspectra.vn")
    r = await api.get("/admin/models/9999/monitoring", headers=bearer(token))
    assert r.status_code == 404
