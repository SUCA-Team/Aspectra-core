"""Reference data loaded once at setup: aspects, aspect_priors (DR-07), first model version.

- aspects: 10 UIT-ViSFD aspects; Vietnamese names and display order as listed in the report
  (section 1, "Mười khía cạnh phân tích"). Display order is independent of the model's
  label-vector order (aspectra_ml.aspects).
- aspect_priors: P_global = positive mentions / all mentions of the aspect in Train
  (report 5.3.6; Pin = 56,24%), p_global_neg = negative mentions / all mentions (Bảng 5.48:
  Hiệu năng 36,1%), C = 8 (DACN_03 mục 9, 28).
- model_versions: until the real model folder arrives, one active "stub" row so batch runs
  and admin screens work; the PhoBERT version is added and approved through UC22 later.
"""

import csv
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Aspect, AspectPrior, ModelVersion
from app.models.enums import ModelStatus

# (code, name_vi), in display order.
ASPECTS: tuple[tuple[str, str], ...] = (
    ("PERFORMANCE", "Hiệu năng"),
    ("BATTERY", "Pin"),
    ("CAMERA", "Camera"),
    ("SCREEN", "Màn hình"),
    ("PRICE", "Giá cả"),
    ("DESIGN", "Thiết kế"),
    ("FEATURES", "Tính năng"),
    ("SER&ACC", "Dịch vụ và Phụ kiện"),
    ("STORAGE", "Lưu trữ"),
    ("GENERAL", "Đánh giá chung"),
)
SMOOTHING_C = 8.0

STUB_MODEL = {
    "name": "stub-keyword-v1",
    "encoder": "keyword-stub",
    "artifact_path": "builtin:stub",
    "temperature": 1.0,
    "tau": 0.80,
    "others_threshold": 0.39,
}

_LABEL = re.compile(r"\{([A-Z&]+)#(Positive|Negative|Neutral)\}")


def global_rates_from_train(train_csv: Path) -> dict[str, tuple[float, float]]:
    """aspect -> (positive rate, negative rate) over all mentions in Train."""
    mentions: Counter[str] = Counter()
    positive: Counter[str] = Counter()
    negative: Counter[str] = Counter()
    with train_csv.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            for aspect, pol in _LABEL.findall(row["label"]):
                mentions[aspect] += 1
                positive[aspect] += pol == "Positive"
                negative[aspect] += pol == "Negative"
    codes = {code for code, _ in ASPECTS}
    missing = codes - set(mentions)
    if missing:
        raise ValueError(f"Train has no labels for {sorted(missing)}")
    return {a: (positive[a] / mentions[a], negative[a] / mentions[a]) for a in codes}


async def seed_reference(db: AsyncSession, visfd_dir: Path) -> dict[str, object]:
    for order, (code, name_vi) in enumerate(ASPECTS, start=1):
        stmt = insert(Aspect).values(code=code, name_vi=name_vi, sort_order=order)
        await db.execute(
            stmt.on_conflict_do_update(
                index_elements=[Aspect.code],
                set_={"name_vi": stmt.excluded.name_vi, "sort_order": stmt.excluded.sort_order},
            )
        )

    rates = global_rates_from_train(visfd_dir / "Train.csv")
    for code, (p_pos, p_neg) in rates.items():
        stmt = insert(AspectPrior).values(
            aspect_code=code, p_global=p_pos, p_global_neg=p_neg, c_value=SMOOTHING_C
        )
        await db.execute(
            stmt.on_conflict_do_update(
                index_elements=[AspectPrior.aspect_code],
                set_={
                    "p_global": stmt.excluded.p_global,
                    "p_global_neg": stmt.excluded.p_global_neg,
                    "c_value": stmt.excluded.c_value,
                    "updated_at": datetime.now(UTC),
                },
            )
        )

    created_stub = False
    if await db.scalar(select(ModelVersion.id).limit(1)) is None:
        db.add(ModelVersion(**STUB_MODEL, status=ModelStatus.ACTIVE, approved_at=datetime.now(UTC)))
        created_stub = True

    await db.commit()
    return {"aspects": len(ASPECTS), "rates": rates, "stub_model_created": created_stub}
