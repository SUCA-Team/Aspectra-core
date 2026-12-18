"""UC19 / Phụ lục C /admin/users. Acceptance: TC-55, TC-56."""

import pytest
from sqlalchemy import select

from app.models import AuditLog
from app.models.enums import UserRole
from tests.conftest import bearer, login

pytestmark = pytest.mark.anyio


@pytest.fixture
async def admin_token(api, make_user):
    await make_user(UserRole.ADMIN, "admin@aspectra.vn")
    return await login(api, "admin@aspectra.vn")


async def test_tc56_cs_agent_forbidden(api, make_user):
    await make_user(UserRole.CS_AGENT, "cskh@aspectra.vn")
    token = await login(api, "cskh@aspectra.vn")
    r = await api.get("/admin/users", headers=bearer(token))
    assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN"


async def test_admin_lists_and_filters_by_role(api, make_user, admin_token):
    await make_user(UserRole.SALES_STAFF, "nvbh1@aspectra.vn")
    await make_user(UserRole.SALES_STAFF, "nvbh2@aspectra.vn")
    await make_user(UserRole.BUYER, "mua@example.com")
    r = await api.get("/admin/users", params={"role": "sales_staff"}, headers=bearer(admin_token))
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 2 and {u["email"] for u in body["items"]} == {
        "nvbh1@aspectra.vn",
        "nvbh2@aspectra.vn",
    }
    r = await api.get("/admin/users", params={"size": 2, "page": 2}, headers=bearer(admin_token))
    assert r.json()["total"] == 4 and len(r.json()["items"]) == 2


async def test_tc55_lock_revokes_sessions_and_blocks_login(api, db, make_user, admin_token):
    staff = await make_user(UserRole.SALES_STAFF, "nvbh@aspectra.vn")
    staff_token = await login(api, "nvbh@aspectra.vn")

    r = await api.patch(
        f"/admin/users/{staff.id}", json={"is_locked": True}, headers=bearer(admin_token)
    )
    assert r.status_code == 200 and r.json()["is_locked"] is True

    assert (await api.get("/auth/me", headers=bearer(staff_token))).status_code == 401
    relogin = await api.post(
        "/auth/login", json={"email": "nvbh@aspectra.vn", "password": "matkhau123"}
    )
    assert relogin.status_code == 401 and relogin.json()["error"]["code"] == "ACCOUNT_LOCKED"

    logs = (
        await db.scalars(
            select(AuditLog).where(AuditLog.target_type == "user", AuditLog.target_id == staff.id)
        )
    ).all()
    assert len(logs) == 1
    assert logs[0].detail["changes"]["is_locked"] == {"from": False, "to": True}
    assert logs[0].detail["revoked_sessions"] == 1


async def test_unlock_allows_login_again(api, make_user, admin_token):
    staff = await make_user(UserRole.SALES_STAFF, "nvbh@aspectra.vn")
    for locked in (True, False):
        await api.patch(
            f"/admin/users/{staff.id}", json={"is_locked": locked}, headers=bearer(admin_token)
        )
    assert await login(api, "nvbh@aspectra.vn")


async def test_change_role_is_audited(api, db, make_user, admin_token):
    staff = await make_user(UserRole.SALES_STAFF, "nv@aspectra.vn")
    r = await api.patch(
        f"/admin/users/{staff.id}", json={"role": "category_manager"}, headers=bearer(admin_token)
    )
    assert r.json()["role"] == "category_manager"
    log = await db.scalar(select(AuditLog).where(AuditLog.target_id == staff.id))
    assert log.action == "user.update"
    assert log.detail["changes"]["role"] == {"from": "sales_staff", "to": "category_manager"}


@pytest.mark.parametrize("change", [{"is_locked": True}, {"role": "buyer"}])
async def test_admin_cannot_lock_or_demote_self(api, admin_token, change):
    me = (await api.get("/auth/me", headers=bearer(admin_token))).json()
    r = await api.patch(f"/admin/users/{me['id']}", json=change, headers=bearer(admin_token))
    assert r.status_code == 422 and r.json()["error"]["code"] == "SELF_CHANGE"


async def test_admin_can_rename_self(api, admin_token):
    me = (await api.get("/auth/me", headers=bearer(admin_token))).json()
    r = await api.patch(
        f"/admin/users/{me['id']}", json={"full_name": "Quản trị"}, headers=bearer(admin_token)
    )
    assert r.status_code == 200 and r.json()["full_name"] == "Quản trị"


async def test_email_change_to_existing_email(api, make_user, admin_token):
    a = await make_user(UserRole.CS_AGENT, "a@aspectra.vn")
    await make_user(UserRole.CS_AGENT, "b@aspectra.vn")
    r = await api.patch(
        f"/admin/users/{a.id}", json={"email": "B@aspectra.vn"}, headers=bearer(admin_token)
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "EMAIL_EXISTS"


async def test_unknown_user_404(api, admin_token):
    r = await api.patch("/admin/users/999999", json={"full_name": "x"}, headers=bearer(admin_token))
    assert r.status_code == 404


async def test_no_change_writes_no_audit(api, db, make_user, admin_token):
    staff = await make_user(UserRole.CS_AGENT, "c@aspectra.vn", name="C")
    await api.patch(
        f"/admin/users/{staff.id}", json={"full_name": "C"}, headers=bearer(admin_token)
    )
    assert await db.scalar(select(AuditLog).where(AuditLog.target_id == staff.id)) is None


STAFF = {
    "full_name": "Lê Thị B",
    "email": "NVBH.moi@Aspectra.vn",
    "role": "sales_staff",
    "password": "tamthoi123",
}


async def test_admin_creates_staff_who_can_log_in(api, db, admin_token):
    r = await api.post("/admin/users", json=STAFF, headers=bearer(admin_token))
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "nvbh.moi@aspectra.vn" and body["role"] == "sales_staff"
    assert not body["is_locked"]
    log = await db.scalar(select(AuditLog).where(AuditLog.target_id == body["id"]))
    assert log.action == "user.create" and log.detail == {"role": "sales_staff"}
    assert await login(api, "nvbh.moi@aspectra.vn", "tamthoi123")


async def test_create_existing_email_409(api, make_user, admin_token):
    await make_user(UserRole.CS_AGENT, "nvbh.moi@aspectra.vn")
    r = await api.post("/admin/users", json=STAFF, headers=bearer(admin_token))
    assert r.status_code == 409 and r.json()["error"]["code"] == "EMAIL_EXISTS"


async def test_admin_cannot_create_buyer(api, admin_token):
    r = await api.post("/admin/users", json={**STAFF, "role": "buyer"}, headers=bearer(admin_token))
    assert r.status_code == 422 and r.json()["error"]["code"] == "ROLE_NOT_ALLOWED"


async def test_non_admin_cannot_create(api, make_user):
    await make_user(UserRole.CATEGORY_MANAGER, "qlnh@aspectra.vn")
    token = await login(api, "qlnh@aspectra.vn")
    assert (await api.post("/admin/users", json=STAFF, headers=bearer(token))).status_code == 403


async def test_be12_sorting_and_last_login(api, db, make_user, admin_token):
    from sqlalchemy import update

    from app.models import AuthSession, User

    admin = bearer(admin_token)
    await make_user(UserRole.SALES_STAFF, "an@aspectra.vn", name="An")
    await make_user(UserRole.CS_AGENT, "chi@aspectra.vn", name="Chi")
    locked = await make_user(UserRole.CATEGORY_MANAGER, "binh@aspectra.vn", name="Bình")
    await db.execute(update(User).where(User.id == locked.id).values(is_active=False))
    await db.commit()
    await login(api, "an@aspectra.vn")  # Chi and Bình never log in

    async def listed(**params) -> list[dict]:
        r = await api.get("/admin/users", params=params, headers=admin)
        assert r.status_code == 200, r.text
        return r.json()["items"]

    users = {u["email"]: u for u in await listed()}
    assert users["an@aspectra.vn"]["last_login_at"] is not None
    assert users["chi@aspectra.vn"]["last_login_at"] is None
    an = await db.scalar(
        select(AuthSession.created_at).join(User).where(User.email == "an@aspectra.vn")
    )
    assert users["an@aspectra.vn"]["last_login_at"].startswith(an.isoformat()[:19])

    names = [u["full_name"] for u in await listed(sort_by="full_name", order="desc")]
    assert names[:3] == ["Test", "Chi", "Bình"] and names[-1] == "An"
    # Never logged in: last, in both directions.
    for order in ("asc", "desc"):
        emails = [u["email"] for u in await listed(sort_by="last_login_at", order=order)]
        assert set(emails[-2:]) == {"chi@aspectra.vn", "binh@aspectra.vn"}
    assert (await listed(sort_by="is_locked", order="desc"))[0]["email"] == "binh@aspectra.vn"
    roles = [u["role"] for u in await listed(sort_by="role")]
    assert roles == ["sales_staff", "category_manager", "cs_agent", "admin"]
    # Sorting happens before paging.
    page = await listed(sort_by="full_name", size=1, page=2)
    assert [u["full_name"] for u in page] == ["Bình"]
    for bad in ({"sort_by": "email"}, {"sort_by": "role", "order": "up"}):
        r = await api.get("/admin/users", params=bad, headers=admin)
        assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"

    r = await api.patch(f"/admin/users/{locked.id}", json={"is_locked": False}, headers=admin)
    assert r.status_code == 200 and r.json()["last_login_at"] is None
