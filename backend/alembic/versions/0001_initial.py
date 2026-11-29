"""Initial schema: snapshot of docs/db/schema.sql (23 tables, 16 enum types).

Revision ID: 0001
Revises:
Create Date: 2026-11-15

The SQL lives next to this file (0001_initial.sql) as a frozen copy of docs/db/schema.sql,
generated from docs/db/schema_spec.py. tests/test_migrations.py checks that the copy matches.
Later schema changes: edit schema_spec.py, regenerate schema.sql, then write a NEW migration.
Never edit this revision or its .sql file.
"""

import re
from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL_FILE = Path(__file__).with_suffix(".sql")


def _schema_sql() -> str:
    # Alembic already wraps the migration in a transaction, so drop the file's BEGIN/COMMIT.
    lines = SQL_FILE.read_text(encoding="utf-8").splitlines()
    return "\n".join(line for line in lines if line.strip() not in {"BEGIN;", "COMMIT;"})


def upgrade() -> None:
    # The driver treats "%" as a parameter placeholder (the audit trigger message has one),
    # so escape it as "%%".
    op.get_bind().exec_driver_sql(_schema_sql().replace("%", "%%"))


def downgrade() -> None:
    sql = SQL_FILE.read_text(encoding="utf-8")
    tables = re.findall(r"^CREATE TABLE (\w+)", sql, flags=re.M)
    types = re.findall(r"^CREATE TYPE (\w+)", sql, flags=re.M)
    functions = re.findall(r"^CREATE FUNCTION (\w+)", sql, flags=re.M)
    conn = op.get_bind()
    conn.exec_driver_sql(f"DROP TABLE {', '.join(reversed(tables))} CASCADE")
    for fn in functions:
        conn.exec_driver_sql(f"DROP FUNCTION {fn}()")
    conn.exec_driver_sql(f"DROP TYPE {', '.join(reversed(types))}")
