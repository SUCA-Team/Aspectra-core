"""UC10: write a review for a delivered order line, confirm aspects once. TC-44 .. TC-49."""

import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select, update

from app.core.config import get_settings
from app.models import AnalysisResult, AspectSentiment, Order, Review, ReviewAspectFeedback, User
from app.models.enums import OrderStatus, ReviewSource, UserRole
from app.routers import reviews as reviews_router
from app.services.runs import RunService
from tests.batch_data import seed_catalog
from tests.conftest import ScriptedPredictor, bearer, login
from tests.test_shopping import (  # noqa: F401 (fixtures)
    ADDRESS,
    add_product,
    buyer,
    concurrent_api,
    key,
    order_with,
)

pytestmark = pytest.mark.anyio

# The scripted model reads its labels from the text (tests/conftest.py).
TEXT = "Máy chạy hơi lag PERFORMANCE:negative:0.91"


@pytest.fixture(autouse=True)
def scripted_model(monkeypatch):
    model = ScriptedPredictor()
    monkeypatch.setattr(reviews_router, "get_predictor", lambda: model)
    return model


async def delivered_line(api, db, buyer, product=None) -> int:  # noqa: F811
    order = await order_with(api, buyer, [(product or await add_product(db), 1)])
    await set_status(db, order["id"], OrderStatus.DELIVERED)
    detail = (await api.get(f"/me/orders/{order['id']}", headers=buyer)).json()
    return detail["items"][0]["id"]


async def set_status(db, order_id: int, status: OrderStatus) -> None:
    await db.execute(update(Order).where(Order.id == order_id).values(status=status))
    await db.commit()


async def write(api, headers, line_id: int, content: str = TEXT, star: int = 4):
    return await api.post(
        f"/order-items/{line_id}/review", json={"star": star, "content": content}, headers=headers
    )


async def test_tc44_review_saved_with_analysis(api, db, buyer):  # noqa: F811
    line = await delivered_line(api, db, buyer)
    r = await write(api, buyer, line, content=f"  {TEXT}  ")
    assert r.status_code == 201, r.text
    body = r.json()
    today = datetime.now(ZoneInfo(get_settings().batch_timezone)).date().isoformat()
    assert body["review"] | {"id": 0} == {
        "id": 0,
        "content": TEXT,
        "star": 4,
        "posted_at": today,
        "source": "user",
        "labels": [],  # public labels only come from a published batch run
    }
    assert body["analysis"]["aspects"] == [
        {
            "aspect_code": "PERFORMANCE",
            "name_vi": "Hiệu năng",
            "polarity": "negative",
            "confidence": pytest.approx(0.91),
            "below_tau": False,
        }
    ]
    review = await db.get(Review, body["review"]["id"])
    assert review.source is ReviewSource.USER and review.order_item_id == line
    order = (await api.get("/me/orders", headers=buyer)).json()["items"][0]
    item = (await api.get(f"/me/orders/{order['id']}", headers=buyer)).json()["items"][0]
    assert item["review_id"] == review.id and item["can_review"] is False


@pytest.mark.parametrize("status", ["pending_confirmation", "confirmed", "shipping", "cancelled"])
async def test_tc45_not_delivered(api, db, buyer, status):  # noqa: F811
    line = await delivered_line(api, db, buyer)
    await db.execute(update(Order).values(status=status, cancel_reason="x"))
    await db.commit()
    r = await write(api, buyer, line)
    assert r.status_code == 409 and r.json()["error"]["code"] == "ORDER_NOT_DELIVERED"
    assert await db.scalar(select(func.count()).select_from(Review)) == 0


async def test_tc46_second_review_rejected(api, db, buyer):  # noqa: F811
    line = await delivered_line(api, db, buyer)
    assert (await write(api, buyer, line)).status_code == 201
    r = await write(api, buyer, line, content="Viết lại")
    assert r.status_code == 409 and r.json()["error"]["code"] == "ALREADY_REVIEWED"
    assert await db.scalar(select(func.count()).select_from(Review)) == 1


async def test_write_access_and_validation(api, db, buyer, make_user):  # noqa: F811
    line = await delivered_line(api, db, buyer)
    await make_user(UserRole.BUYER, "khac@example.com")
    other = bearer(await login(api, "khac@example.com"))
    r = await write(api, other, line)  # 3a: someone else's order line
    assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN"
    assert (await write(api, buyer, 999999)).status_code == 404
    assert (await api.post(f"/order-items/{line}/review", json={"star": 5})).status_code == 401
    for body, field in (
        ({"star": 0, "content": "ok"}, "star"),
        ({"star": 6, "content": "ok"}, "star"),
        ({"star": 5, "content": "   "}, "content"),  # 3c
        ({"star": 5, "content": "a" * 1001}, "content"),
    ):
        r = await api.post(f"/order-items/{line}/review", json=body, headers=buyer)
        assert r.status_code == 422 and field in r.json()["error"]["fields"], body
    assert await db.scalar(select(func.count()).select_from(Review)) == 0


async def test_failing_model_saves_nothing(api, db, buyer, scripted_model):  # noqa: F811
    line = await delivered_line(api, db, buyer)
    scripted_model.fail_on = "lag"
    with pytest.raises(RuntimeError):
        await write(api, buyer, line)
    scripted_model.fail_on = None
    assert (await write(api, buyer, line)).status_code == 201  # buyer can try again


async def test_no_aspect_found_still_saved(api, db, buyer):  # noqa: F811
    """5a: the review is kept; the author may still add the aspects they meant."""
    await seed_catalog(db, n_products=0)
    line = await delivered_line(api, db, buyer)
    body = (await write(api, buyer, line, content="Giao hàng nhanh")).json()
    assert body["analysis"]["aspects"] == [] and body["analysis"]["is_others"] is True
    r = await api.put(
        f"/reviews/{body['review']['id']}/aspect-feedback",
        json={"items": [{"aspect_code": "BATTERY", "polarity": "positive"}]},
        headers=buyer,
    )
    assert r.status_code == 200 and r.json()["items"][0]["model_polarity"] is None


async def test_tc47_new_review_in_next_batch(api, db, buyer, make_runner):  # noqa: F811
    await seed_catalog(db, n_products=0)
    product = await add_product(db)
    line = await delivered_line(api, db, buyer, product)
    review_id = (await write(api, buyer, line)).json()["review"]["id"]
    before = (await api.get(f"/products/{product.id}/aspects")).json()["aspects"]
    assert {a["code"]: a["n_total"] for a in before}["PERFORMANCE"] == 0

    run = await RunService(db, get_settings()).create_run("new", None)
    await make_runner().run(run.id)
    assert await db.scalar(
        select(func.count())
        .select_from(AnalysisResult)
        .where(AnalysisResult.run_id == run.id, AnalysisResult.review_id == review_id)
    )
    after = (await api.get(f"/products/{product.id}/aspects")).json()["aspects"]
    performance = {a["code"]: a for a in after}["PERFORMANCE"]
    assert (performance["n_total"], performance["n_neg"]) == (1, 1)
    listed = (await api.get(f"/products/{product.id}/reviews")).json()["items"]
    assert listed[0]["labels"] == [{"aspect_code": "PERFORMANCE", "polarity": "negative"}]


async def test_tc48_tc49_feedback_once_and_apart_from_model(api, db, buyer, make_runner):  # noqa: F811
    await seed_catalog(db, n_products=0)
    line = await delivered_line(api, db, buyer, await add_product(db))
    review_id = (await write(api, buyer, line)).json()["review"]["id"]
    run = await RunService(db, get_settings()).create_run("new", None)
    await make_runner().run(run.id)
    model_labels = (
        select(AspectSentiment.aspect_code, AspectSentiment.polarity)
        .join(AnalysisResult)
        .where(AnalysisResult.review_id == review_id)
    )
    before = (await db.execute(model_labels)).all()

    url = f"/reviews/{review_id}/aspect-feedback"
    body = {
        "items": [
            {"aspect_code": "PERFORMANCE", "polarity": "neutral"},
            {"aspect_code": "BATTERY", "polarity": "positive"},
        ]
    }
    r = await api.put(url, json=body, headers=buyer)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "review_id": review_id,
        "items": [
            {
                "aspect_code": "PERFORMANCE",
                "polarity": "neutral",
                "model_polarity": "negative",
                "model_confidence": pytest.approx(0.91),
                "differs_from_model": True,
            },
            {
                "aspect_code": "BATTERY",
                "polarity": "positive",
                "model_polarity": None,
                "model_confidence": None,
                "differs_from_model": True,
            },
        ],
    }
    rows = (await db.scalars(select(ReviewAspectFeedback))).all()
    assert len(rows) == 2  # TC-48
    assert (await db.execute(model_labels)).all() == before  # model labels untouched

    again = await api.put(url, json=body, headers=buyer)  # TC-49
    assert again.status_code == 409 and again.json()["error"]["code"] == "FEEDBACK_EXISTS"


async def test_feedback_access_and_validation(api, db, buyer, make_user):  # noqa: F811
    await seed_catalog(db, n_products=0)
    line = await delivered_line(api, db, buyer, await add_product(db))
    review_id = (await write(api, buyer, line)).json()["review"]["id"]
    url = f"/reviews/{review_id}/aspect-feedback"

    async def put(items, headers=buyer):  # noqa: F811
        return await api.put(url, json={"items": items}, headers=headers)

    for items in (
        [],
        [{"aspect_code": "NOPE", "polarity": "positive"}],
        [{"aspect_code": "BATTERY", "polarity": None}],  # model did not find it: nothing to drop
        [{"aspect_code": "BATTERY", "polarity": "positive"}] * 2,
        [{"aspect_code": "BATTERY", "polarity": "great"}],
    ):
        r = await put(items)
        assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR", items

    await make_user(UserRole.BUYER, "khac@example.com")
    other = bearer(await login(api, "khac@example.com"))
    ok = [{"aspect_code": "PERFORMANCE", "polarity": None}]
    assert (await put(ok, other)).status_code == 403
    visfd = Review(
        product_id=(await db.get(Review, review_id)).product_id,
        source=ReviewSource.VISFD,
        source_ref="t:1",
        content="x",
        star=3,
    )
    db.add(visfd)
    await db.commit()
    r = await api.put(f"/reviews/{visfd.id}/aspect-feedback", json={"items": ok}, headers=buyer)
    assert r.status_code == 403
    assert (
        await api.put("/reviews/999999/aspect-feedback", json={"items": ok}, headers=buyer)
    ).status_code == 404
    assert await db.scalar(select(func.count()).select_from(ReviewAspectFeedback)) == 0

    r = await put(ok)  # removing an aspect the model found is allowed
    assert r.status_code == 200 and r.json()["items"][0]["differs_from_model"] is True


async def test_concurrent_review_and_feedback(concurrent_api, monkeypatch):  # noqa: F811
    """Double-click on "Gửi đánh giá" / "Xác nhận": one wins, the other gets 409."""
    client, sessions = concurrent_api
    async with sessions() as db:
        await seed_catalog(db, n_products=1)
        db.add(
            User(
                email="mua@example.com",
                password_hash=(await _hash()),
                full_name="M",
                role=UserRole.BUYER,
            )
        )
        await db.commit()
    headers = bearer(await login(client, "mua@example.com"))
    product_id = (await client.get("/products")).json()["items"][0]["id"]
    await client.post(
        "/cart/items", json={"product_id": product_id, "quantity": 1}, headers=headers
    )
    order = (
        await client.post(
            "/orders", json={**ADDRESS, "payment_method": "cod"}, headers={**headers, **key()}
        )
    ).json()
    async with sessions() as db:
        await set_status(db, order["id"], OrderStatus.DELIVERED)
    line = (await client.get(f"/me/orders/{order['id']}", headers=headers)).json()["items"][0]["id"]

    results = await asyncio.gather(*(write(client, headers, line) for _ in range(2)))
    assert sorted(r.status_code for r in results) == [201, 409]
    review_id = next(r for r in results if r.status_code == 201).json()["review"]["id"]
    body = {"items": [{"aspect_code": "PERFORMANCE", "polarity": "positive"}]}
    url = f"/reviews/{review_id}/aspect-feedback"
    results = await asyncio.gather(*(client.put(url, json=body, headers=headers) for _ in range(2)))
    assert sorted(r.status_code for r in results) == [200, 409]


async def _hash() -> str:
    from app.core.security import hash_password

    return hash_password("matkhau123")
