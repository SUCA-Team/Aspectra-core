"""python -m app.cli create-admin: first admin only (UC07 business rule)."""

import pytest
from sqlalchemy import select

from app import cli
from app.core.security import verify_password
from app.models import AuditLog, User
from app.models.enums import UserRole
from tests.conftest import session_on

pytestmark = pytest.mark.anyio


@pytest.fixture
def cli_on_test_db(db_conn, monkeypatch):
    monkeypatch.setattr(cli, "get_sessionmaker", lambda: lambda: session_on(db_conn))

    class _NoDispose:
        async def dispose(self) -> None: ...

    monkeypatch.setattr(cli, "get_engine", lambda: _NoDispose())


async def test_create_first_admin_once(cli_on_test_db, db):
    user_id = await cli.create_admin("admin@aspectra.vn", "Quản trị", "matkhau123")
    user = await db.get(User, user_id)
    assert user.role is UserRole.ADMIN and verify_password("matkhau123", user.password_hash)
    log = await db.scalar(select(AuditLog).where(AuditLog.target_id == user_id))
    assert log.action == "user.create_initial_admin" and log.actor_id is None

    with pytest.raises(SystemExit, match="already exists"):
        await cli.create_admin("admin2@aspectra.vn", "Quản trị 2", "matkhau123")


def test_parser_exposes_every_setup_command():
    from app.cli import build_parser

    parser = build_parser()
    for argv in (
        ["create-admin", "--email", "a@b.vn", "--full-name", "A"],
        ["seed-reference"],
        ["load-catalog", "--catalog-dir", "x", "--visfd-dir", "y"],
        ["seed-users"],
        ["build-monitor-baseline"],
    ):
        assert parser.parse_args(argv).command == argv[0]


async def test_seed_users_one_per_role_and_idempotent(cli_on_test_db, db):
    created = await cli.seed_users("matkhau123")
    assert len(created) == 4
    roles = set((await db.scalars(select(User.role).where(User.email.in_(created)))).all())
    assert roles == {
        UserRole.SALES_STAFF,
        UserRole.CATEGORY_MANAGER,
        UserRole.CS_AGENT,
        UserRole.BUYER,
    }
    assert await cli.seed_users("matkhau123") == []
