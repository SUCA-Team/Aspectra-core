"""Model monitoring: monitor_metric enum and run_metrics table (report v4.10.4, Bảng 5.55).

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-25

SQL copied verbatim from docs/db/schema.sql (generated from schema_spec.py).
tests/test_migrations.py checks that `upgrade head` equals docs/db/schema.sql.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_SQL = """
CREATE TYPE monitor_metric AS ENUM ('author_correction_rate', 'label_review_correction_rate', 'below_tau_rate', 'prediction_psi', 'oov_rate', 'mean_length', 'latency_p95_ms');
CREATE TABLE run_metrics (
  run_id bigint REFERENCES analysis_runs (id),
  metric_code monitor_metric,
  value real NOT NULL,
  baseline real,
  threshold real,
  sample_size int NOT NULL,
  flagged boolean DEFAULT false NOT NULL,
  computed_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (run_id, metric_code),
  CHECK (sample_size >= 0),
  CHECK (value >= 0),
  CHECK (metric_code NOT IN ('author_correction_rate', 'label_review_correction_rate', 'below_tau_rate', 'oov_rate') OR value BETWEEN 0 AND 1),
  CHECK (NOT flagged OR threshold IS NOT NULL)
);
"""  # noqa: E501


def upgrade() -> None:
    op.get_bind().exec_driver_sql(UPGRADE_SQL)


def downgrade() -> None:
    conn = op.get_bind()
    conn.exec_driver_sql("DROP TABLE run_metrics")
    conn.exec_driver_sql("DROP TYPE monitor_metric")
