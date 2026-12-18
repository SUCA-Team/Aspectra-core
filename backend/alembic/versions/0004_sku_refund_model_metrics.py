"""Product sku/description/images, refunds, model metrics (report v4.10.12, DACN_03 mục 33).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-02

SQL follows docs/db/schema.sql (generated from schema_spec.py). ADD COLUMN appends, so column
order differs from schema.sql; tests/test_migrations.py compares the schemas ignoring it.

A new enum value cannot be used in the transaction that adds it, and the payments index uses
'refunded', so ADD VALUE is committed first. IF NOT EXISTS makes a retry safe if the rest fails.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# sku = product_key of docs/research/nhom_b/products_group{A,B}.csv (frozen copy).
SKUS: tuple[tuple[str, str], ...] = (
    ("A01", "Samsung Galaxy A50"),
    ("A02", "Samsung Galaxy A50s"),
    ("A03", "Samsung Galaxy A51"),
    ("A04", "Samsung Galaxy A70"),
    ("A05", "Samsung Galaxy A71"),
    ("A06", "Vsmart Joy 3"),
    ("A07", "Xiaomi Redmi Note 9S"),
    ("A08", "iPhone 7 Plus"),
    ("B01", "Novaa Pulse 5"),
    ("B02", "Novaa Pulse 5 Pro"),
    ("B03", "Novaa Edge 10"),
    ("B04", "Novaa Lite 2"),
    ("B05", "Kestra K8"),
    ("B06", "Kestra K8 Plus"),
    ("B07", "Kestra Neo 3"),
    ("B08", "Kestra Max 20"),
    ("B09", "Lumira One"),
    ("B10", "Lumira One Max"),
    ("B11", "Lumira Mini"),
    ("B12", "Vexo V20"),
    ("B13", "Vexo V20 SE"),
    ("B14", "Vexo Y5"),
    ("B15", "Vexo X1"),
    ("B16", "Orbis Play 4"),
    ("B17", "Orbis Play 4 Pro"),
    ("B18", "Orbis Go"),
    ("B19", "Tano T3"),
    ("B20", "Tano T3 Plus"),
    ("B21", "Tano C1"),
    ("B22", "Tano Pro 8"),
)

PRODUCTS_SQL = """
ALTER TABLE products ALTER COLUMN sku SET NOT NULL;
ALTER TABLE products ADD UNIQUE (sku);
ALTER TABLE products ADD COLUMN description text;
ALTER TABLE products ADD COLUMN images jsonb DEFAULT '[]' NOT NULL;
ALTER TABLE products ADD CHECK (jsonb_typeof(images) = 'array');
"""

PAYMENTS_SQL = """
ALTER TABLE payments ADD COLUMN refunded_at timestamptz;
ALTER TABLE payments ADD COLUMN refunded_by bigint REFERENCES users (id);
ALTER TABLE payments ADD COLUMN refund_note text;
ALTER TABLE payments ADD CHECK (
  (status = 'refunded') = (refunded_at IS NOT NULL AND refunded_by IS NOT NULL));
DROP INDEX payments_uq0;
CREATE UNIQUE INDEX payments_uq0 ON payments (order_id)
  WHERE status IN ('succeeded', 'refund_pending', 'refunded');
"""

MODELS_SQL = """
ALTER TABLE model_versions ADD COLUMN metrics jsonb DEFAULT '{}' NOT NULL;
ALTER TABLE model_versions ADD COLUMN created_at timestamptz DEFAULT now() NOT NULL;
UPDATE model_versions SET created_at = approved_at WHERE approved_at IS NOT NULL;
ALTER TABLE model_versions ADD CHECK (jsonb_typeof(metrics) = 'object');
CREATE UNIQUE INDEX model_versions_uq1 ON model_versions (status) WHERE status = 'candidate';
"""


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE payment_status ADD VALUE IF NOT EXISTS 'refunded'")

    conn = op.get_bind()
    conn.exec_driver_sql("ALTER TABLE products ADD COLUMN sku varchar(40)")
    for sku, name in SKUS:
        conn.execute(
            sa.text("UPDATE products SET sku = :sku WHERE name = :name"), {"sku": sku, "name": name}
        )
    # Any other product (none in the seeded catalogue) gets a unique placeholder.
    conn.exec_driver_sql("UPDATE products SET sku = 'SP-' || id WHERE sku IS NULL")
    for sql in (PRODUCTS_SQL, PAYMENTS_SQL, MODELS_SQL):
        conn.exec_driver_sql(sql)


def downgrade() -> None:
    """Refunded payments go back to refund_pending; who refunded them and when is lost."""
    conn = op.get_bind()
    conn.exec_driver_sql("""
DROP INDEX model_versions_uq1;
ALTER TABLE model_versions DROP COLUMN created_at, DROP COLUMN metrics;
DROP INDEX payments_uq0;
ALTER TABLE payments DROP CONSTRAINT payments_check1;
ALTER TABLE payments DROP CONSTRAINT payments_check;
UPDATE payments SET status = 'refund_pending' WHERE status = 'refunded';
ALTER TABLE payments DROP COLUMN refund_note, DROP COLUMN refunded_by, DROP COLUMN refunded_at;
ALTER TABLE payments ALTER COLUMN status DROP DEFAULT;
ALTER TYPE payment_status RENAME TO payment_status_old;
CREATE TYPE payment_status AS ENUM ('pending', 'succeeded', 'failed', 'refund_pending');
ALTER TABLE payments ALTER COLUMN status TYPE payment_status USING status::text::payment_status;
DROP TYPE payment_status_old;
ALTER TABLE payments ALTER COLUMN status SET DEFAULT 'pending';
ALTER TABLE payments ADD CHECK (status = 'pending' OR completed_at IS NOT NULL);
CREATE UNIQUE INDEX payments_uq0 ON payments (order_id)
  WHERE status IN ('succeeded', 'refund_pending');
ALTER TABLE products DROP COLUMN images, DROP COLUMN description, DROP COLUMN sku;
""")
