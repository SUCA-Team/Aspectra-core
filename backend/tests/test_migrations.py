"""Migrations must reproduce docs/db/schema.sql exactly and keep every constraint check passing.

docs/db/schema.sql is generated from docs/db/schema_spec.py (the source of truth). After a schema
change, write a new migration until `test_head_matches_docs_schema` passes again.
Needs the db service and the `psql` and `pg_dump` clients on PATH.
"""

import re
import shutil
import subprocess
from pathlib import Path

import psycopg
import pytest
from alembic import command

from tests.conftest import alembic_config, libpq, temp_database

REPO = Path(__file__).resolve().parents[2]
DOCS_SCHEMA = REPO / "docs" / "db" / "schema.sql"
CONSTRAINT_CHECKS = REPO / "docs" / "db" / "kiem_tra_rang_buoc.sql"
EXPECTED_TABLES = 25
EXPECTED_ENUMS = 17
EXPECTED_REJECTIONS = 38

pytestmark = pytest.mark.skipif(
    shutil.which("psql") is None or shutil.which("pg_dump") is None,
    reason="psql/pg_dump client not installed",
)


def _schema_dump(url: str) -> str:
    out = subprocess.run(
        ["pg_dump", "--schema-only", "--no-owner", "--no-privileges", url],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    # Drop Alembic's bookkeeping table and dump noise (comments, SET, restrict tokens).
    out = re.sub(r"CREATE TABLE public\.alembic_version .*?;\n", "", out, flags=re.S)
    out = re.sub(
        r"ALTER TABLE ONLY public\.alembic_version\s+ADD CONSTRAINT .*?;\n", "", out, flags=re.S
    )
    keep = [
        line
        for line in out.splitlines()
        if line.strip()
        and not line.startswith(("--", "SET ", "SELECT pg_catalog", "\\restrict", "\\unrestrict"))
    ]
    return _sort_columns("\n".join(keep))


def _sort_columns(dump: str) -> str:
    """ADD COLUMN always appends while schema_spec.py keeps the report's order, so sort the lines
    inside each CREATE TABLE. Everything else (types, defaults, names) is still compared."""

    def sort_body(m: re.Match[str]) -> str:
        body = sorted(line.strip().rstrip(",") for line in m[2].splitlines())
        return m[1] + "\n".join(body) + "\n);"

    return re.sub(r"(CREATE TABLE [^\n]+\(\n)(.*?)\n\);", sort_body, dump, flags=re.S)


def _counts(url: str) -> tuple[int, int]:
    with psycopg.connect(url) as conn:
        tables = conn.execute(
            "SELECT count(*) FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_name <> 'alembic_version'"
        ).fetchone()[0]
        enums = conn.execute(
            "SELECT count(*) FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace "
            "WHERE n.nspname = 'public' AND t.typtype = 'e'"
        ).fetchone()[0]
    return tables, enums


def test_head_matches_docs_schema(temp_db_url):
    command.upgrade(alembic_config(temp_db_url), "head")
    with temp_database() as reference:
        subprocess.run(
            ["psql", libpq(reference), "-v", "ON_ERROR_STOP=1", "-q", "-f", str(DOCS_SCHEMA)],
            capture_output=True,
            check=True,
        )
        expected = _schema_dump(libpq(reference))
    actual = _schema_dump(libpq(temp_db_url))
    assert actual == expected, "migrations differ from docs/db/schema.sql: write a new migration"


def test_upgrade_constraints_downgrade(temp_db_url):
    url = libpq(temp_db_url)
    cfg = alembic_config(temp_db_url)

    command.upgrade(cfg, "head")
    assert _counts(url) == (EXPECTED_TABLES, EXPECTED_ENUMS)

    # "%" in the audit trigger message must be stored as a single "%", not "%%".
    with psycopg.connect(url) as conn:
        src = conn.execute(
            "SELECT prosrc FROM pg_proc WHERE proname = 'audit_logs_append_only'"
        ).fetchone()[0]
    assert "(%)" in src and "%%" not in src

    result = subprocess.run(
        ["psql", url, "-f", str(CONSTRAINT_CHECKS)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert (result.stdout + result.stderr).count("OK  bị từ chối") == EXPECTED_REJECTIONS

    command.downgrade(cfg, "base")
    assert _counts(url) == (0, 0)


def test_0004_fills_sku_of_existing_products_and_downgrades_refunds(temp_db_url):
    url, cfg = libpq(temp_db_url), alembic_config(temp_db_url)
    command.upgrade(cfg, "0003")
    with psycopg.connect(url) as conn:
        conn.execute("INSERT INTO brands (name) VALUES ('X')")
        conn.execute(
            "INSERT INTO products (brand_id, name, price, data_group) VALUES "
            "(1, 'iPhone 7 Plus', 1, 'A'), (1, 'Novaa Pulse 5', 1, 'B'), (1, 'Other', 1, 'B')"
        )
        conn.execute(
            "INSERT INTO users (email, password_hash, full_name, role) "
            "VALUES ('a@x.vn', 'h', 'A', 'sales_staff')"
        )
        conn.execute(
            "INSERT INTO orders (code, user_id, idempotency_key, status, payment_method, subtotal, "
            "shipping_fee, total, recipient_name, phone, address, cancel_reason) VALUES "
            "('D1', 1, gen_random_uuid(), 'cancelled', 'mock_online', 1, 0, 1, 'A', '0', 'x', 'y')"
        )
        conn.execute(
            "INSERT INTO payments (order_id, amount, status, completed_at) "
            "VALUES (1, 1, 'refund_pending', now())"
        )
    command.upgrade(cfg, "0004")
    with psycopg.connect(url) as conn:
        assert [r[0] for r in conn.execute("SELECT sku FROM products ORDER BY id")] == [
            "A08",
            "B01",
            "SP-3",
        ]
        conn.execute(
            "UPDATE payments SET status = 'refunded', refunded_at = now(), refunded_by = 1"
        )
    command.downgrade(cfg, "0003")
    with psycopg.connect(url) as conn:
        assert conn.execute("SELECT status::text FROM payments").fetchone() == ("refund_pending",)
    command.upgrade(cfg, "head")
