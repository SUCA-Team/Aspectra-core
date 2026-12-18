"""UC15: products and stock (category manager). Acceptance: TC-51, TC-52, TC-53."""

import asyncio

import pytest
from sqlalchemy import func, select

from app.core.security import hash_password
from app.models import InventoryMovement, Order, OrderItem, Product, User
from app.models.enums import UserRole
from tests.batch_data import add_reviews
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
async def manager(api, make_user):
    await make_user(UserRole.CATEGORY_MANAGER, "nganhhang@example.com", name="Quản lý B")
    return bearer(await login(api, "nganhhang@example.com"))


def new_product(brand_id: int, **extra) -> dict:
    return {  # `extra` may replace any field, brand_id included
        "name": "Vexo V30",
        "brand_id": brand_id,
        "sku": " b23 ",
        "price": 6_490_000,
        "description": "Máy mới",
        "specs": {"chip": "Helio G99", "ram_gb": 8},
        "images": ["/products/vexo-v30-1.webp", "/products/vexo-v30-2.webp"],
        **extra,
    }


async def adjust(api, manager, product_id: int, reason: str, quantity: int, note=None):
    return await api.post(
        f"/admin/products/{product_id}/stock-movements",
        json={"reason": reason, "quantity": quantity, "note": note},
        headers=manager,
    )


async def test_create_edit_and_sku_unique(api, db, manager):
    brand_id = (await add_product(db, "A", stock=1)).brand_id
    r = await api.post("/admin/products", json=new_product(brand_id), headers=manager)
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["sku"], body["stock"], body["status"], body["is_new"]) == (
        "B23",
        0,
        "active",
        True,
    )
    assert body["image_url"] == "/products/vexo-v30-1.webp" and len(body["images"]) == 2
    assert body["specs"] == {"chip": "Helio G99", "ram_gb": 8} and body["brand_id"] == brand_id
    shop = (await api.get(f"/products/{body['id']}")).json()  # visible in the shop at once
    assert shop["name"] == "Vexo V30" and shop["stock"] == 0

    again = await api.post(
        "/admin/products", json=new_product(brand_id, sku="B23"), headers=manager
    )
    assert again.status_code == 409 and again.json()["error"]["code"] == "SKU_EXISTS"
    assert "sku" in again.json()["error"]["fields"]

    url = f"/admin/products/{body['id']}"
    edit = {"name": "Vexo V30 Pro", "brand_id": brand_id, "sku": "B23", "price": 6_990_000}
    r = await api.put(url, json=edit, headers=manager)  # gallery, specs, description kept
    assert r.status_code == 200 and r.json()["name"] == "Vexo V30 Pro"
    assert r.json()["images"] == body["images"] and r.json()["description"] == "Máy mới"
    r = await api.put(url, json={**edit, "images": [], "description": ""}, headers=manager)
    assert r.json()["images"] == [] and r.json()["image_url"] is None
    assert r.json()["description"] is None
    taken = await api.put(url, json={**edit, "sku": "a"}, headers=manager)  # sku of product "A"
    assert taken.status_code == 409 and taken.json()["error"]["code"] == "SKU_EXISTS"


async def test_product_validation(api, db, manager):
    brand_id = (await add_product(db)).brand_id
    for change, field in (
        ({"price": 0}, "price"),
        ({"price": -5}, "price"),
        ({"name": "  "}, "name"),
        ({"sku": ""}, "sku"),
        ({"brand_id": 999}, "brand_id"),
        ({"specs": {"chip": {"nested": 1}}}, "specs"),
        ({"images": "x.webp"}, "images"),
    ):
        r = await api.post(
            "/admin/products", json={**new_product(brand_id), **change}, headers=manager
        )
        assert r.status_code == 422 and any(
            k.startswith(field) for k in r.json()["error"]["fields"]
        ), change
    assert await db.scalar(select(func.count()).select_from(Product)) == 1
    r = await api.put("/admin/products/999999", json=new_product(brand_id), headers=manager)
    assert r.status_code == 404


async def test_only_category_manager(api, db, make_user):
    p = await add_product(db)
    for role in (UserRole.BUYER, UserRole.SALES_STAFF, UserRole.CS_AGENT, UserRole.ADMIN):
        await make_user(role, f"{role.value}@example.com")
        h = bearer(await login(api, f"{role.value}@example.com"))
        assert (await api.get("/admin/products", headers=h)).status_code == 403
        assert (await adjust(api, h, p.id, "restock", 1)).status_code == 403
        r = await api.patch(
            f"/admin/products/{p.id}/status", json={"status": "discontinued"}, headers=h
        )
        assert r.status_code == 403
    assert (await api.get("/admin/products")).status_code == 401


async def test_list_filters_and_sorting(api, db, manager):
    a = await add_product(db, "Alpha", price=3_000_000, stock=0)
    b = await add_product(db, "Beta", price=9_000_000, stock=4)
    c = await add_product(db, "Gamma", price=5_000_000, stock=40)
    await api.patch(
        f"/admin/products/{c.id}/status", json={"status": "discontinued"}, headers=manager
    )
    await add_reviews(db, b.id, ["x"])  # star 4

    async def ids(**params) -> list[int]:
        r = await api.get("/admin/products", params=params, headers=manager)
        assert r.status_code == 200, r.text
        return [p["id"] for p in r.json()["items"]]

    assert await ids() == [a.id, b.id, c.id]  # discontinued included
    assert await ids(stock_state="out") == [a.id]
    assert await ids(stock_state="low") == [b.id]
    assert await ids(status="discontinued") == [c.id]
    assert await ids(q="bet") == [b.id] and await ids(q="gamma") == [c.id]
    assert await ids(q="%") == []
    assert await ids(sort_by="price", order="desc") == [b.id, c.id, a.id]
    assert await ids(sort_by="stock") == [a.id, b.id, c.id]
    assert (await ids(sort_by="avg_star"))[0] == b.id  # no reviews: last
    assert await ids(sort_by="status") == [a.id, b.id, c.id]
    assert await ids(sort_by="name", order="desc", size=1, page=2) == [b.id]
    for bad in ({"sort_by": "sku"}, {"order": "up"}, {"stock_state": "few"}, {"status": "x"}):
        r = await api.get("/admin/products", params=bad, headers=manager)
        assert r.status_code == 422, bad
    one = (await api.get(f"/admin/products/{c.id}", headers=manager)).json()
    assert one["status"] == "discontinued" and one["sku"] == "Gamma"
    assert (await api.get("/admin/products/999999", headers=manager)).status_code == 404


async def test_tc51_discontinue(api, db, buyer, manager):  # noqa: F811
    p = await add_product(db, stock=5)
    old = await order_with(api, buyer, [(p, 1)])
    await api.post("/cart/items", json={"product_id": p.id, "quantity": 1}, headers=buyer)

    r = await api.patch(
        f"/admin/products/{p.id}/status", json={"status": "discontinued"}, headers=manager
    )
    assert r.status_code == 200 and r.json()["status"] == "discontinued"
    assert p.id not in [x["id"] for x in (await api.get("/products")).json()["items"]]
    [line] = (await api.get("/cart", headers=buyer)).json()["lines"]
    assert line["available"] is False
    added = await api.post("/cart/items", json={"product_id": p.id, "quantity": 1}, headers=buyer)
    assert added.status_code == 409 and added.json()["error"]["code"] == "PRODUCT_UNAVAILABLE"
    order = (await api.get(f"/me/orders/{old['id']}", headers=buyer)).json()
    assert order["status"] == "pending_confirmation" and order["items"][0]["product_id"] == p.id
    assert (await api.get(f"/products/{p.id}")).status_code == 200  # old orders still link here

    back = await api.patch(
        f"/admin/products/{p.id}/status", json={"status": "active"}, headers=manager
    )
    assert back.json()["status"] == "active"
    assert p.id in [x["id"] for x in (await api.get("/products")).json()["items"]]


async def test_tc52_damage_cannot_go_negative(api, db, manager):
    p = await add_product(db, stock=3)
    r = await adjust(api, manager, p.id, "damage", 5, "Rơi vỡ")
    assert r.status_code == 409 and r.json()["error"]["code"] == "NEGATIVE_STOCK"
    assert "3" in r.json()["error"]["message"]
    await db.refresh(p)
    assert p.stock == 3
    assert await db.scalar(select(func.count()).select_from(InventoryMovement)) == 0


async def test_tc53_restock_with_actor(api, db, manager):
    p = await add_product(db, stock=12)
    r = await adjust(api, manager, p.id, "restock", 10, "Lô 12/2026")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["stock"] == 22
    assert body["movement"] | {"id": 0, "created_at": ""} == {
        "id": 0,
        "reason": "restock",
        "quantity": 10,
        "note": "Lô 12/2026",
        "actor": "Quản lý B",
        "order_code": None,
        "created_at": "",
    }
    history = (await api.get(f"/admin/products/{p.id}/stock-movements", headers=manager)).json()
    assert [(m["reason"], m["quantity"], m["actor"]) for m in history] == [
        ("restock", 10, "Quản lý B")
    ]


async def test_stocktake_damage_and_order_history(api, db, buyer, manager):  # noqa: F811
    p = await add_product(db, stock=10)
    order = await order_with(api, buyer, [(p, 2)])  # 8 left
    r = await adjust(api, manager, p.id, "stocktake", 6, "Kiểm kê cuối tháng")
    assert r.json()["stock"] == 6 and r.json()["movement"]["quantity"] == -2
    same = await adjust(api, manager, p.id, "stocktake", 6)
    assert same.status_code == 422 and "quantity" in same.json()["error"]["fields"]
    assert (await adjust(api, manager, p.id, "restock", 0)).status_code == 422
    assert (await adjust(api, manager, p.id, "damage", -1)).status_code == 422
    assert (await adjust(api, manager, p.id, "order", 1)).status_code == 422  # system only
    assert (await adjust(api, manager, p.id, "damage", 1)).json()["stock"] == 5
    assert (await adjust(api, manager, p.id, "stocktake", 9)).json()["movement"]["quantity"] == 4

    history = (await api.get(f"/admin/products/{p.id}/stock-movements", headers=manager)).json()
    assert [(m["reason"], m["quantity"]) for m in history] == [
        ("stocktake", 4),
        ("damage", -1),
        ("stocktake", -2),
        ("order", -2),
    ]
    assert history[-1]["actor"] is None and history[-1]["order_code"] == order["code"]
    total = await db.scalar(
        select(func.sum(InventoryMovement.quantity)).where(InventoryMovement.product_id == p.id)
    )
    assert 10 + total == 9  # stock always matches its history
    assert (await adjust(api, manager, 999999, "restock", 1)).status_code == 404
    r = await api.get("/admin/products/999999/stock-movements", headers=manager)
    assert r.status_code == 404


async def test_damage_and_checkout_at_the_same_time(concurrent_api):  # noqa: F811
    """The adjustment locks the product row like a checkout: stock never goes below 0."""
    client, sessions = concurrent_api
    product_id = await _buyers_with_last_unit(sessions, ["mua@example.com"])
    async with sessions() as db:
        db.add(
            User(
                email="nh@example.com",
                password_hash=hash_password("matkhau123"),
                full_name="NH",
                role=UserRole.CATEGORY_MANAGER,
            )
        )
        await db.commit()
    buyer_h = bearer(await login(client, "mua@example.com"))
    manager_h = bearer(await login(client, "nh@example.com"))
    checkout, damage = await asyncio.gather(
        client.post(
            "/orders", json={**ADDRESS, "payment_method": "cod"}, headers={**buyer_h, **key()}
        ),
        adjust(client, manager_h, product_id, "damage", 1, "Vỡ màn hình"),
    )
    assert sorted([checkout.status_code, damage.status_code]) in ([201, 409], [409, 201])
    async with sessions() as db:
        product = await db.get(Product, product_id)
        assert product.stock == 0
        moved = await db.scalar(
            select(func.sum(InventoryMovement.quantity)).where(
                InventoryMovement.product_id == product_id
            )
        )
        assert moved == -1
        assert await db.scalar(select(func.count()).select_from(Order)) == (
            1 if checkout.status_code == 201 else 0
        )
        assert await db.scalar(select(func.count()).select_from(OrderItem)) in (0, 1)
