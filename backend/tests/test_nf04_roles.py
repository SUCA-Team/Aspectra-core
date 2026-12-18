"""NF-04: role-based access checked for every endpoint and every role (report: "kiểm thử phân
quyền theo từng vai trò").

The expected access below is written by hand from the actor column of Bảng 5.56 and Bảng C.1,
not read from the code, so a wrong role dependency fails here. Every route of the application
must be listed: a new endpoint without an entry fails test_every_route_is_classified.

For each protected endpoint: no token -> 401; a role not allowed -> 403 FORBIDDEN; an allowed
role -> anything but 401/403 (usually 404 or 422, since ids and bodies are dummies). Public
endpoints must not ask for a token.
"""

import importlib

import pytest

from app.models.enums import UserRole
from tests.conftest import bearer, login

pytestmark = pytest.mark.anyio

ROUTER_MODULES = (
    "health auth admin_users admin_audit dashboard catalog shopping admin_orders admin_products "
    "reviews analyze admin_runs"
).split()

PUBLIC = "public"
ANY_ROLE = "any"
BUYER = {UserRole.BUYER}
SALES = {UserRole.SALES_STAFF}
CATEGORY = {UserRole.CATEGORY_MANAGER}
REVIEW_DESK = {UserRole.CS_AGENT, UserRole.CATEGORY_MANAGER}
ADMIN = {UserRole.ADMIN}

EXPECTED: dict[tuple[str, str], object] = {
    # Mua sắm, tài khoản (Bảng 5.56)
    ("GET", "/health"): PUBLIC,
    ("POST", "/auth/register"): PUBLIC,
    ("POST", "/auth/login"): PUBLIC,
    ("POST", "/auth/logout"): ANY_ROLE,
    ("GET", "/auth/me"): ANY_ROLE,
    ("GET", "/brands"): PUBLIC,
    ("GET", "/aspects"): PUBLIC,
    ("GET", "/products"): PUBLIC,
    ("GET", "/products/{product_id}"): PUBLIC,
    ("GET", "/products/{product_id}/aspects"): PUBLIC,
    ("GET", "/products/{product_id}/reviews"): PUBLIC,
    ("GET", "/recommendations"): PUBLIC,
    ("POST", "/analyze"): PUBLIC,
    # Mua bán, đánh giá sau mua: người mua
    ("GET", "/cart"): BUYER,
    ("POST", "/cart/items"): BUYER,
    ("PATCH", "/cart/items/{product_id}"): BUYER,
    ("DELETE", "/cart/items/{product_id}"): BUYER,
    ("POST", "/orders"): BUYER,
    ("GET", "/mock-pay/{payment_id}"): BUYER,
    ("POST", "/mock-pay/{payment_id}"): BUYER,
    ("GET", "/me/orders"): BUYER,
    ("GET", "/me/orders/{order_id}"): BUYER,
    ("POST", "/me/orders/{order_id}/cancel"): BUYER,
    ("POST", "/order-items/{order_item_id}/review"): BUYER,
    ("PUT", "/reviews/{review_id}/aspect-feedback"): BUYER,
    # Nhân viên bán hàng (UC28)
    ("GET", "/admin/orders"): SALES,
    ("GET", "/admin/orders/{order_id}"): SALES,
    ("PATCH", "/admin/orders/{order_id}/status"): SALES,
    ("PATCH", "/admin/orders/{order_id}/payment"): SALES,
    # Quản lý ngành hàng (UC12, UC15)
    ("GET", "/dashboard/aspects"): CATEGORY,
    ("GET", "/admin/products"): CATEGORY,
    ("POST", "/admin/products"): CATEGORY,
    ("GET", "/admin/products/{product_id}"): CATEGORY,
    ("PUT", "/admin/products/{product_id}"): CATEGORY,
    ("PATCH", "/admin/products/{product_id}/status"): CATEGORY,
    ("GET", "/admin/products/{product_id}/stock-movements"): CATEGORY,
    ("POST", "/admin/products/{product_id}/stock-movements"): CATEGORY,
    # CSKH và quản lý ngành hàng (UC16)
    ("GET", "/reviews/search"): REVIEW_DESK,
    ("GET", "/reviews/{review_id}/order"): REVIEW_DESK,
    # Quản trị hệ thống (UC19-UC23)
    ("GET", "/admin/users"): ADMIN,
    ("POST", "/admin/users"): ADMIN,
    ("PATCH", "/admin/users/{user_id}"): ADMIN,
    ("GET", "/admin/audit-logs"): ADMIN,
    ("POST", "/admin/runs"): ADMIN,
    ("GET", "/admin/runs"): ADMIN,
    ("GET", "/admin/runs/schedule"): ADMIN,
    ("PUT", "/admin/runs/schedule"): ADMIN,
    ("GET", "/admin/runs/{run_id}"): ADMIN,
    ("GET", "/admin/runs/{run_id}/diff"): ADMIN,
    ("POST", "/admin/runs/{run_id}/publish"): ADMIN,
    ("POST", "/admin/runs/{run_id}/reject"): ADMIN,
    ("GET", "/admin/models"): ADMIN,
    ("GET", "/admin/models/{model_id}"): ADMIN,
    ("GET", "/admin/models/{model_id}/monitoring"): ADMIN,
    ("POST", "/admin/models/{model_id}/approve"): ADMIN,
    ("POST", "/admin/models/{model_id}/reject"): ADMIN,
    ("POST", "/admin/models/{model_id}/restore"): ADMIN,
}


def app_routes() -> set[tuple[str, str]]:
    routes = set()
    for name in ROUTER_MODULES:
        for route in importlib.import_module(f"app.routers.{name}").router.routes:
            routes |= {(method, route.path) for method in route.methods}
    return routes


def concrete(path: str) -> str:
    """Dummy ids: the access check runs before the record is looked up."""
    parts = [("999999" if p.startswith("{") else p) for p in path.split("/")]
    return "/".join(parts)


async def call(api, method: str, path: str, headers: dict | None = None):
    body = {} if method in {"POST", "PUT", "PATCH"} else None
    return await api.request(method, concrete(path), json=body, headers=headers or {})


def test_every_route_is_classified():
    routes = app_routes()
    assert routes - EXPECTED.keys() == set(), "new endpoint: add it to EXPECTED"
    assert EXPECTED.keys() - routes == set(), "EXPECTED lists an endpoint that no longer exists"
    assert len(routes) == 57  # 56 GĐ1 endpoints (Bảng 5.56, C.1) + /health


@pytest.fixture
async def tokens(api, make_user) -> dict[UserRole, dict[str, str]]:
    out = {}
    for role in UserRole:
        email = f"{role.value}@nf04.example.com"
        await make_user(role, email)
        out[role] = bearer(await login(api, email))
    return out


async def test_access_matrix(api, tokens):
    checked = 0
    for (method, path), allowed in sorted(EXPECTED.items()):
        if path == "/auth/logout":
            continue  # revokes the token; checked in test_logout_any_role
        if allowed == PUBLIC:
            r = await call(api, method, path)
            assert r.status_code != 401, (method, path)
            checked += 1
            continue
        r = await call(api, method, path)
        assert r.status_code == 401, (method, path, "no token", r.status_code)
        roles = set(UserRole) if allowed == ANY_ROLE else allowed
        for role, headers in tokens.items():
            r = await call(api, method, path, headers)
            if role in roles:
                assert r.status_code not in (401, 403), (method, path, role, r.status_code)
            else:
                assert r.status_code == 403, (method, path, role, r.status_code)
                assert r.json()["error"]["code"] == "FORBIDDEN"
            checked += 1
    assert checked == 11 + 45 * 5  # 11 public + 45 protected (logout apart) x 5 roles


async def test_logout_any_role(api, tokens):
    assert (await api.post("/auth/logout")).status_code == 401
    for role, headers in tokens.items():
        r = await api.post("/auth/logout", headers=headers)
        assert r.status_code in (200, 204), (role, r.status_code)
        assert (await api.get("/auth/me", headers=headers)).status_code == 401
