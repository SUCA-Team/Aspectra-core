"""UC07, UC08 / Bảng 5.56 /auth. Acceptance: TC-24 .. TC-28."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.models import AuthSession, User
from app.models.enums import UserRole
from tests.conftest import bearer, login

pytestmark = pytest.mark.anyio

NEW = {"email": "nguoimua@example.com", "password": "matkhau123", "full_name": "Nguyễn Văn A"}


async def test_tc24_register_creates_buyer_with_hashed_password(api, db):
    r = await api.post("/auth/register", json={**NEW, "email": "NguoiMua@Example.com"})
    assert r.status_code == 201
    body = r.json()
    assert body["role"] == "buyer" and body["email"] == "nguoimua@example.com"
    stored = await db.scalar(select(User.password_hash).where(User.id == body["id"]))
    assert stored and stored != NEW["password"] and stored.startswith("$argon2id$")


async def test_register_rejects_short_password(api):
    r = await api.post("/auth/register", json={**NEW, "password": "1234567"})
    assert r.status_code == 422
    assert "password" in r.json()["error"]["fields"]


async def test_tc25_duplicate_email(api):
    assert (await api.post("/auth/register", json=NEW)).status_code == 201
    r = await api.post("/auth/register", json=NEW)
    assert r.status_code == 409 and r.json()["error"]["code"] == "EMAIL_EXISTS"


async def test_tc26_wrong_password_and_wrong_email_same_message(api):
    await api.post("/auth/register", json=NEW)
    wrong_pw = await api.post("/auth/login", json={"email": NEW["email"], "password": "sai12345"})
    wrong_email = await api.post(
        "/auth/login", json={"email": "khongco@example.com", "password": NEW["password"]}
    )
    assert wrong_pw.status_code == wrong_email.status_code == 401
    assert wrong_pw.json() == wrong_email.json()


async def test_login_then_me(api):
    await api.post("/auth/register", json=NEW)
    r = await api.post("/auth/login", json={"email": NEW["email"], "password": NEW["password"]})
    assert r.status_code == 200
    body = r.json()
    assert body["role"] == "buyer" and body["token_type"] == "bearer"
    assert body["expires_in"] == 720 * 60
    me = await api.get("/auth/me", headers=bearer(body["access_token"]))
    assert me.status_code == 200
    assert me.json() == {
        "id": me.json()["id"],
        "email": NEW["email"],
        "full_name": NEW["full_name"],
        "role": "buyer",
    }


async def test_tc27_token_unusable_after_logout(api):
    await api.post("/auth/register", json=NEW)
    token = await login(api, NEW["email"], NEW["password"])
    assert (await api.post("/auth/logout", headers=bearer(token))).status_code == 204
    r = await api.get("/auth/me", headers=bearer(token))
    assert r.status_code == 401 and r.json()["error"]["code"] == "UNAUTHORIZED"


async def test_logout_only_ends_that_session(api):
    await api.post("/auth/register", json=NEW)
    t1 = await login(api, NEW["email"], NEW["password"])
    t2 = await login(api, NEW["email"], NEW["password"])
    await api.post("/auth/logout", headers=bearer(t1))
    assert (await api.get("/auth/me", headers=bearer(t2))).status_code == 200


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer not-a-jwt"}])
async def test_tc28_missing_or_invalid_token(api, headers):
    r = await api.get("/auth/me", headers=headers)
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHORIZED"


async def test_tampered_token_rejected(api):
    await api.post("/auth/register", json=NEW)
    token = await login(api, NEW["email"], NEW["password"])
    head, payload, sig = token.split(".")
    forged = f"{head}.{payload}.{sig[:-2]}{'AA' if sig[-2:] != 'AA' else 'BB'}"
    assert (await api.get("/auth/me", headers=bearer(forged))).status_code == 401


async def test_expired_session_rejected(api, db):
    await api.post("/auth/register", json=NEW)
    token = await login(api, NEW["email"], NEW["password"])
    past = datetime.now(UTC) - timedelta(hours=2)
    await db.execute(
        update(AuthSession).values(created_at=past, expires_at=past + timedelta(hours=1))
    )
    await db.commit()
    assert (await api.get("/auth/me", headers=bearer(token))).status_code == 401


async def test_staff_cannot_self_register_as_staff(api):
    r = await api.post("/auth/register", json={**NEW, "role": "admin"})
    assert r.status_code == 201 and r.json()["role"] == UserRole.BUYER


async def test_concurrent_duplicate_register_returns_409(api, monkeypatch):
    """Both requests pass the existence check; the UNIQUE constraint must still give 409."""
    from app.repositories.users import UserRepository

    assert (await api.post("/auth/register", json=NEW)).status_code == 201

    async def not_found(self, email):
        return None

    monkeypatch.setattr(UserRepository, "get_by_email", not_found)
    r = await api.post("/auth/register", json=NEW)
    assert r.status_code == 409 and r.json()["error"]["code"] == "EMAIL_EXISTS"


async def test_password_hashing_runs_off_the_event_loop(api, monkeypatch):
    """argon2 must not block the event loop (NF-02 at 200 users: logins of 9 s, P99 2 s)."""
    import threading

    from app.core import security

    loop_thread = threading.current_thread()
    seen = []
    real_hash, real_verify = security._hasher.hash, security._hasher.verify

    def spy(real):
        def wrapped(*args):
            seen.append(threading.current_thread() is not loop_thread)
            return real(*args)

        return wrapped

    monkeypatch.setattr(security._hasher, "hash", spy(real_hash))
    monkeypatch.setattr(security._hasher, "verify", spy(real_verify))
    assert (await api.post("/auth/register", json=NEW)).status_code == 201
    assert (
        await api.post("/auth/login", json={"email": NEW["email"], "password": NEW["password"]})
    ).status_code == 200
    wrong = {"email": "khongco@example.com", "password": "sai12345"}
    assert (await api.post("/auth/login", json=wrong)).status_code == 401
    assert seen == [True, True, True]  # register hash, login verify, dummy verify
