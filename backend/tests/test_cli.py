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
        ["register-model", "phobert-base-v2-s42"],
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


async def test_register_model_folder_as_candidate(cli_on_test_db, db, tmp_path, monkeypatch):
    import json

    from app.core.config import get_settings
    from app.models import ModelVersion
    from app.models.enums import ModelStatus

    folder = tmp_path / "phobert-base-v2-s42"
    folder.mkdir()
    params = {
        "format_version": 1,
        "encoder": "vinai/phobert-base-v2",
        "aspect_order": [
            "BATTERY",
            "CAMERA",
            "DESIGN",
            "FEATURES",
            "GENERAL",
            "PERFORMANCE",
            "PRICE",
            "SCREEN",
            "SER&ACC",
            "STORAGE",
        ],
        "temperature": 1.1647,
        "tau": 0.8,
        "others_threshold": 0.22,
        "max_seq_length": 160,
        "teencode_version": "v1",
    }
    (folder / "params.json").write_text(json.dumps(params))
    (folder / "teencode.json").write_text("{}")
    (folder / "model.safetensors").write_bytes(b"")
    (folder / "metrics.json").write_text(
        json.dumps({"f1_aspect": 0.8826, "f1_sentiment": 0.6815, "metrics": {"ece": 0.0096}})
    )
    monkeypatch.setattr(
        "app.core.config.get_settings",
        lambda: get_settings().model_copy(update={"models_root": tmp_path}),
    )

    model_id, _ = await cli.register_model("phobert-base-v2-s42")
    model = await db.get(ModelVersion, model_id)
    assert model.status is ModelStatus.CANDIDATE and model.artifact_path == "phobert-base-v2-s42"
    assert (model.temperature, model.others_threshold) == (
        pytest.approx(1.1647),
        pytest.approx(0.22),
    )
    assert model.f1_aspect == pytest.approx(0.8826) and model.metrics == {"ece": 0.0096}
    log = await db.scalar(select(AuditLog).where(AuditLog.action == "model.register"))
    assert log.target_id == model_id

    with pytest.raises(SystemExit, match="already exists"):
        await cli.register_model("phobert-base-v2-s42")
    params["aspect_order"] = list(reversed(params["aspect_order"]))
    (folder / "params.json").write_text(json.dumps(params))
    from aspectra_ml import ModelFormatError

    with pytest.raises(ModelFormatError):  # wrong aspect order: refused before anything is saved
        await cli.register_model("phobert-base-v2-s42")
