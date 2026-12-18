"""Dùng chung cho hai thí nghiệm 7.3.2 và 7.3.4: đọc UIT-ViSFD, tách nhãn."""
import csv, re
from pathlib import Path

ASPECTS = (  # thứ tự hiển thị như hệ thống (backend/app/batch/reference_data.py)
    ("PERFORMANCE", "Hiệu năng"), ("BATTERY", "Pin"), ("CAMERA", "Camera"),
    ("SCREEN", "Màn hình"), ("PRICE", "Giá cả"), ("DESIGN", "Thiết kế"),
    ("FEATURES", "Tính năng"), ("SER&ACC", "Dịch vụ và Phụ kiện"),
    ("STORAGE", "Lưu trữ"), ("GENERAL", "Đánh giá chung"),
)
CODES = [c for c, _ in ASPECTS]
NAME = dict(ASPECTS)
POL = {"Positive": "pos", "Negative": "neg", "Neutral": "neu"}
_LABEL = re.compile(r"\{([A-Z&]+)#(Positive|Negative|Neutral)\}")

def labels(s):
    """chuỗi nhãn -> {aspect: 'pos'|'neg'|'neu'} (bỏ OTHERS)."""
    return {a: POL[p] for a, p in _LABEL.findall(s)}

def read_visfd(visfd_dir, splits=("Train", "Dev", "Test")):
    rows = []
    for sp in splits:
        with open(Path(visfd_dir) / f"{sp}.csv", encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                rows.append({"split": sp, "index": r["index"], "comment": r["comment"],
                             "star": int(r["n_star"]), "lab": labels(r["label"])})
    return rows

def global_rates_from_train(visfd_dir):
    """P_global như hệ thống: lượt khen / lượt nhắc của khía cạnh trên Train."""
    m = {c: 0 for c in CODES}; p = {c: 0 for c in CODES}
    for r in read_visfd(visfd_dir, ("Train",)):
        for a, pol in r["lab"].items():
            m[a] += 1; p[a] += pol == "pos"
    return {a: p[a] / m[a] for a in CODES}
