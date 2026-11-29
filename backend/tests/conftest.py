import os

# Tests never start the background batch worker (it would act on the dev database).
os.environ["BATCH_WORKER_ENABLED"] = "false"

import uuid  # noqa: E402
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import hash_password
from app.main import create_app
from app.models import User
from app.models.enums import UserRole

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture
def client():
    with TestClient(create_app()) as c:
        yield c


def alembic_config(url: URL) -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    raw = url.render_as_string(hide_password=False)
    cfg.set_main_option("sqlalchemy.url", raw.replace("%", "%%"))
    return cfg


@contextmanager
def temp_database() -> Iterator[URL]:
    """Create a throwaway empty database next to the dev database; drop it afterwards."""
    base = make_url(get_settings().database_url)
    name = f"aspectra_tmp_{uuid.uuid4().hex[:8]}"
    admin = base.set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    try:
        yield base.set(database=name)
    finally:
        with psycopg.connect(admin, autocommit=True) as conn:
            conn.execute(f'DROP DATABASE "{name}" WITH (FORCE)')


def libpq(url: URL) -> str:
    """URL for psycopg/psql/pg_dump (no SQLAlchemy driver suffix)."""
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


@pytest.fixture
def temp_db_url() -> Iterator[URL]:
    with temp_database() as url:
        yield url


# --- API tests against a migrated throwaway database, one rolled-back transaction per test ----


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session")
def migrated_db_url() -> Iterator[URL]:
    with temp_database() as url:
        command.upgrade(alembic_config(url), "head")
        yield url


@pytest.fixture
async def db_conn(migrated_db_url: URL) -> AsyncIterator[AsyncConnection]:
    engine = create_async_engine(migrated_db_url, poolclass=NullPool)
    async with engine.connect() as conn:
        trans = await conn.begin()
        try:
            yield conn
        finally:
            await trans.rollback()
    await engine.dispose()


def session_on(conn: AsyncConnection) -> AsyncSession:
    """Commits inside the app become savepoints; the outer transaction is rolled back."""
    return AsyncSession(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)


@pytest.fixture
async def db(db_conn: AsyncConnection) -> AsyncIterator[AsyncSession]:
    async with session_on(db_conn) as s:
        yield s


@pytest.fixture
async def api(db_conn: AsyncConnection) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app()

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with session_on(db_conn) as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test/api/v1") as client:
        yield client


@pytest.fixture
def make_user(db: AsyncSession):
    async def _make(role: UserRole, email: str, password: str = "matkhau123", name: str = "Test"):
        user = User(email=email, password_hash=hash_password(password), full_name=name, role=role)
        db.add(user)
        await db.commit()
        return user

    return _make


async def login(api: httpx.AsyncClient, email: str, password: str = "matkhau123") -> str:
    r = await api.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# --- batch fixtures -------------------------------------------------------------------------


class ScriptedPredictor:
    """Test double for AcsaPredictor: labels are written in the review text, e.g.
    "BATTERY:positive:0.95 CAMERA:negative:0.50"; confidence < tau -> below_tau.
    `override` maps review text -> replacement script (to simulate a different model)."""

    def __init__(self, tau: float = 0.80, fail_on: str | None = None) -> None:
        self.tau = tau
        self.fail_on = fail_on
        self.override: dict[str, str] = {}

    def predict(self, texts):
        from aspectra_ml import AspectPrediction, Prediction

        out = []
        for text in texts:
            if self.fail_on and self.fail_on in text:
                raise RuntimeError("simulated failure")
            script = self.override.get(text, text)
            aspects = {}
            for token in script.split():
                if token.count(":") == 2:
                    code, pol, conf = token.split(":")
                    c = float(conf)
                    aspects[code] = AspectPrediction(pol, c, c < self.tau)
            out.append(
                Prediction(
                    aspects=aspects, is_others=not aspects, words=tuple(text.lower().split())
                )
            )
        return out


@pytest.fixture
def make_runner(db_conn):
    from app.batch.monitor import ModelMonitor, MonitorBaseline
    from app.batch.runner import BatchRunner
    from app.core.config import get_settings
    from app.core.latency import LatencyRecorder

    def _make(predictor=None, baseline: MonitorBaseline | None = None, latency=None, **overrides):
        settings = get_settings().model_copy(update={"batch_yield_seconds": 0, **overrides})
        return BatchRunner(
            lambda: session_on(db_conn),
            predictor or ScriptedPredictor(),
            settings,
            ModelMonitor(settings, baseline or MonitorBaseline.empty()),
            latency or LatencyRecorder(),
        )

    return _make
