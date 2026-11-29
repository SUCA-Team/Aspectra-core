"""IQR per data_group on the real seed data with the original UIT-ViSFD labels (Bảng 5.48,
decision 30/11/2026): Nhóm A has no "chê bất thường"; Hiệu năng flags only A08 (iPhone 7 Plus)
as "tốt bất thường". Pooling A with B would flag Nhóm A machines at GENERAL."""

import csv
import re
from pathlib import Path

import pytest
from aspectra_ml import AspectPrediction, Prediction
from sqlalchemy import select

from app.batch.catalog_loader import CatalogLoader
from app.batch.reference_data import seed_reference
from app.core.config import get_settings
from app.models import AspectPrior, Product, ProductAspectSummary
from app.models.enums import AnomalyFlag
from app.services.runs import RunService
from app.services.scoring import iqr_flags, smoothed

pytestmark = pytest.mark.anyio

REPO = Path(__file__).resolve().parents[2]
CATALOG = REPO / "docs" / "research" / "nhom_b"
VISFD = REPO / "data" / "raw" / "visfd"
_LABEL = re.compile(r"\{([A-Z&]+)#(Positive|Negative|Neutral)\}")


class GoldLabelPredictor:
    """Returns the original human labels of UIT-ViSFD (the basis of Bảng 5.48)."""

    def __init__(self) -> None:
        self.labels: dict[str, list[tuple[str, str]]] = {}
        for split in ("Train", "Dev", "Test"):
            with (VISFD / f"{split}.csv").open(encoding="utf-8", newline="") as f:
                for row in csv.DictReader(f):
                    self.labels.setdefault(row["comment"].strip(), _LABEL.findall(row["label"]))

    def predict(self, texts):
        return [
            Prediction(
                aspects={
                    a: AspectPrediction(pol.lower(), 1.0, False)
                    for a, pol in self.labels.get(t, [])
                },
                words=tuple(t.lower().split()),
            )
            for t in texts
        ]


@pytest.mark.skipif(not (VISFD / "Train.csv").exists(), reason="UIT-ViSFD not in data/raw/visfd")
async def test_group_a_flags_match_table_5_48(db, make_runner):
    await seed_reference(db, VISFD)
    report = await CatalogLoader(db).run(CATALOG, VISFD)
    assert report.rejected == []
    run = await RunService(db, get_settings()).create_run("new", None)
    await make_runner(GoldLabelPredictor(), batch_group_size=500).run(run.id)

    products = {p.id: p for p in (await db.scalars(select(Product))).all()}
    rows = (
        await db.scalars(select(ProductAspectSummary).where(ProductAspectSummary.run_id == run.id))
    ).all()
    flagged_a = {
        (products[r.product_id].name, r.aspect_code, r.anomaly)
        for r in rows
        if products[r.product_id].data_group == "A" and r.anomaly is not AnomalyFlag.NONE
    }
    perf = {f for f in flagged_a if f[1] == "PERFORMANCE"}
    assert perf == {("iPhone 7 Plus", "PERFORMANCE", AnomalyFlag.LOW_NEGATIVE)}  # A08
    assert not {f for f in flagged_a if f[1] == "GENERAL"}
    assert not {f for f in flagged_a if f[2] is AnomalyFlag.HIGH_NEGATIVE}  # Bảng 5.48

    # Why not pooled: one fence over A and B flags Nhóm A machines at GENERAL.
    prior = await db.get(AspectPrior, "GENERAL")
    general = [r for r in rows if r.aspect_code == "GENERAL"]
    neg = {
        r.product_id: smoothed(r.n_neg, r.n_total, prior.p_global_neg, prior.c_value)
        for r in general
    }
    pooled = iqr_flags(neg, {r.product_id: r.n_total for r in general}, prior.c_value)
    pooled_a = sorted(
        (products[pid].name, flag.value)
        for pid, flag in pooled.items()
        if flag is not AnomalyFlag.NONE and products[pid].data_group == "A"
    )
    print("pooled GENERAL flags in Nhóm A:", pooled_a)
    assert pooled_a
