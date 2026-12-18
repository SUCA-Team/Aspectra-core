"""UC28: staff process orders and record refunds. Acceptance: TC-41, TC-42, TC-43, TC-65."""

import asyncio

import pytest
from sqlalchemy import func, select, update

from app.core.security import hash_password
from app.models import InventoryMovement, Order, OrderStatusHistory, Payment, Product, User
from app.models.enums import OrderStatus, PaymentStatus, StockReason, UserRole
from tests.conftest import bearer, login
from tests.test_shopping import (  # noqa: F401 (fixtures)
    ADDRESS,
    _buyers_with_last_unit,
    add_product,
    buyer,
    concurrent_api,
    key,
    order_with,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
async def staff(api, make_user):
    await make_user(UserRole.SALES_STAFF, "banhang@example.com", name="Nhân viên A")
    return bearer(await login(api, "banhang@example.com"))


async def move(api, staff, order_id: int, to: str, note: str | None = None):
    return await api.patch(
        f"/admin/orders/{order_id}/status", json={"to_status": to, "note": note}, headers=staff
    )


async def paid_then_cancelled(api, buyer, staff, product) -> dict:  # noqa: F811
    order = await order_with(api, buyer, [(product, 1)], method="mock_online")
    await api.post(f"/mock-pay/{order['payment_id']}", json={"success": True}, headers=buyer)
    r = await move(api, staff, order["id"], "cancelled", "Sai địa chỉ")
    assert r.status_code == 200, r.text
    return r.json()


async def test_tc41_cannot_skip_steps(api, db, buyer, staff):  # noqa: F811
    order = await order_with(api, buyer, [(await add_product(db), 1)])
    for to in ("delivered", "shipping", "pending_payment", "pending_confirmation"):
        r = await move(api, staff, order["id"], to)
        assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_TRANSITION", to
    detail = (await api.get(f"/admin/orders/{order['id']}", headers=staff)).json()
    assert detail["status"] == "pending_confirmation" and len(detail["history"]) == 1


async def test_tc42_cod_delivered_collects_cash_and_opens_reviews(api, db, buyer, staff):  # noqa: F811
    order = await order_with(api, buyer, [(await add_product(db), 2)])
    for to in ("confirmed", "shipping"):
        r = await move(api, staff, order["id"], to)
        assert r.status_code == 200 and r.json()["payment_status"] == "pending"
        assert r.json()["items"][0]["can_review"] is False
    body = (await move(api, staff, order["id"], "delivered", "Giao tận tay")).json()
    assert body["status"] == "delivered" and body["payment_status"] == "succeeded"
    assert body["items"][0]["can_review"] is True
    assert body["history"][-1]["note"] == "Giao tận tay"
    payment = await db.get(Payment, order["payment_id"], populate_existing=True)
    assert payment.completed_at is not None
    for to in ("cancelled", "confirmed"):  # delivered is final
        assert (await move(api, staff, order["id"], to, "x")).status_code == 409
    mine = (await api.get(f"/me/orders/{order['id']}", headers=buyer)).json()
    assert mine["history"][-1]["actor_name"] == "Cửa hàng"


async def test_tc43_only_sales_staff(api, db, buyer, make_user):  # noqa: F811
    order = await order_with(api, buyer, [(await add_product(db), 1)])
    tokens = [buyer]
    for role in (UserRole.ADMIN, UserRole.CATEGORY_MANAGER, UserRole.CS_AGENT):
        await make_user(role, f"{role.value}@example.com")
        tokens.append(bearer(await login(api, f"{role.value}@example.com")))
    url = f"/admin/orders/{order['id']}"
    for headers in tokens:
        assert (await move(api, headers, order["id"], "confirmed")).status_code == 403
        r = await api.patch(f"{url}/payment", json={"status": "refunded"}, headers=headers)
        assert r.status_code == 403
        assert (await api.get(url, headers=headers)).status_code == 403
        assert (await api.get("/admin/orders", headers=headers)).status_code == 403
    assert (await api.get("/admin/orders")).status_code == 401


@pytest.mark.parametrize("steps", [(), ("confirmed",), ("confirmed", "shipping")])
async def test_staff_cancel_needs_reason_and_restores_stock(api, db, buyer, staff, steps):  # noqa: F811
    p = await add_product(db, stock=5)
    order = await order_with(api, buyer, [(p, 2)])
    for to in steps:
        assert (await move(api, staff, order["id"], to)).status_code == 200
    for empty in (None, "   "):
        r = await move(api, staff, order["id"], "cancelled", empty)
        assert r.status_code == 422 and "note" in r.json()["error"]["fields"]
    body = (await move(api, staff, order["id"], "cancelled", "Không liên lạc được")).json()
    assert body["status"] == "cancelled" and body["cancel_reason"] == "Không liên lạc được"
    assert body["payment_status"] == "failed" and body["refund"] is None
    assert body["history"][-1]["actor_name"] == "Nhân viên A"
    await db.refresh(p)
    assert p.stock == 5
    restored = await db.scalar(
        select(InventoryMovement.quantity).where(
            InventoryMovement.reason == StockReason.ORDER_CANCEL
        )
    )
    assert restored == 2


async def test_tc65_mark_refunded_once(api, db, buyer, staff):  # noqa: F811
    cancelled = await paid_then_cancelled(api, buyer, staff, await add_product(db))
    assert cancelled["payment_status"] == "refund_pending"
    url, body = f"/admin/orders/{cancelled['id']}/payment", {"status": "refunded", "note": "CK 1"}
    r = await api.patch(url, json=body, headers=staff)
    assert r.status_code == 200 and r.json()["payment_status"] == "refunded"
    assert r.json()["refund"]["note"] == "CK 1"
    assert r.json()["refund"]["actor_name"] == "Nhân viên A"
    assert len(r.json()["history"]) == len(cancelled["history"])  # order status unchanged
    payment = await db.get(Payment, cancelled["payment_id"], populate_existing=True)
    assert payment.refunded_by is not None and payment.refunded_at is not None

    again = await api.patch(url, json={**body, "note": "CK 2"}, headers=staff)
    assert again.status_code == 409 and again.json()["error"]["code"] == "INVALID_TRANSITION"
    await db.refresh(payment)
    assert payment.refund_note == "CK 1"
    mine = (await api.get(f"/me/orders/{cancelled['id']}", headers=buyer)).json()
    assert mine["refund"]["actor_name"] == "Cửa hàng"


async def test_refund_rejected_when_nothing_to_refund(api, db, buyer, staff):  # noqa: F811
    order = await order_with(api, buyer, [(await add_product(db), 1)])
    url = f"/admin/orders/{order['id']}/payment"
    assert (await api.patch(url, json={"status": "refunded"}, headers=staff)).status_code == 409
    r = await api.patch(url, json={"status": "succeeded"}, headers=staff)
    assert r.status_code == 422 and "status" in r.json()["error"]["fields"]


async def test_list_filters_counts_and_sorting(api, db, buyer, staff):  # noqa: F811
    p = await add_product(db, stock=50)
    first = await order_with(api, buyer, [(p, 3)])
    second = await order_with(api, buyer, [(p, 1)])
    unpaid = await order_with(api, buyer, [(p, 1)], method="mock_online")
    refund = await paid_then_cancelled(api, buyer, staff, p)
    await move(api, staff, second["id"], "confirmed")
    await db.execute(update(Order).where(Order.id == second["id"]).values(recipient_name="An"))
    await db.commit()

    async def ids(**params) -> list[int]:
        r = await api.get("/admin/orders", params=params, headers=staff)
        assert r.status_code == 200, r.text
        return [o["id"] for o in r.json()["items"]]

    a, b, c = first["id"], second["id"], refund["id"]
    assert await ids() == [a, b, c]  # waiting longest first; unpaid order hidden
    assert await ids(sort="newest") == [c, b, a]
    assert await ids(status="confirmed") == [b]
    assert await ids(status="pending_payment") == []
    assert await ids(q=first["code"][-6:].lower()) == [a] and await ids(q="%") == []
    assert (await ids(sort_by="total", order="desc"))[0] == a
    assert (await ids(sort_by="customer_name"))[0] == b
    assert await ids(sort_by="status") == [a, b, c]
    assert (await ids(sort_by="payment", order="desc"))[0] == c
    assert await ids(sort_by="created_at", order="desc", size=1, page=2) == [b]

    body = (await api.get("/admin/orders", params={"status": "cancelled"}, headers=staff)).json()
    assert body["total"] == 1 and body["items"][0]["refund_pending"] is True
    assert body["items"][0]["customer_name"] == ADDRESS["recipient_name"]
    assert body["counts"] == {  # not affected by the filter
        "pending_confirmation": 1,
        "confirmed": 1,
        "shipping": 0,
        "delivered": 0,
        "cancelled": 1,
        "refund_pending": 1,
    }
    for bad in ({"sort_by": "phone"}, {"order": "up"}, {"sort": "x"}):
        r = await api.get("/admin/orders", params=bad, headers=staff)
        assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"
    assert (await move(api, staff, unpaid["id"], "confirmed")).status_code == 409


async def test_unknown_order_404(api, staff):
    assert (await api.get("/admin/orders/999999", headers=staff)).status_code == 404
    assert (await move(api, staff, 999999, "confirmed")).status_code == 404
    r = await api.patch("/admin/orders/999999/payment", json={"status": "refunded"}, headers=staff)
    assert r.status_code == 404


async def test_two_staff_update_same_order(concurrent_api):  # noqa: F811
    """UC28 4b with real connections: one succeeds, the other is checked on the new status."""
    client, sessions = concurrent_api
    product_id = await _buyers_with_last_unit(sessions, ["mua@example.com"])
    emails = ["nv1@example.com", "nv2@example.com"]
    async with sessions() as db:
        for email in emails:
            db.add(
                User(
                    email=email,
                    password_hash=hash_password("matkhau123"),
                    full_name=email,
                    role=UserRole.SALES_STAFF,
                )
            )
        await db.commit()
    buyer_h = bearer(await login(client, "mua@example.com"))
    staff = [bearer(await login(client, e)) for e in emails]
    order = (
        await client.post(
            "/orders", json={**ADDRESS, "payment_method": "cod"}, headers={**buyer_h, **key()}
        )
    ).json()

    confirms = await asyncio.gather(*(move(client, h, order["id"], "confirmed") for h in staff))
    assert sorted(r.status_code for r in confirms) == [200, 409]
    cancels = await asyncio.gather(*(move(client, h, order["id"], "cancelled", "x") for h in staff))
    assert sorted(r.status_code for r in cancels) == [200, 409]
    async with sessions() as db:
        assert (await db.get(Product, product_id)).stock == 1  # restored once
        assert (await db.get(Order, order["id"])).status is OrderStatus.CANCELLED
        assert (await db.get(Payment, order["payment_id"])).status is PaymentStatus.FAILED
        assert await db.scalar(select(func.count()).select_from(OrderStatusHistory)) == 3
