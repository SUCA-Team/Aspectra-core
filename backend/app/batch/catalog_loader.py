"""CatalogLoader (report Hình 5.12 pha 1, DACN_07 mục 5b, 5e): runs once at setup.

Checks required columns and types, star 1..5, unique source_ref; upserts brands and products;
inserts reviews (source = visfd) per review_assignment.csv; returns a report with the number of
rows loaded and the rows rejected with their reason.

Inputs (docs/research/nhom_b): products_groupA.csv, products_groupB.csv, review_assignment.csv;
UIT-ViSFD Train/Dev/Test.csv. Columns tier/review_weight are generation-only and not stored.
Comments that mention real names are not in the assignment file and are never loaded.
"""

import csv
import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Brand, Product, Review
from app.models.enums import ReviewSource

PRODUCT_FILES = ("products_groupA.csv", "products_groupB.csv")
ASSIGNMENT_FILE = "review_assignment.csv"
SPLITS = ("Train", "Dev", "Test")

PRODUCT_COLUMNS = {
    "product_key",
    "brand",
    "name",
    "price",
    "data_group",
    "stock",
    "image_url",
    "specs",
}
ASSIGNMENT_COLUMNS = {"source_ref", "product_key", "data_group"}
VISFD_COLUMNS = {"index", "comment", "n_star", "date_time"}

_DATE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")


class CatalogError(ValueError):
    """The input as a whole is unusable (missing file or required column)."""


@dataclass(frozen=True)
class Rejected:
    file: str
    key: str
    reason: str


@dataclass
class LoadReport:
    brands_created: int = 0
    products_created: int = 0
    products_updated: int = 0
    reviews_inserted: int = 0
    rejected: list[Rejected] = field(default_factory=list)

    def reject(self, file: str, key: str, reason: str) -> None:
        self.rejected.append(Rejected(file, key, reason))

    def summary(self) -> str:
        lines = [
            f"brands created: {self.brands_created}",
            f"products created: {self.products_created}, updated: {self.products_updated}",
            f"reviews inserted: {self.reviews_inserted}",
            f"rows rejected: {len(self.rejected)}",
        ]
        by_reason: dict[str, int] = {}
        for r in self.rejected:
            by_reason[f"{r.file}: {r.reason}"] = by_reason.get(f"{r.file}: {r.reason}", 0) + 1
        lines += [f"  {n:>6}  {reason}" for reason, n in sorted(by_reason.items())]
        return "\n".join(lines)


def _read_csv(path: Path, required: set[str]) -> list[dict[str, str]]:
    if not path.exists():
        raise CatalogError(f"{path} not found")
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        missing = required - set(reader.fieldnames or ())
        if missing:
            raise CatalogError(f"{path.name}: missing columns {sorted(missing)}")
        return list(reader)


def _posted_at(value: str) -> date | None:
    """UIT-ViSFD dates are d/m/yyyy or relative text ("2 tuần trước"); keep only real dates."""
    m = _DATE.match(value.strip())
    if not m:
        return None
    try:
        return date(int(m[3]), int(m[2]), int(m[1]))
    except ValueError:
        return None


def _parse_product(row: dict[str, str]) -> dict | str:
    """Validated product fields, or the rejection reason."""
    try:
        price = int(row["price"])
        stock = int(row["stock"])
    except ValueError:
        return "price/stock is not an integer"
    if price <= 0:
        return "price must be > 0"
    if stock < 0:
        return "stock must be >= 0"
    if row["data_group"] not in ("A", "B"):
        return "data_group must be A or B"
    if not row["name"].strip() or not row["brand"].strip():
        return "name/brand is empty"
    try:
        specs = json.loads(row["specs"] or "{}")
    except json.JSONDecodeError:
        return "specs is not valid JSON"
    if not isinstance(specs, dict):
        return "specs must be a JSON object"
    return {
        "brand": row["brand"].strip(),
        "name": row["name"].strip(),
        "price": price,
        "stock": stock,
        "data_group": row["data_group"],
        "image_url": row["image_url"].strip() or None,
        "specs": specs,
    }


class CatalogLoader:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def run(self, catalog_dir: Path, visfd_dir: Path) -> LoadReport:
        report = LoadReport()
        products = await self.load_products([catalog_dir / f for f in PRODUCT_FILES], report)
        await self.load_reviews(catalog_dir / ASSIGNMENT_FILE, visfd_dir, products, report)
        await self.db.commit()
        return report

    async def load_products(
        self, paths: list[Path], report: LoadReport
    ) -> dict[str, tuple[int, str]]:
        """Upsert brands and products. Returns product_key -> (product id, data_group).

        Products are matched by sku (= product_key). On a re-run, descriptive fields are updated
        but stock is not: after setup, it only changes through orders and adjustments (B8).
        """
        brands = {b.name: b for b in (await self.db.scalars(select(Brand))).all()}
        existing = {p.sku: p for p in (await self.db.scalars(select(Product))).all()}
        result: dict[str, tuple[int, str]] = {}
        for path in paths:
            for row in _read_csv(path, PRODUCT_COLUMNS):
                key = row["product_key"].strip()
                parsed = _parse_product(row)
                if isinstance(parsed, str):
                    report.reject(path.name, key, parsed)
                    continue
                if not key or len(key) > 40:
                    report.reject(path.name, key, "product_key must have 1..40 characters")
                    continue
                if key in result:
                    report.reject(path.name, key, "duplicate product_key")
                    continue
                brand = brands.get(parsed["brand"])
                if brand is None:
                    brand = Brand(name=parsed["brand"])
                    self.db.add(brand)
                    await self.db.flush()
                    brands[brand.name] = brand
                    report.brands_created += 1
                product = existing.get(key)
                if product is None:
                    product = Product(
                        brand_id=brand.id,
                        sku=key,
                        name=parsed["name"],
                        price=parsed["price"],
                        stock=parsed["stock"],
                        data_group=parsed["data_group"],
                        image_url=parsed["image_url"],
                        specs=parsed["specs"],
                    )
                    self.db.add(product)
                    report.products_created += 1
                else:
                    product.brand_id = brand.id
                    product.name = parsed["name"]
                    product.price = parsed["price"]
                    product.data_group = parsed["data_group"]
                    product.image_url = parsed["image_url"]
                    product.specs = parsed["specs"]
                    report.products_updated += 1
                await self.db.flush()
                existing[product.sku] = product
                result[key] = (product.id, product.data_group)
        return result

    async def load_reviews(
        self,
        assignment_path: Path,
        visfd_dir: Path,
        products: dict[str, tuple[int, str]],
        report: LoadReport,
    ) -> None:
        raw: dict[str, dict[str, str]] = {}
        for split in SPLITS:
            for row in _read_csv(visfd_dir / f"{split}.csv", VISFD_COLUMNS):
                raw[f"{split.lower()}:{row['index']}"] = row

        already = set((await self.db.scalars(select(Review.source_ref))).all())
        seen: set[str] = set()
        rows: list[dict] = []
        name = assignment_path.name
        for a in _read_csv(assignment_path, ASSIGNMENT_COLUMNS):
            ref = a["source_ref"].strip()
            if ref in seen:
                report.reject(name, ref, "duplicate source_ref in assignment file")
                continue
            seen.add(ref)
            if ref in already:
                report.reject(name, ref, "source_ref already in database")
                continue
            source = raw.get(ref)
            if source is None:
                report.reject(name, ref, "source_ref not found in UIT-ViSFD")
                continue
            target = products.get(a["product_key"].strip())
            if target is None:
                report.reject(name, ref, "unknown or rejected product_key")
                continue
            product_id, group = target
            if a["data_group"].strip() != group:
                report.reject(name, ref, "data_group differs from the product's group")
                continue
            content = source["comment"].strip()
            if not content:
                report.reject(name, ref, "empty comment")
                continue
            try:
                star = int(source["n_star"])
            except ValueError:
                report.reject(name, ref, "n_star is not an integer")
                continue
            if not 1 <= star <= 5:
                report.reject(name, ref, "n_star outside 1..5")
                continue
            rows.append(
                {
                    "product_id": product_id,
                    "source": ReviewSource.VISFD,
                    "source_ref": ref,
                    "content": content,
                    "star": star,
                    "posted_at": _posted_at(source.get("date_time", "")),
                }
            )
        if rows:
            await self.db.execute(insert(Review), rows)
        report.reviews_inserted = len(rows)
