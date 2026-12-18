"""NF-02 load scenario (report 7.2; Viec_Backend_09-12.md section 4.1): buyers browsing and
ordering. Weights: product list 35, product page + aspects 25, reviews 15, recommendations 15,
cart + COD order 10. POST /analyze is left out (rate limited; NF-03 measures it separately).

Each virtual user logs in with its own account load001.. created by scripts/loadtest_seed.py,
so ordering never collides on one cart. Think time: 1-3 s between tasks.

    locust -f backend/loadtest/locustfile.py --host http://127.0.0.1:8000 --headless \
        -u 100 -r 10 -t 3m --csv out/u100 --html out/u100.html
"""

import itertools
import random
import threading
import uuid

from locust import HttpUser, between, events, task

API = "/api/v1"
DOMAIN = "loadtest.aspectra.vn"
PASSWORD = "LoadTest#2026"
ADDRESS = {
    "recipient_name": "Khách thử tải",
    "phone": "0901234567",
    "address": "268 Lý Thường Kiệt, Quận 10, TP.HCM",
}
SORTS = ["price_asc", "price_desc", "rating", "newest"]

catalog: dict[str, list] = {"products": [], "brands": [], "aspects": []}
_accounts = itertools.count(1)
_lock = threading.Lock()


@events.test_start.add_listener
def load_catalog(environment, **_):
    """Read product ids, brands and aspects once, before the users start."""
    import requests

    host = environment.host
    page = 1
    while True:
        body = requests.get(f"{host}{API}/products", params={"size": 50, "page": page}).json()
        catalog["products"] += [p["id"] for p in body["items"]]
        if page * 50 >= body["total"]:
            break
        page += 1
    catalog["brands"] = [b["id"] for b in requests.get(f"{host}{API}/brands").json()]
    catalog["aspects"] = [a["code"] for a in requests.get(f"{host}{API}/aspects").json()]


class Buyer(HttpUser):
    wait_time = between(1, 3)

    def on_start(self) -> None:
        with _lock:
            n = next(_accounts)
        r = self.client.post(
            f"{API}/auth/login",
            json={"email": f"load{n:03d}@{DOMAIN}", "password": PASSWORD},
            name="/auth/login",
        )
        r.raise_for_status()
        self.headers = {"Authorization": f"Bearer {r.json()['access_token']}"}

    def _product(self) -> int:
        return random.choice(catalog["products"])

    @task(35)
    def list_products(self) -> None:
        params = {"sort": random.choice(SORTS), "page": random.randint(1, 2), "size": 20}
        if random.random() < 0.5:
            params["brand_id"] = random.choice(catalog["brands"])
        if random.random() < 0.3:
            params["price_max"] = random.choice([5_000_000, 10_000_000, 20_000_000])
        self.client.get(f"{API}/products", params=params, name="/products")

    @task(25)
    def product_page(self) -> None:
        pid = self._product()
        self.client.get(f"{API}/products/{pid}", name="/products/{id}")
        self.client.get(f"{API}/products/{pid}/aspects", name="/products/{id}/aspects")

    @task(15)
    def reviews(self) -> None:
        pid = self._product()
        params = {"page": random.randint(1, 3)}
        if random.random() < 0.5:
            params["aspect"] = random.choice(catalog["aspects"])
        self.client.get(
            f"{API}/products/{pid}/reviews", params=params, name="/products/{id}/reviews"
        )

    @task(15)
    def recommendations(self) -> None:
        chosen = random.sample(catalog["aspects"], random.randint(1, 3))
        self.client.get(
            f"{API}/recommendations", params={"aspects": ",".join(chosen)}, name="/recommendations"
        )

    @task(10)
    def order(self) -> None:
        self.client.post(
            f"{API}/cart/items",
            json={"product_id": self._product(), "quantity": 1},
            headers=self.headers,
            name="/cart/items",
        )
        self.client.post(
            f"{API}/orders",
            json={**ADDRESS, "payment_method": "cod"},
            headers={**self.headers, "Idempotency-Key": str(uuid.uuid4())},
            name="/orders",
        )
