"""UC16: review search by aspect, polarity and confidence, and the read-only related order.
TC-54."""

import pytest

from app.core.config import get_settings
from app.models.enums import UserRole
from app.routers import reviews as reviews_router
from app.services.runs import RunService
from tests.batch_data import add_reviews, seed_catalog
from tests.conftest import ScriptedPredictor, bearer, login
from tests.test_admin_orders import move, staff  # noqa: F401 (fixtures)
from tests.test_shopping import ADDRESS, add_product, buyer, order_with  # noqa: F401

pytestmark = pytest.mark.anyio

WEAK_NEG = "Pin hơi yếu BATTERY:negative:0.60"  # the only TC-54 match
STRONG_NEG = "Pin tệ quá BATTERY:negative:0.95"
SAME_REVIEW_OTHER_LABEL = "Pin ổn 50% BATTERY:positive:0.85 CAMERA:negative:0.50"
SCREEN = "Màn hình đẹp SCREEN:positive:0.99"
NOTHING = "Giao hàng nhanh"


@pytest.fixture
async def desk(api, make_user):
    await make_user(UserRole.CS_AGENT, "cskh@example.com")
    return bearer(await login(api, "cskh@example.com"))


async def published(db, make_runner) -> dict:
    """Two products: three Pin reviews on the first, two others on the second; one published run."""
    data = await seed_catalog(db, n_products=2)
    p0, p1 = data["products"]
    ids = await add_reviews(db, p0, [WEAK_NEG, STRONG_NEG, SAME_REVIEW_OTHER_LABEL])
    ids += await add_reviews(db, p1, [SCREEN, NOTHING])
    run = await RunService(db, get_settings()).create_run("new", None)
    await make_runner().run(run.id)
    return {"products": (p0, p1), "ids": dict(zip("abcde", ids, strict=True))}


async def search(api, headers, **params):
    r = await api.get("/reviews/search", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def contents(body) -> list[str]:
    return [i["content"] for i in body["items"]]


async def test_tc54_same_label_below_tau(api, db, desk, make_runner):
    await published(db, make_runner)
    body = await search(api, desk, aspect="BATTERY", polarity="negative", below_tau="true")
    assert contents(body) == [WEAK_NEG]
    assert body["total"] == 1
    # The CAMERA negative label below tau is on a review whose BATTERY label is positive: no match.
    item = body["items"][0]
    assert item["labels"] == [
        {
            "aspect_code": "BATTERY",
            "polarity": "negative",
            "confidence": pytest.approx(0.60),
            "below_tau": True,
        }
    ]
    assert item["source"] == "visfd" and item["has_order"] is False
    assert item["product"] == {"id": item["product"]["id"], "name": "Novaa P0"}
    assert set(item) == {
        "id",
        "content",
        "star",
        "posted_at",
        "source",
        "product",
        "has_order",
        "labels",
    }  # no author identity (UC16 rule)


async def test_all_labels_returned_and_filters(api, db, desk, make_runner):
    data = await published(db, make_runner)
    p0, p1 = data["products"]
    body = await search(api, desk, product_id=p0)
    assert sorted(contents(body)) == sorted([WEAK_NEG, STRONG_NEG, SAME_REVIEW_OTHER_LABEL])
    mixed = next(i for i in body["items"] if i["content"] == SAME_REVIEW_OTHER_LABEL)
    assert [(lb["aspect_code"], lb["below_tau"]) for lb in mixed["labels"]] == [
        ("BATTERY", False),
        ("CAMERA", True),
    ]
    newest_first = [STRONG_NEG, WEAK_NEG]  # no posted_at in the test data: higher id first
    assert contents(await search(api, desk, aspect="BATTERY", polarity="negative")) == newest_first
    above = await search(api, desk, aspect="BATTERY", below_tau="false")
    assert sorted(contents(above)) == sorted([STRONG_NEG, SAME_REVIEW_OTHER_LABEL])
    assert sorted(contents(await search(api, desk, below_tau="true"))) == sorted(
        [WEAK_NEG, SAME_REVIEW_OTHER_LABEL]
    )
    assert contents(await search(api, desk, product_id=p1, polarity="positive")) == [SCREEN]
    # Keyword: case-insensitive, % is a literal character.
    assert contents(await search(api, desk, q="  pin TỆ ")) == [STRONG_NEG]
    assert contents(await search(api, desk, q="50%")) == [SAME_REVIEW_OTHER_LABEL]
    assert contents(await search(api, desk, q="%")) == [SAME_REVIEW_OTHER_LABEL]
    assert (await search(api, desk, source="user"))["total"] == 0
    assert (await search(api, desk, aspect="DESIGN"))["items"] == []  # 3a: nothing found
    no_labels = await search(api, desk, q="Giao hàng")
    assert no_labels["items"][0]["labels"] == []


async def test_sorting_and_paging(api, db, desk, make_runner):
    await published(db, make_runner)
    # Lowest confidence among the labels; reviews without labels last in both directions.
    asc = contents(await search(api, desk, sort_by="confidence"))
    assert asc == [SAME_REVIEW_OTHER_LABEL, WEAK_NEG, STRONG_NEG, SCREEN, NOTHING]
    desc = contents(await search(api, desk, sort_by="confidence", order="desc"))
    assert desc == [SCREEN, STRONG_NEG, WEAK_NEG, SAME_REVIEW_OTHER_LABEL, NOTHING]
    by_product = await search(api, desk, sort_by="product", order="desc")
    assert [i["product"]["name"] for i in by_product["items"]] == ["Novaa P1"] * 2 + [
        "Novaa P0"
    ] * 3
    page = await search(api, desk, sort_by="confidence", size=2, page=2)
    assert contents(page) == [STRONG_NEG, SCREEN] and page["total"] == 5
    assert (await search(api, desk))["size"] == 10  # review lists default to 10 rows
    r = await api.get("/reviews/search", params={"sort_by": "author"}, headers=desk)
    assert r.status_code == 422


async def test_before_any_published_run(api, db, desk):
    data = await seed_catalog(db, n_products=1)
    await add_reviews(db, data["products"][0], [WEAK_NEG])
    body = await search(api, desk)
    assert body["total"] == 1 and body["items"][0]["labels"] == []
    assert (await search(api, desk, aspect="BATTERY"))["total"] == 0
    assert contents(await search(api, desk, sort_by="confidence")) == [WEAK_NEG]


async def test_roles(api, db, make_user, buyer):  # noqa: F811
    assert (await api.get("/reviews/search")).status_code == 401
    assert (await api.get("/reviews/1/order")).status_code == 401
    assert (await api.get("/reviews/search", headers=buyer)).status_code == 403
    for role, email in [
        (UserRole.SALES_STAFF, "ban@example.com"),
        (UserRole.ADMIN, "qt@example.com"),
    ]:
        await make_user(role, email)
        headers = bearer(await login(api, email))
        assert (await api.get("/reviews/search", headers=headers)).status_code == 403
        assert (await api.get("/reviews/1/order", headers=headers)).status_code == 403
    await make_user(UserRole.CATEGORY_MANAGER, "nganh@example.com")
    manager = bearer(await login(api, "nganh@example.com"))
    assert (await api.get("/reviews/search", headers=manager)).status_code == 200


@pytest.fixture(autouse=True)
def scripted_model(monkeypatch):
    monkeypatch.setattr(reviews_router, "get_predictor", lambda: ScriptedPredictor())


async def test_related_order_without_recipient(api, db, desk, buyer, staff, make_runner):  # noqa: F811
    await seed_catalog(db, n_products=0)
    product = await add_product(db, price=5_000_000)
    order = await order_with(api, buyer, [(product, 2)])
    for to in ("confirmed", "shipping", "delivered"):
        assert (await move(api, staff, order["id"], to)).status_code == 200
    line = (await api.get(f"/me/orders/{order['id']}", headers=buyer)).json()["items"][0]["id"]
    written = await api.post(
        f"/order-items/{line}/review", json={"star": 2, "content": WEAK_NEG}, headers=buyer
    )
    review_id = written.json()["review"]["id"]

    listed = await search(api, desk, source="user")
    assert [i["has_order"] for i in listed["items"]] == [True]

    r = await api.get(f"/reviews/{review_id}/order", headers=desk)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["delivered_at"] is not None
    assert body | {"delivered_at": None} == {
        "order_code": order["code"],
        "order_status": "delivered",
        "delivered_at": None,
        "payment_method": "cod",
        "payment_status": body["payment_status"],
        "product": {"id": product.id, "name": "Galaxy A51", "unit_price": 5_000_000, "quantity": 2},
    }
    text = r.text
    for secret in (ADDRESS["recipient_name"], ADDRESS["phone"], ADDRESS["address"]):
        assert secret not in text


async def test_related_order_404(api, db, desk, make_runner):
    data = await published(db, make_runner)
    r = await api.get(f"/reviews/{data['ids']['a']}/order", headers=desk)  # UIT-ViSFD: no order
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"
    assert (await api.get("/reviews/999999/order", headers=desk)).status_code == 404
