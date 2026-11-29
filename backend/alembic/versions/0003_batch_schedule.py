"""Batch schedule (UC21) and global negative rate per aspect (decisions 30/11/2026).

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-30

SQL follows docs/db/schema.sql (generated from schema_spec.py); tests/test_migrations.py checks
that `upgrade head` equals it.

aspect_priors gets p_global_neg (global negative rate, for smoothed negative scores used by IQR).
Existing rows cannot be backfilled here (the value is measured on Train), so they are deleted:
run `python -m app.cli seed-reference` again after upgrading. Batch runs refuse to start while
aspect_priors is incomplete.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_SQL = """
DELETE FROM aspect_priors;
ALTER TABLE aspect_priors ADD COLUMN p_global_neg real NOT NULL;
ALTER TABLE aspect_priors ADD CHECK (p_global_neg BETWEEN 0 AND 1);
ALTER TABLE aspect_priors ADD CHECK (p_global + p_global_neg <= 1);
CREATE TABLE batch_schedule (
  id smallint DEFAULT 1,
  enabled boolean DEFAULT false NOT NULL,
  interval_days smallint DEFAULT 1 NOT NULL,
  run_time time DEFAULT '02:00' NOT NULL,
  next_run_at timestamptz,
  set_by bigint REFERENCES users (id),
  updated_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (id),
  CHECK (id = 1),
  CHECK (interval_days > 0),
  CHECK (NOT enabled OR next_run_at IS NOT NULL)
);
"""


def upgrade() -> None:
    op.get_bind().exec_driver_sql(UPGRADE_SQL)


def downgrade() -> None:
    conn = op.get_bind()
    conn.exec_driver_sql("DROP TABLE batch_schedule")
    conn.exec_driver_sql("ALTER TABLE aspect_priors DROP COLUMN p_global_neg")
