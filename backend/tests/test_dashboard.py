"""UC12: feedback dashboard (TC-50) and GET /admin/audit-logs (UC19, MH-21)."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, update

from app.core.config import get_settings
from app.models import Product, ProductAspectSummary, Review
from app.models.enums import UserRole
from app.services.dashboard import period_start
from app.services.runs import RunService
from tests.batch_data import P_NEG, add_reviews, seed_catalog
from tests.conftest import bearer, login
from tests.test_shopping import add_product

pytestmark = pytest.mark.anyio
C = 8


@pytest.fixture
async def manager(api, make_user):
    await make_user(UserRole.CATEGORY_MANAGER, "nganh@example.com", name="Quản lý ngành")
    return bearer(await login(api, "nganh@example.com"))


@pytest.fixture
async def admin(api, make_user):
    await make_user(UserRole.ADMIN, "qt@example.com", name="Quản trị A")
    return bearer(await login(api, "qt@example.com"))


async def publish(db, make_runner) -> int:
    run = await RunService(db, get_settings()).create_run("new", None)
    await make_runner().run(run.id)
    return run.id


async def dashboard(api, headers, **params) -> dict:
    r = await api.get("/dashboard/aspects", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def cell(body, product_id: int, aspect: str) -> dict:
    row = next(r for r in body["rows"] if r["product"]["id"] == product_id)
    return next(c for c in row["cells"] if c["aspect"] == aspect)


async def known_data(db) -> tuple[int, int, int]:
    """p0: Pin 6 chê, 3 khen, 1 trung tính (+1 nhãn dưới tau, không tính); p1: Pin 3 chê;
    p2 (hãng khác): một đánh giá Màn hình khen."""
    data = await seed_catalog(db, n_products=2)
    p0, p1 = data["products"]
    await add_reviews(
        db,
        p0,
        ["BATTERY:negative:0.9"] * 6
        + ["BATTERY:positive:0.9"] * 3
        + ["BATTERY:neutral:0.9", "BATTERY:negative:0.5"],
    )
    await add_reviews(db, p1, ["BATTERY:negative:0.95"] * 3)
    other = await add_product(db, name="Galaxy A51")
    await add_reviews(db, other.id, ["SCREEN:positive:0.9"])
    return p0, p1, other.id


async def test_tc50_smoothed_negative_matches_hand_computation(api, db, manager, make_runner):
    p0, p1, p2 = await known_data(db)
    run_id = await publish(db, make_runner)
    body = await dashboard(api, manager)
    assert body["run_id"] == run_id
    assert body["as_of"] is None  # no posting dates in this data

    battery = cell(body, p0, "BATTERY")
    assert battery == {
        "aspect": "BATTERY",
        "smoothed_negative": pytest.approx((6 + C * P_NEG) / (10 + C)),  # 8,4 / 18 = 0,4667
        "n_pos": 3,
        "n_neg": 6,
        "n_neu": 1,
        "n_total": 10,
        "enough_data": True,
        "anomaly": "none",
    }
    few = cell(body, p1, "BATTERY")  # 2a: fewer than 8 mentions
    assert few["n_total"] == 3 and few["enough_data"] is False
    assert few["smoothed_negative"] == pytest.approx((3 + C * P_NEG) / (3 + C))
    empty = cell(body, p2, "BATTERY")  # no mention: the prior itself
    assert empty["n_total"] == 0 and empty["smoothed_negative"] == pytest.approx(P_NEG)

    assert all(len(r["cells"]) == 10 for r in body["rows"])  # every aspect, display order
    assert body["summary"] == {
        "review_count": 15,
        "product_count": 3,
        "negative_rate": pytest.approx(9 / 14),  # 9 chê / 14 lượt nhắc từ tau trở lên
    }
    medians = {m["aspect"]: m["median_negative"] for m in body["aspect_medians"]}
    assert medians["BATTERY"] == pytest.approx((6 + C * P_NEG) / (10 + C))  # only p0 has 8+
    assert medians["SCREEN"] is None

    # period = all gives the same counts as the published summary table.
    stored = {
        (s.product_id, s.aspect_code): s
        for s in await db.scalars(
            select(ProductAspectSummary).where(ProductAspectSummary.run_id == run_id)
        )
    }
    for row in body["rows"]:
        for c in row["cells"]:
            s = stored[row["product"]["id"], c["aspect"]]
            assert (c["n_pos"], c["n_neg"], c["n_neu"], c["anomaly"]) == (
                s.n_pos,
                s.n_neg,
                s.n_neu,
                s.anomaly.value,
            )


async def test_period_and_brand_filters(api, db, manager, make_runner):
    p0, p1, p2 = await known_data(db)
    await publish(db, make_runner)
    today = datetime.now(ZoneInfo(get_settings().batch_timezone)).date()
    # p1's three reviews: today, 6 days ago (still in 7d), 7 days ago (only in 30d).
    ids = list(
        await db.scalars(select(Review.id).where(Review.product_id == p1).order_by(Review.id))
    )
    for rid, days in zip(ids, (0, 6, 7), strict=True):
        await db.execute(
            update(Review).where(Review.id == rid).values(posted_at=today - timedelta(days=days))
        )
    await db.commit()

    week = await dashboard(api, manager, period="7d")
    assert week["as_of"] == today.isoformat()
    assert [r["product"]["id"] for r in week["rows"]] == [p1]  # undated reviews only in "all"
    assert cell(week, p1, "BATTERY")["n_neg"] == 2
    assert week["summary"]["review_count"] == 2
    month = await dashboard(api, manager, period="30d")
    assert cell(month, p1, "BATTERY")["n_neg"] == 3

    brand_id = (await db.get(Product, p2)).brand_id
    samsung = await dashboard(api, manager, brand_id=brand_id)
    assert [r["product"]["id"] for r in samsung["rows"]] == [p2]
    assert samsung["summary"]["product_count"] == 1
    assert samsung["rows"][0]["product"]["brand"] == {"id": brand_id, "name": "Samsung"}

    nothing = await dashboard(api, manager, brand_id=999_999)  # 3a
    assert nothing["rows"] == [] and nothing["summary"]["negative_rate"] == 0

    r = await api.get("/dashboard/aspects", params={"period": "1y"}, headers=manager)
    assert r.status_code == 422


async def test_discontinued_hidden_and_before_publish(api, db, manager, make_runner):
    p0, p1, _ = await known_data(db)
    before = await dashboard(api, manager)
    assert before["run_id"] is None and before["rows"] == []
    await publish(db, make_runner)
    await db.execute(update(Product).where(Product.id == p1).values(status="discontinued"))
    await db.commit()
    ids = [r["product"]["id"] for r in (await dashboard(api, manager))["rows"]]
    assert p1 not in ids and p0 in ids


def test_period_start():
    today = date(2026, 12, 18)
    assert period_start("7d", today) == date(2026, 12, 12)
    assert period_start("90d", today) == date(2026, 9, 20)
    assert period_start("all", today) is None
    assert period_start("30d", None) is None  # no dated review: same as all


async def test_period_counts_back_from_latest_posting_date(api, db, manager, make_runner):
    """Sample data ends in 2020: 7d means the 7 days up to the latest posting date (option B)."""
    p0, p1, _ = await known_data(db)
    await publish(db, make_runner)
    ids = list(
        await db.scalars(select(Review.id).where(Review.product_id == p1).order_by(Review.id))
    )
    dates = (date(2020, 8, 17), date(2020, 8, 11), date(2020, 8, 10))
    for rid, posted in zip(ids, dates, strict=True):
        await db.execute(update(Review).where(Review.id == rid).values(posted_at=posted))
    future = date.today() + timedelta(days=400)  # a bad date in the data must not move the anchor
    await db.execute(
        update(Review).where(Review.product_id == p0).values(posted_at=date(2019, 1, 1))
    )
    first = await db.scalar(select(Review.id).where(Review.product_id == p0).order_by(Review.id))
    await db.execute(update(Review).where(Review.id == first).values(posted_at=future))
    await db.commit()

    week = await dashboard(api, manager, period="7d")
    assert week["as_of"] == "2020-08-17"
    assert [r["product"]["id"] for r in week["rows"]] == [p1]
    assert cell(week, p1, "BATTERY")["n_neg"] == 2  # 17/08 and 11/08; 10/08 is day 8
    assert cell(await dashboard(api, manager, period="30d"), p1, "BATTERY")["n_neg"] == 3
    assert (await dashboard(api, manager))["as_of"] == "2020-08-17"


async def test_dashboard_roles(api, make_user, admin):
    assert (await api.get("/dashboard/aspects")).status_code == 401
    assert (await api.get("/dashboard/aspects", headers=admin)).status_code == 403
    await make_user(UserRole.CS_AGENT, "cskh@example.com")
    cs = bearer(await login(api, "cskh@example.com"))
    assert (await api.get("/dashboard/aspects", headers=cs)).status_code == 403


# ---- GET /admin/audit-logs ---------------------------------------------------------------------


async def test_audit_logs(api, db, admin):
    new = {"full_name": "Bình CSKH", "email": "binh@example.com", "role": "cs_agent"}
    r = await api.post("/admin/users", json={**new, "password": "matkhau123"}, headers=admin)
    assert r.status_code == 201, r.text
    uid = r.json()["id"]
    r = await api.patch(f"/admin/users/{uid}", json={"is_locked": True}, headers=admin)
    assert r.status_code == 200, r.text
    await seed_catalog(db, n_products=0)
    run = await RunService(db, get_settings()).create_run("new", None, scheduled=True)  # no actor

    r = await api.get("/admin/audit-logs", headers=admin)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 3
    newest, middle, oldest = body["items"]
    assert (newest["action"], newest["actor"], newest["actor_id"]) == (
        "run.start",
        "Hệ thống",
        None,
    )
    assert (newest["target_type"], newest["target"]) == ("analysis_run", f"Lượt #{run.id}")
    assert (middle["action"], middle["target"]) == ("user.update", "Bình CSKH")
    assert middle["actor"] == "Quản trị A" and middle["detail"]
    assert (oldest["action"], oldest["target_id"]) == ("user.create", uid)
    assert "password" not in str(oldest["detail"]).lower()

    def actions(b):
        return [i["action"] for i in b["items"]]

    by_action = (await api.get("/admin/audit-logs?sort_by=action", headers=admin)).json()
    assert actions(by_action) == ["run.start", "user.create", "user.update"]
    by_actor = (await api.get("/admin/audit-logs?sort_by=actor&order=desc", headers=admin)).json()
    assert [i["actor"] for i in by_actor["items"]] == ["Quản trị A", "Quản trị A", "Hệ thống"]
    by_target = (await api.get("/admin/audit-logs?sort_by=target", headers=admin)).json()
    assert [i["target"] for i in by_target["items"]] == [
        "Bình CSKH",
        "Bình CSKH",
        f"Lượt #{run.id}",
    ]
    paged = (await api.get("/admin/audit-logs?size=2&page=2", headers=admin)).json()
    assert actions(paged) == ["user.create"] and paged["total"] == 3
    bad = await api.get("/admin/audit-logs?sort_by=detail", headers=admin)
    assert bad.status_code == 422


async def test_audit_logs_roles(api, manager):
    assert (await api.get("/admin/audit-logs")).status_code == 401
    assert (await api.get("/admin/audit-logs", headers=manager)).status_code == 403
