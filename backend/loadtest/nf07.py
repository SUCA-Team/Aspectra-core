"""NF-07 at scale (report 7.2; Viec_Backend_09-12.md section 4.2), through real HTTP against the
running backend (load-test database, see README.md):

1. One product with 10 units; 50 buyers with it in their cart send POST /orders at once.
   Expect 10 x 201, 40 x 409 OUT_OF_STOCK, stock 0, exactly 10 "order" stock movements.
2. One buyer resends POST /orders with the same Idempotency-Key from 5 tasks at once.
   Expect one order, stock down by 1.
3. 5 simultaneous POST /mock-pay/{id} with success = true. Expect one 200, the others 409,
   payment succeeded.
Each test runs --repeat times (default 5). Results: printed table + JSON (--out).

    backend/.venv/bin/python backend/loadtest/nf07.py --host http://127.0.0.1:8000
"""

import argparse
import asyncio
import json
import uuid
from collections import Counter

import httpx

API = "/api/v1"
DOMAIN = "loadtest.aspectra.vn"
PASSWORD = "LoadTest#2026"
ADDRESS = {
    "recipient_name": "Khách thử tải",
    "phone": "0901234567",
    "address": "268 Lý Thường Kiệt, Quận 10, TP.HCM",
}


async def login(client: httpx.AsyncClient, email: str) -> dict[str, str]:
    r = await client.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def set_stock(client, manager, product_id: int, units: int) -> None:
    r = await client.post(
        f"{API}/admin/products/{product_id}/stock-movements",
        json={"reason": "stocktake", "quantity": units, "note": "NF-07"},
        headers=manager,
    )
    if r.status_code == 422:  # already at that level: nothing to record
        return
    r.raise_for_status()


async def stock_of(client, manager, product_id: int) -> int:
    r = await client.get(f"{API}/admin/products/{product_id}", headers=manager)
    r.raise_for_status()
    return r.json()["stock"]


async def only_in_cart(client, buyer, product_id: int) -> None:
    for line in (await client.get(f"{API}/cart", headers=buyer)).json()["lines"]:
        await client.delete(f"{API}/cart/items/{line['product_id']}", headers=buyer)
    r = await client.post(
        f"{API}/cart/items", json={"product_id": product_id, "quantity": 1}, headers=buyer
    )
    r.raise_for_status()


def checkout(client, buyer, key: str | None = None, **extra):
    headers = {**buyer, "Idempotency-Key": key or str(uuid.uuid4())}
    return client.post(
        f"{API}/orders", json={**ADDRESS, "payment_method": "cod", **extra}, headers=headers
    )


async def last_units(client, manager, buyers, product_id: int, units: int) -> dict:
    await set_stock(client, manager, product_id, units)
    for b in buyers:
        await only_in_cart(client, b, product_id)
    responses = await asyncio.gather(*(checkout(client, b) for b in buyers))
    codes = Counter(
        r.status_code if r.status_code < 400 else f"{r.status_code} {r.json()['error']['code']}"
        for r in responses
    )
    created = {r.json()["code"] for r in responses if r.status_code == 201}
    moves = (
        await client.get(f"{API}/admin/products/{product_id}/stock-movements", headers=manager)
    ).json()
    order_moves = [m for m in moves if m["reason"] == "order" and m["order_code"] in created]
    stock = await stock_of(client, manager, product_id)
    ok = (
        codes.get(201, 0) == units
        and codes.get("409 OUT_OF_STOCK", 0) == len(buyers) - units
        and stock == 0
        and len(order_moves) == units
        and sum(m["quantity"] for m in order_moves) == -units
    )
    return {"ok": ok, "responses": dict(codes), "stock_after": stock, "movements": len(order_moves)}


async def same_key(client, manager, buyer, product_id: int, tasks: int) -> dict:
    await set_stock(client, manager, product_id, 100)
    await only_in_cart(client, buyer, product_id)
    before = await stock_of(client, manager, product_id)
    key = str(uuid.uuid4())
    responses = await asyncio.gather(*(checkout(client, buyer, key) for _ in range(tasks)))
    ids = {r.json()["id"] for r in responses if r.status_code == 201}
    after = await stock_of(client, manager, product_id)
    statuses = Counter(r.status_code for r in responses)
    ok = len(ids) == 1 and before - after == 1 and statuses.get(201, 0) == tasks
    return {"ok": ok, "responses": dict(statuses), "orders": len(ids), "stock_drop": before - after}


async def mock_pay(client, manager, buyer, product_id: int, tasks: int) -> dict:
    await set_stock(client, manager, product_id, 100)
    r = await client.post(
        f"{API}/orders",
        json={
            **ADDRESS,
            "payment_method": "mock_online",
            "items": [{"product_id": product_id, "quantity": 1}],
        },
        headers={**buyer, "Idempotency-Key": str(uuid.uuid4())},
    )
    r.raise_for_status()
    order = r.json()
    responses = await asyncio.gather(
        *(
            client.post(
                f"{API}/mock-pay/{order['payment_id']}", json={"success": True}, headers=buyer
            )
            for _ in range(tasks)
        )
    )
    codes = Counter(
        r.status_code if r.status_code < 400 else f"{r.status_code} {r.json()['error']['code']}"
        for r in responses
    )
    detail = (await client.get(f"{API}/me/orders/{order['id']}", headers=buyer)).json()
    ok = (
        codes.get(200, 0) == 1
        and codes.get("409 PAYMENT_ALREADY_PROCESSED", 0) == tasks - 1
        and detail["payment_status"] == "succeeded"
        and detail["status"] == "pending_confirmation"
    )
    return {"ok": ok, "responses": dict(codes), "payment_status": detail["payment_status"]}


async def main(host: str, repeat: int) -> dict:
    limits = httpx.Limits(max_connections=200, max_keepalive_connections=200)
    async with httpx.AsyncClient(base_url=host, timeout=60, limits=limits) as client:
        manager = await login(client, f"loadmgr@{DOMAIN}")
        # Buyers 151..200: apart from the accounts the Locust run uses first.
        buyers = [await login(client, f"load{i:03d}@{DOMAIN}") for i in range(151, 201)]
        product_id = (await client.get(f"{API}/products", params={"size": 1})).json()["items"][0][
            "id"
        ]
        results: dict[str, list] = {"last_units": [], "same_key": [], "mock_pay": []}
        for _ in range(repeat):
            results["last_units"].append(
                await last_units(client, manager, buyers, product_id, units=10)
            )
            results["same_key"].append(await same_key(client, manager, buyers[0], product_id, 5))
            results["mock_pay"].append(await mock_pay(client, manager, buyers[1], product_id, 5))
    for name, runs in results.items():
        passed = sum(r["ok"] for r in runs)
        print(f"{name:12s} {passed}/{len(runs)} đạt")
        for r in runs:
            print("   ", r)
    return {"product_id": product_id, **results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="http://127.0.0.1:8000")
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--out")
    args = parser.parse_args()
    report = asyncio.run(main(args.host, args.repeat))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
