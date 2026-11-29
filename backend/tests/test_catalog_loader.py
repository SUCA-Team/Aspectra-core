"""CatalogLoader (Hình 5.12 pha 1) and reference data (aspects, aspect_priors, stub model)."""

import csv
import json
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.batch.catalog_loader import CatalogError, CatalogLoader, _posted_at
from app.batch.reference_data import seed_reference
from app.models import Aspect, AspectPrior, Brand, ModelVersion, Product, Review
from app.models.enums import ModelStatus, ReviewSource

pytestmark = pytest.mark.anyio

REPO = Path(__file__).resolve().parents[2]
REAL_CATALOG = REPO / "docs" / "research" / "nhom_b"
REAL_VISFD = REPO / "data" / "raw" / "visfd"

PRODUCT_HEADER = [
    "product_key",
    "brand",
    "name",
    "price",
    "data_group",
    "tier",
    "review_weight",
    "stock",
    "image_url",
    "specs",
]


def _write(path: Path, header: list[str], rows: list[list]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


@pytest.fixture
def sample(tmp_path: Path) -> tuple[Path, Path]:
    cat, visfd = tmp_path / "catalog", tmp_path / "visfd"
    cat.mkdir()
    visfd.mkdir()
    specs = json.dumps({"chip": "Exynos 9610"})
    _write(
        cat / "products_groupA.csv",
        PRODUCT_HEADER,
        [
            ["A01", "Samsung", "Samsung Galaxy A50", 6990000, "A", "", "", 30, "", specs],
            ["A02", "Samsung", "Bad Price", 0, "A", "", "", 30, "", specs],
        ],
    )
    _write(
        cat / "products_groupB.csv",
        PRODUCT_HEADER,
        [
            ["B01", "Novaa", "Novaa Pulse 5", 4490000, "B", "pho_bien", 25, 50, "", specs],
            ["B02", "Novaa", "Bad Specs", 4490000, "B", "it", 1, 10, "", "[1, 2]"],
        ],
    )
    visfd_header = ["index", "comment", "n_star", "date_time", "label"]
    _write(
        visfd / "Train.csv",
        visfd_header,
        [
            [0, "pin trâu", 5, "9/7/2020", "{BATTERY#Positive};"],
            [1, "máy lag", 2, "2 tuần trước", "{PERFORMANCE#Negative};"],
            [2, "   ", 3, "", "{OTHERS};"],
            [3, "quá tệ", 6, "", "{GENERAL#Negative};"],
            [4, "tạm được", 3, "", "{GENERAL#Neutral};"],
        ],
    )
    _write(visfd / "Dev.csv", visfd_header, [[0, "camera đẹp", 4, "", "{CAMERA#Positive};"]])
    _write(visfd / "Test.csv", visfd_header, [])
    _write(
        cat / "review_assignment.csv",
        ["source_ref", "product_key", "data_group"],
        [
            ["train:0", "A01", "A"],  # ok
            ["dev:0", "B01", "B"],  # ok
            ["train:0", "A01", "A"],  # duplicate in file
            ["train:1", "B02", "B"],  # product rejected (bad specs)
            ["train:2", "B01", "B"],  # empty comment
            ["train:3", "B01", "B"],  # star 6
            ["train:4", "A01", "B"],  # group mismatch
            ["test:99", "B01", "B"],  # not in UIT-ViSFD
        ],
    )
    return cat, visfd


async def test_loads_valid_rows_and_reports_each_rejection(db, sample):
    cat, visfd = sample
    report = await CatalogLoader(db).run(cat, visfd)

    assert report.brands_created == 2 and report.products_created == 2
    assert report.reviews_inserted == 2
    reasons = sorted((r.file, r.key, r.reason) for r in report.rejected)
    assert reasons == sorted(
        [
            ("products_groupA.csv", "A02", "price must be > 0"),
            ("products_groupB.csv", "B02", "specs must be a JSON object"),
            ("review_assignment.csv", "train:0", "duplicate source_ref in assignment file"),
            ("review_assignment.csv", "train:1", "unknown or rejected product_key"),
            ("review_assignment.csv", "train:2", "empty comment"),
            ("review_assignment.csv", "train:3", "n_star outside 1..5"),
            ("review_assignment.csv", "train:4", "data_group differs from the product's group"),
            ("review_assignment.csv", "test:99", "source_ref not found in UIT-ViSFD"),
        ]
    )

    review = await db.scalar(select(Review).where(Review.source_ref == "train:0"))
    assert review.source is ReviewSource.VISFD and review.star == 5
    assert review.posted_at == date(2020, 7, 9) and review.order_item_id is None
    product = await db.scalar(select(Product).where(Product.name == "Samsung Galaxy A50"))
    assert product.price == 6990000 and product.specs == {"chip": "Exynos 9610"}
    assert product.image_url is None and product.data_group == "A"


async def test_rerun_is_safe_and_keeps_stock(db, sample):
    cat, visfd = sample
    await CatalogLoader(db).run(cat, visfd)
    product = await db.scalar(select(Product).where(Product.name == "Novaa Pulse 5"))
    product.stock = 7  # changed later through orders / B8
    await db.commit()

    report = await CatalogLoader(db).run(cat, visfd)
    assert report.products_created == 0 and report.products_updated == 2
    assert report.reviews_inserted == 0
    assert sum(r.reason == "source_ref already in database" for r in report.rejected) == 2
    await db.refresh(product)
    assert product.stock == 7
    assert await db.scalar(select(func.count()).select_from(Review)) == 2


async def test_missing_required_column_fails_whole_load(db, sample):
    cat, visfd = sample
    _write(cat / "products_groupB.csv", ["product_key", "brand", "name"], [["B01", "X", "Y"]])
    with pytest.raises(CatalogError, match="missing columns"):
        await CatalogLoader(db).run(cat, visfd)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("9/7/2020", date(2020, 7, 9)),
        ("31/12/2019", date(2019, 12, 31)),
        ("2 tuần trước", None),
        ("31/2/2020", None),
        ("", None),
    ],
)
def test_posted_at(raw, expected):
    assert _posted_at(raw) == expected


real_data = pytest.mark.skipif(
    not (REAL_VISFD / "Train.csv").exists(), reason="UIT-ViSFD not in data/raw/visfd"
)


@real_data
async def test_seed_reference_on_real_train(db):
    result = await seed_reference(db, REAL_VISFD)
    assert result["stub_model_created"] is True
    assert await db.scalar(select(func.count()).select_from(Aspect)) == 10
    battery = await db.get(AspectPrior, "BATTERY")
    assert round(battery.p_global, 4) == 0.5624 and battery.c_value == 8  # DACN_03 mục 9
    performance = await db.get(AspectPrior, "PERFORMANCE")
    assert round(performance.p_global_neg, 3) == 0.361  # Bảng 5.48: A50, 0 lượt nhắc -> 36,1%
    model = await db.scalar(select(ModelVersion))
    assert model.status is ModelStatus.ACTIVE and model.tau == pytest.approx(0.80)

    again = await seed_reference(db, REAL_VISFD)  # idempotent
    assert again["stub_model_created"] is False
    assert await db.scalar(select(func.count()).select_from(ModelVersion)) == 1


@real_data
async def test_real_catalog_counts_match_dacn03(db):
    report = await CatalogLoader(db).run(REAL_CATALOG, REAL_VISFD)
    assert report.rejected == []
    assert await db.scalar(select(func.count()).select_from(Brand)) == 10
    assert await db.scalar(select(func.count()).select_from(Product)) == 30
    counts = dict(
        (
            await db.execute(
                select(Product.data_group, func.count(Review.id))
                .join(Review, Review.product_id == Product.id)
                .group_by(Product.data_group)
            )
        ).all()
    )
    assert counts == {"A": 298, "B": 8514}  # DACN_03 mục 28
