"""UC24-UC27: cart, checkout, payment, my orders. Acceptance: TC-29 .. TC-40 (NF-07)."""

import asyncio
import uuid

import anyio
import httpx
import pytest
from alembic import command
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.db import get_db
from app.core.security import hash_password
from app.main import create_app
from app.models import (
    Brand,
    CartItem,
    InventoryMovement,
    Order,
    OrderItem,
    OrderStatusHistory,
    Payment,
    Product,
    User,
)
from app.models.enums import OrderStatus, PaymentStatus, ProductStatus, StockReason, UserRole
from tests.conftest import alembic_config, bearer, login, temp_database

pytestmark = pytest.mark.anyio

ADDRESS = {
    "recipient_name": "Nguyễn Văn A",
    "phone": "0901 234 567",
    "address": "268 Lý Thường Kiệt, Quận 10, TP.HCM",
}


async def add_product(db, name="Galaxy A51", price=7_990_000, stock=5) -> Product:
    brand = await db.scalar(select(Brand).where(Brand.name == "Samsung"))
    if brand is None:
        brand = Brand(name="Samsung")
        db.add(brand)
        await db.flush()
    p = Product(
        brand_id=brand.id, sku=name[:40], name=name, price=price, data_group="A", stock=stock
    )
    db.add(p)
    await db.commit()
    return p


@pytest.fixture
async def buyer(api, make_user):
    await make_user(UserRole.BUYER, "mua@example.com")
    return bearer(await login(api, "mua@example.com"))


def key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


async def order_with(api, buyer, products, method="cod", **extra) -> dict:
    for p, qty in products:
        r = await api.post("/cart/items", json={"product_id": p.id, "quantity": qty}, headers=buyer)
        assert r.status_code == 200, r.text
    r = await api.post(
        "/orders", json={**ADDRESS, "payment_method": method}, headers={**buyer, **key(), **extra}
    )
    assert r.status_code == 201, r.text
    return r.json()


# ---- UC24 ------------------------------------------------------------------------------------


async def test_tc29_cart_cannot_exceed_stock(api, db, buyer):
    p = await add_product(db, stock=5)
    first = await api.post("/cart/items", json={"product_id": p.id, "quantity": 2}, headers=buyer)
    assert first.status_code == 200 and first.json()["item_count"] == 2
    second = await api.post("/cart/items", json={"product_id": p.id, "quantity": 4}, headers=buyer)
    assert second.status_code == 409 and second.json()["error"]["code"] == "OUT_OF_STOCK"
    assert "còn 5" in second.json()["error"]["message"]


async def test_tc30_cart_needs_login(api, db):
    p = await add_product(db)
    r = await api.post("/cart/items", json={"product_id": p.id, "quantity": 1})
    assert r.status_code == 401


async def test_staff_has_no_cart(api, make_user):
    await make_user(UserRole.SALES_STAFF, "nv@aspectra.vn")
    assert (
        await api.get("/cart", headers=bearer(await login(api, "nv@aspectra.vn")))
    ).status_code == 403


async def test_cart_lines_update_remove_and_unavailable(api, db, buyer):
    a = await add_product(db, "Galaxy A51", 7_990_000, stock=5)
    b = await add_product(db, "Galaxy A71", 10_490_000, stock=5)
    await api.post("/cart/items", json={"product_id": a.id, "quantity": 1}, headers=buyer)
    await api.post("/cart/items", json={"product_id": b.id, "quantity": 1}, headers=buyer)
    r = await api.patch(f"/cart/items/{a.id}", json={"quantity": 3}, headers=buyer)
    assert r.json()["subtotal"] == 3 * 7_990_000 + 10_490_000
    assert (
        await api.patch(f"/cart/items/{a.id}", json={"quantity": 6}, headers=buyer)
    ).status_code == 409

    b.status = ProductStatus.DISCONTINUED  # UC24 5a: flagged, not counted
    await db.commit()
    cart = (await api.get("/cart", headers=buyer)).json()
    lines = {line["product_id"]: line for line in cart["lines"]}
    assert lines[b.id]["available"] is False and cart["subtotal"] == 3 * 7_990_000

    assert (await api.delete(f"/cart/items/{b.id}", headers=buyer)).status_code == 204
    assert (await api.delete(f"/cart/items/{b.id}", headers=buyer)).status_code == 404
    unknown = await api.post(
        "/cart/items", json={"product_id": 999999, "quantity": 1}, headers=buyer
    )
    assert unknown.status_code == 404


# ---- UC25 ------------------------------------------------------------------------------------


async def test_tc31_cod_checkout(api, db, buyer):
    a = await add_product(db, "Galaxy A51", 7_990_000, stock=5)
    b = await add_product(db, "Galaxy A71", 10_490_000, stock=3)
    body = await order_with(api, buyer, [(a, 2), (b, 1)])
    assert body["status"] == "pending_confirmation" and body["redirect_url"] is None
    assert body["subtotal"] == 2 * 7_990_000 + 10_490_000
    assert body["total"] == body["subtotal"] + body["shipping_fee"]
    assert body["code"].startswith("DH") and len(body["code"]) <= 20

    await db.refresh(a)
    await db.refresh(b)
    assert (a.stock, b.stock) == (3, 2)
    assert (await api.get("/cart", headers=buyer)).json()["lines"] == []

    a.price = 1_000_000  # later price change must not touch the order (snapshot)
    await db.commit()
    items = (await db.scalars(select(OrderItem).where(OrderItem.order_id == body["id"]))).all()
    assert {(i.product_name, i.unit_price, i.quantity) for i in items} == {
        ("Galaxy A51", 7_990_000, 2),
        ("Galaxy A71", 10_490_000, 1),
    }
    moves = (
        await db.scalars(select(InventoryMovement).where(InventoryMovement.order_id == body["id"]))
    ).all()
    assert sorted((m.quantity, m.reason) for m in moves) == [
        (-2, StockReason.ORDER),
        (-1, StockReason.ORDER),
    ]
    payment = await db.scalar(select(Payment).where(Payment.order_id == body["id"]))
    assert payment.status is PaymentStatus.PENDING and payment.amount == body["total"]
    assert (
        await db.scalar(
            select(func.count())
            .select_from(OrderStatusHistory)
            .where(OrderStatusHistory.order_id == body["id"])
        )
        == 1
    )


async def test_tc32_empty_cart(api, buyer):
    r = await api.post(
        "/orders", json={**ADDRESS, "payment_method": "cod"}, headers={**buyer, **key()}
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "CART_EMPTY"


async def test_tc34_same_key_returns_same_order(api, db, buyer):
    p = await add_product(db, stock=5)
    await api.post("/cart/items", json={"product_id": p.id, "quantity": 2}, headers=buyer)
    headers = {**buyer, **key()}
    first = await api.post("/orders", json={**ADDRESS, "payment_method": "cod"}, headers=headers)
    second = await api.post("/orders", json={**ADDRESS, "payment_method": "cod"}, headers=headers)
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    await db.refresh(p)
    assert p.stock == 3  # subtracted once
    assert await db.scalar(select(func.count()).select_from(Order)) == 1


async def test_checkout_validation(api, db, buyer):
    p = await add_product(db)
    await api.post("/cart/items", json={"product_id": p.id, "quantity": 1}, headers=buyer)
    no_key = await api.post("/orders", json={**ADDRESS, "payment_method": "cod"}, headers=buyer)
    assert no_key.status_code == 422 and "Idempotency-Key" in no_key.json()["error"]["fields"]
    bad_phone = await api.post(
        "/orders",
        json={**ADDRESS, "phone": "12ab", "payment_method": "cod"},
        headers={**buyer, **key()},
    )
    assert bad_phone.status_code == 422 and "phone" in bad_phone.json()["error"]["fields"]


async def test_checkout_out_of_stock_creates_nothing(api, db, buyer):
    p = await add_product(db, stock=2)
    await api.post("/cart/items", json={"product_id": p.id, "quantity": 2}, headers=buyer)
    p.stock = 1  # someone else bought one in the meantime
    await db.commit()
    r = await api.post(
        "/orders", json={**ADDRESS, "payment_method": "cod"}, headers={**buyer, **key()}
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "OUT_OF_STOCK"
    assert str(p.id) in r.json()["error"]["fields"]
    assert await db.scalar(select(func.count()).select_from(Order)) == 0
    await db.refresh(p)
    assert p.stock == 1
    assert await db.scalar(select(func.count()).select_from(CartItem)) == 1  # cart kept (3b)


# ---- UC26 ------------------------------------------------------------------------------------


async def test_tc35_tc37_online_payment_succeeds_once(api, db, buyer):
    p = await add_product(db, stock=5)
    order = await order_with(api, buyer, [(p, 1)], method="mock_online")
    assert order["status"] == "pending_payment"
    assert order["redirect_url"] == f"/thanh-toan/{order['payment_id']}"

    page = (await api.get(f"/mock-pay/{order['payment_id']}", headers=buyer)).json()
    assert page["amount"] == order["total"] and page["order_code"] == order["code"]
    assert page["qr_content"].startswith("ASPECTRA|MP")

    r = await api.post(f"/mock-pay/{order['payment_id']}", json={"success": True}, headers=buyer)
    assert r.json() == {
        "order_id": order["id"],
        "order_code": order["code"],
        "order_status": "pending_confirmation",
        "payment_status": "succeeded",
    }
    again = await api.post(
        f"/mock-pay/{order['payment_id']}", json={"success": True}, headers=buyer
    )
    assert again.status_code == 409 and again.json()["error"]["code"] == "PAYMENT_ALREADY_PROCESSED"
    assert (
        await db.scalar(
            select(func.count())
            .select_from(Payment)
            .where(Payment.order_id == order["id"], Payment.status == PaymentStatus.SUCCEEDED)
        )
        == 1
    )


async def test_tc36_online_payment_cancelled_restores_stock(api, db, buyer):
    p = await add_product(db, stock=5)
    order = await order_with(api, buyer, [(p, 2)], method="mock_online")
    r = await api.post(f"/mock-pay/{order['payment_id']}", json={"success": False}, headers=buyer)
    assert r.json()["order_status"] == "cancelled" and r.json()["payment_status"] == "failed"
    await db.refresh(p)
    assert p.stock == 5
    detail = (await api.get(f"/me/orders/{order['id']}", headers=buyer)).json()
    assert detail["cancel_reason"] and detail["history"][-1]["to_status"] == "cancelled"


async def test_payment_of_other_buyer_or_cod_is_404(api, db, buyer, make_user):
    p = await add_product(db, stock=5)
    online = await order_with(api, buyer, [(p, 1)], method="mock_online")
    cod = await order_with(api, buyer, [(p, 1)], method="cod")
    assert (await api.get(f"/mock-pay/{cod['payment_id']}", headers=buyer)).status_code == 404
    await make_user(UserRole.BUYER, "khac@example.com")
    other = bearer(await login(api, "khac@example.com"))
    assert (await api.get(f"/mock-pay/{online['payment_id']}", headers=other)).status_code == 404


# ---- UC27 ------------------------------------------------------------------------------------


async def test_tc38_cancel_pending_confirmation(api, db, buyer):
    p = await add_product(db, stock=5)
    order = await order_with(api, buyer, [(p, 2)])
    r = await api.post(
        f"/me/orders/{order['id']}/cancel", json={"reason": "Đặt nhầm"}, headers=buyer
    )
    body = r.json()
    assert (
        r.status_code == 200
        and body["status"] == "cancelled"
        and body["cancel_reason"] == "Đặt nhầm"
    )
    assert [h["to_status"] for h in body["history"]] == ["pending_confirmation", "cancelled"]
    assert body["payment_status"] == "failed"
    await db.refresh(p)
    assert p.stock == 5
    restock = await db.scalar(
        select(InventoryMovement).where(
            InventoryMovement.order_id == order["id"],
            InventoryMovement.reason == StockReason.ORDER_CANCEL,
        )
    )
    assert restock.quantity == 2


async def test_cancel_after_online_payment_needs_refund(api, db, buyer):
    p = await add_product(db, stock=5)
    order = await order_with(api, buyer, [(p, 1)], method="mock_online")
    await api.post(f"/mock-pay/{order['payment_id']}", json={"success": True}, headers=buyer)
    body = (
        await api.post(f"/me/orders/{order['id']}/cancel", json={"reason": "Đổi ý"}, headers=buyer)
    ).json()
    assert body["status"] == "cancelled" and body["payment_status"] == "refund_pending"


async def test_tc39_confirmed_order_cannot_be_cancelled(api, db, buyer):
    p = await add_product(db, stock=5)
    order = await order_with(api, buyer, [(p, 1)])
    await db.execute(
        update(Order).where(Order.id == order["id"]).values(status=OrderStatus.CONFIRMED)
    )
    await db.commit()
    r = await api.post(f"/me/orders/{order['id']}/cancel", json={"reason": "x"}, headers=buyer)
    assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_TRANSITION"
    assert (
        await db.get(Order, order["id"], populate_existing=True)
    ).status is OrderStatus.CONFIRMED


async def test_tc40_other_buyers_order_is_404(api, db, buyer, make_user):
    p = await add_product(db, stock=5)
    order = await order_with(api, buyer, [(p, 1)])
    await make_user(UserRole.BUYER, "khac@example.com")
    other = bearer(await login(api, "khac@example.com"))
    assert (await api.get(f"/me/orders/{order['id']}", headers=other)).status_code == 404
    cancel = await api.post(f"/me/orders/{order['id']}/cancel", json={"reason": "x"}, headers=other)
    assert cancel.status_code == 404


async def test_my_orders_list_and_review_flags(api, db, buyer):
    p = await add_product(db, stock=9)
    first = await order_with(api, buyer, [(p, 1)])
    second = await order_with(api, buyer, [(p, 2)], method="mock_online")
    listing = (await api.get("/me/orders", headers=buyer)).json()
    assert [o["id"] for o in listing["items"]] == [second["id"], first["id"]]
    assert (
        listing["items"][0]["payment_status"] == "pending"
        and listing["items"][0]["item_count"] == 2
    )
    only_paying = (
        await api.get("/me/orders", params={"status": "pending_payment"}, headers=buyer)
    ).json()
    assert [o["id"] for o in only_paying["items"]] == [second["id"]]

    await db.execute(
        update(Order).where(Order.id == first["id"]).values(status=OrderStatus.DELIVERED)
    )
    await db.commit()
    detail = (await api.get(f"/me/orders/{first['id']}", headers=buyer)).json()
    assert detail["items"][0]["can_review"] is True and detail["items"][0]["reviewed"] is False


async def test_tc64_buy_now_leaves_cart(api, db, buyer):
    a, b = await add_product(db, "A", stock=5), await add_product(db, "B", stock=5)
    await api.post("/cart/items", json={"product_id": a.id, "quantity": 2}, headers=buyer)
    body = {**ADDRESS, "payment_method": "cod", "items": [{"product_id": b.id, "quantity": 1}]}
    r = await api.post("/orders", json=body, headers={**buyer, **key()})
    assert r.status_code == 201, r.text
    detail = (await api.get(f"/me/orders/{r.json()['id']}", headers=buyer)).json()
    assert [(i["product_name"], i["quantity"]) for i in detail["items"]] == [("B", 1)]
    stocks = dict((await db.execute(select(Product.name, Product.stock))).all())
    assert stocks == {"A": 5, "B": 4}
    cart = (await api.get("/cart", headers=buyer)).json()
    assert [(i["product_id"], i["quantity"], i["brand"]) for i in cart["lines"]] == [
        (a.id, 2, "Samsung")
    ]


async def test_buy_now_invalid_items(api, db, buyer):
    p = await add_product(db, stock=1)
    base = {**ADDRESS, "payment_method": "cod"}
    line = {"product_id": p.id, "quantity": 1}
    for items in ([], [line, line], [{"product_id": 999999, "quantity": 1}]):
        r = await api.post("/orders", json={**base, "items": items}, headers={**buyer, **key()})
        assert r.status_code == 422 and "items" in r.json()["error"]["fields"], items
    r = await api.post("/orders", json={**base, "item": [line]}, headers={**buyer, **key()})
    assert r.status_code == 422 and "item" in r.json()["error"]["fields"]  # unknown field
    r = await api.post(
        "/orders",
        json={**base, "items": [{**line, "quantity": 2}]},
        headers={**buyer, **key()},
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "OUT_OF_STOCK"
    assert list(r.json()["error"]["fields"].values()) == ["Chỉ còn 1 chiếc."]
    assert await db.scalar(select(func.count()).select_from(Order)) == 0


async def test_order_summary_and_detail_fields(api, db, buyer, make_user):
    a, b = await add_product(db, "Vexo V20"), await add_product(db, "Tano Pro 8")
    order = await order_with(api, buyer, [(a, 2), (b, 1)], method="mock_online")
    [summary] = (await api.get("/me/orders", headers=buyer)).json()["items"]
    assert (summary["item_count"], summary["line_count"]) == (3, 2)
    assert summary["first_item_name"] in {"Vexo V20", "Tano Pro 8"}

    await api.post(f"/mock-pay/{order['payment_id']}", json={"success": True}, headers=buyer)
    await api.post(f"/me/orders/{order['id']}/cancel", json={"reason": "Đổi ý"}, headers=buyer)
    staff = await make_user(UserRole.SALES_STAFF, "nv@example.com")
    db.add(
        OrderStatusHistory(
            order_id=order["id"],
            from_status=OrderStatus.CANCELLED,
            to_status=OrderStatus.CONFIRMED,
            actor_id=staff.id,
        )
    )
    await db.execute(
        update(Payment)
        .where(Payment.id == order["payment_id"])
        .values(
            status=PaymentStatus.REFUNDED,
            refunded_at=func.now(),
            refunded_by=staff.id,
            refund_note="CK 02/12",
        )
    )
    await db.commit()
    detail = (await api.get(f"/me/orders/{order['id']}", headers=buyer)).json()
    by_status = {h["to_status"]: h["actor_name"] for h in detail["history"]}
    assert by_status["cancelled"] == "Bạn"
    assert by_status["confirmed"] == "Cửa hàng"  # buyers never see staff names
    assert detail["refund"]["actor_name"] == "Cửa hàng"
    assert detail["refund"]["note"] == "CK 02/12"
    assert detail["items"][0]["review_id"] is None and "image_url" in detail["items"][0]


# ---- NF-07 under real concurrency (separate database, real connections) ----------------------


@pytest.fixture
async def concurrent_api():
    with temp_database() as url:
        # Alembic's env.py calls asyncio.run(): run it outside this event loop.
        await anyio.to_thread.run_sync(command.upgrade, alembic_config(url), "head")
        engine = create_async_engine(url, poolclass=NullPool)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        app = create_app()

        async def real_db():
            async with sessions() as s:
                yield s

        app.dependency_overrides[get_db] = real_db
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test/api/v1") as client:
            yield client, sessions
        await engine.dispose()


async def _buyers_with_last_unit(sessions, emails: list[str]) -> int:
    async with sessions() as db:
        brand = Brand(name="Samsung")
        db.add(brand)
        await db.flush()
        product = Product(
            sku="LAST-1",
            brand_id=brand.id,
            name="Máy cuối",
            price=5_000_000,
            data_group="A",
            stock=1,
        )
        db.add(product)
        await db.flush()
        for email in emails:
            user = User(
                email=email,
                password_hash=hash_password("matkhau123"),
                full_name="M",
                role=UserRole.BUYER,
            )
            db.add(user)
            await db.flush()
            db.add(CartItem(user_id=user.id, product_id=product.id, quantity=1))
        await db.commit()
        return product.id


async def test_tc33_two_buyers_one_last_unit(concurrent_api):
    api, sessions = concurrent_api
    pid = await _buyers_with_last_unit(sessions, ["a@example.com", "b@example.com"])
    tokens = [bearer(await login(api, e)) for e in ("a@example.com", "b@example.com")]
    results = await asyncio.gather(
        *(
            api.post("/orders", json={**ADDRESS, "payment_method": "cod"}, headers={**t, **key()})
            for t in tokens
        )
    )
    assert sorted(r.status_code for r in results) == [201, 409]
    assert (
        next(r for r in results if r.status_code == 409).json()["error"]["code"] == "OUT_OF_STOCK"
    )
    async with sessions() as db:
        assert (await db.get(Product, pid)).stock == 0
        assert await db.scalar(select(func.count()).select_from(Order)) == 1


async def test_tc34_concurrent_resend_same_key(concurrent_api):
    api, sessions = concurrent_api
    await _buyers_with_last_unit(sessions, ["a@example.com"])
    headers = {**bearer(await login(api, "a@example.com")), **key()}
    results = await asyncio.gather(
        *(
            api.post("/orders", json={**ADDRESS, "payment_method": "cod"}, headers=headers)
            for _ in range(2)
        )
    )
    assert [r.status_code for r in results] == [201, 201]
    assert results[0].json()["id"] == results[1].json()["id"]
    async with sessions() as db:
        assert await db.scalar(select(func.count()).select_from(Order)) == 1
