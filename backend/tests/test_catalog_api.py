"""Bảng 5.56 catalogue and recommendations (UC01-UC04). Acceptance: TC-01 .. TC-16."""

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models import Brand, Product
from app.services.recommendation import interleave
from app.services.runs import RunService
from app.services.scoring import composite
from tests.batch_data import add_reviews, seed_catalog

pytestmark = pytest.mark.anyio


async def add_product(db, brand: str, name: str, price: int) -> int:
    b = await db.scalar(select(Brand).where(Brand.name == brand))
    if b is None:
        b = Brand(name=brand)
        db.add(b)
        await db.flush()
    p = Product(brand_id=b.id, name=name, price=price, data_group="A", stock=5)
    db.add(p)
    await db.commit()
    return p.id


async def publish(db, make_runner) -> int:
    run = await RunService(db, get_settings()).create_run("new", None)
    await make_runner().run(run.id)
    return run.id


@pytest.fixture
async def shop(db):
    await seed_catalog(db, n_products=0)
    ids = {
        "A51": await add_product(db, "Samsung", "Samsung Galaxy A51", 7_990_000),
        "A50s": await add_product(db, "Samsung", "Samsung Galaxy A50s", 7_790_000),
        "A71": await add_product(db, "Samsung", "Samsung Galaxy A71", 10_490_000),
        "Pulse": await add_product(db, "Novaa", "Novaa Pulse 5", 4_490_000),
    }
    return ids


# ---- UC01 -----------------------------------------------------------------------------------


async def test_tc01_search_by_name(api, shop):
    r = await api.get("/products", params={"q": "A51"})
    assert [p["name"] for p in r.json()["items"]] == ["Samsung Galaxy A51"]


async def test_tc02_brand_price_sort(api, db, shop):
    brands = {b["name"]: b["id"] for b in (await api.get("/brands")).json()}
    r = await api.get(
        "/products",
        params={"brand_id": brands["Samsung"], "price_max": 8_000_000, "sort": "price_asc"},
    )
    items = r.json()["items"]
    assert [p["name"] for p in items] == ["Samsung Galaxy A50s", "Samsung Galaxy A51"]
    assert all(p["brand"] == "Samsung" and p["price"] <= 8_000_000 for p in items)


async def test_tc03_no_match_is_empty_200(api, shop):
    r = await api.get("/products", params={"price_max": 1000})
    assert r.status_code == 200 and r.json()["items"] == [] and r.json()["total"] == 0


async def test_tc04_pagination(api, db):
    await seed_catalog(db, n_products=60)
    first = (await api.get("/products", params={"size": 50})).json()
    second = (await api.get("/products", params={"size": 50, "page": 2})).json()
    assert len(first["items"]) == 50 and len(second["items"]) == 10 and first["total"] == 60
    assert (await api.get("/products", params={"size": 51})).status_code == 422


async def test_invalid_price_range_422(api, shop):
    r = await api.get("/products", params={"price_min": 9_000_000, "price_max": 1_000_000})
    assert r.status_code == 422 and "price_min" in r.json()["error"]["fields"]


async def test_rating_sort_and_card_fields(api, db, shop):
    await add_reviews(db, shop["Pulse"], ["x"] * 2)  # star 4
    r = await api.get("/products", params={"sort": "rating"})
    top = r.json()["items"][0]
    assert top["name"] == "Novaa Pulse 5" and top["avg_star"] == 4.0 and top["review_count"] == 2
    assert set(top) == {"id", "name", "brand", "price", "image_url", "avg_star", "review_count"}


# ---- UC02 -----------------------------------------------------------------------------------


async def test_tc05_tc06_aspects_from_published_run(api, db, make_runner, shop):
    pid = shop["A51"]
    await add_reviews(
        db,
        pid,
        ["BATTERY:positive:0.9"] * 7 + ["BATTERY:negative:0.9"] * 3 + ["SCREEN:negative:0.9"] * 4,
    )
    run_id = await publish(db, make_runner)
    r = await api.get(f"/products/{pid}/aspects")
    body = r.json()
    assert body["run_id"] == run_id and len(body["aspects"]) == 10  # TC-05: ten aspects
    by_code = {a["code"]: a for a in body["aspects"]}
    battery = by_code["BATTERY"]
    assert (battery["n_pos"], battery["n_neg"], battery["n_total"]) == (7, 3, 10)
    assert battery["enough_data"] is True and battery["name_vi"] == "Pin"
    screen = by_code["SCREEN"]  # TC-06: 4 mentions -> not enough data, count shown
    assert screen["n_total"] == 4 and screen["enough_data"] is False


async def test_tc07_new_product_without_reviews(api, db, make_runner, shop):
    await publish(db, make_runner)
    detail = (await api.get(f"/products/{shop['A71']}")).json()
    assert detail["review_count"] == 0 and detail["avg_star"] is None
    assert detail["specs"] == {} and detail["brand"] == "Samsung"
    aspects = (await api.get(f"/products/{shop['A71']}/aspects")).json()["aspects"]
    assert all(a["n_total"] == 0 and not a["enough_data"] for a in aspects)
    assert all(0 < a["smoothed_score"] < 1 for a in aspects)  # prior, no division by zero


async def test_aspects_before_any_run(api, shop):
    body = (await api.get(f"/products/{shop['A51']}/aspects")).json()
    assert body["run_id"] is None and len(body["aspects"]) == 10


@pytest.mark.parametrize("path", ["/products/999999", "/products/999999/aspects"])
async def test_tc08_unknown_product_404(api, shop, path):
    r = await api.get(path)
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"


# ---- UC03 -----------------------------------------------------------------------------------


async def test_tc09_reviews_by_aspect_and_polarity(api, db, make_runner, shop):
    pid = shop["A51"]
    await add_reviews(
        db,
        pid,
        [
            "BATTERY:negative:0.9 CAMERA:positive:0.9",
            "BATTERY:positive:0.9",
            "BATTERY:negative:0.5",  # below tau: not shown as a label, not matched
        ],
    )
    await publish(db, make_runner)
    r = await api.get(
        f"/products/{pid}/reviews", params={"aspect": "BATTERY", "polarity": "negative"}
    )
    items = r.json()["items"]
    assert len(items) == 1 and r.json()["total"] == 1
    assert items[0]["star"] == 4
    assert {(lab["aspect_code"], lab["polarity"]) for lab in items[0]["labels"]} == {
        ("BATTERY", "negative"),
        ("CAMERA", "positive"),
    }
    all_reviews = (await api.get(f"/products/{pid}/reviews")).json()
    assert all_reviews["total"] == 3


async def test_tc10_no_matching_review(api, db, make_runner, shop):
    await add_reviews(db, shop["A51"], ["BATTERY:positive:0.9"])
    await publish(db, make_runner)
    r = await api.get(
        f"/products/{shop['A51']}/reviews", params={"aspect": "STORAGE", "polarity": "positive"}
    )
    assert r.status_code == 200 and r.json()["items"] == [] and r.json()["total"] == 0


@pytest.mark.parametrize(
    "params",
    [{"aspect": "BATTERY_X"}, {"polarity": "negative"}, {"aspect": "BATTERY", "polarity": "bad"}],
)
async def test_reviews_invalid_filters_422(api, shop, params):
    r = await api.get(f"/products/{shop['A51']}/reviews", params=params)
    assert r.status_code == 422


# ---- UC04 -----------------------------------------------------------------------------------


async def test_tc12_tc14_ranking_and_explanation(api, db, make_runner, shop):
    x, y = shop["A51"], shop["Pulse"]
    await add_reviews(db, x, ["BATTERY:positive:0.9"] * 95 + ["BATTERY:negative:0.9"] * 5)
    await add_reviews(db, y, ["BATTERY:positive:0.9"])
    await publish(db, make_runner)
    r = await api.get("/recommendations", params={"aspects": "BATTERY"})
    ids = [rec["product"]["id"] for rec in r.json()]
    assert ids.index(x) < ids.index(y)  # TC-12
    rec = {rec["product"]["id"]: rec for rec in r.json()}
    assert rec[y]["enough_data"] is False and "chưa đủ dữ liệu" in rec[y]["explanation"]
    assert rec[x]["enough_data"] is True
    assert "95% đánh giá khen pin trên 100 lượt nhắc" in rec[x]["explanation"]  # TC-14
    assert rec[x]["aspects"][0]["positive_rate"] == pytest.approx(0.95)


def test_tc13_composite_is_mean():
    assert composite([0.80, 0.60]) == pytest.approx(0.70)


async def test_composite_over_two_aspects(api, db, make_runner, shop):
    pid = shop["A51"]
    await add_reviews(db, pid, ["BATTERY:positive:0.9 CAMERA:negative:0.9"] * 10)
    await publish(db, make_runner)
    rec = next(
        r
        for r in (await api.get("/recommendations", params={"aspects": "BATTERY,CAMERA"})).json()
        if r["product"]["id"] == pid
    )
    scores = [a["smoothed_score"] for a in rec["aspects"]]
    assert rec["score"] == pytest.approx(sum(scores) / 2)


@pytest.mark.parametrize("params", [{}, {"aspects": "NOPE"}])
async def test_tc15_aspects_required_and_valid(api, shop, params):
    r = await api.get("/recommendations", params=params)
    assert r.status_code == 422 and "aspects" in r.json()["error"]["fields"]


async def test_tc16_empty_price_range(api, shop):
    r = await api.get("/recommendations", params={"aspects": "BATTERY", "price_max": 1000})
    assert r.status_code == 200 and r.json() == []


def test_exploration_slots():
    ready, exploring = list("ABCDEFGH"), ["x", "y"]
    assert interleave(ready, exploring, 5) == list("ABCDxEFGHy")
    assert interleave(["A"], ["x", "y"], 5) == ["A", "x", "y"]


async def test_aspect_list(api, db):
    await seed_catalog(db, n_products=0)
    body = (await api.get("/aspects")).json()
    assert len(body) == 10 and body[0] == {
        "code": "PERFORMANCE",
        "name_vi": "Hiệu năng",
        "sort_order": 1,
    }
