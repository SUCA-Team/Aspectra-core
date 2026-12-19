"""GP-1 theo đúng thiết kế (Bảng 5.27, công thức 5.1) và đo độ trễ CPU của GP-1, GP-2 trên cùng một máy.

Việc script làm:
  1. Tiền xử lý Train/Dev/Test bằng Preprocessor.process của aspectra_ml (chuẩn hóa, teencode v1 43 mục,
     VnCoreNLP chạy trong tiến trình), một lần có và một lần không thay teencode.
  2. GP-1: TF-IDF (từ đơn và cặp từ, min_df = 2, học trên Train) + 11 bộ hồi quy logistic, trọng số lớp
     nghịch đảo tần suất chặn trần 10 như GP-2; thử C trong (0,1; 1; 10) x có/không teencode, chọn theo
     macro F1 cảm xúc 30 cặp trên Dev, rồi chạy Test một lần.
  3. Chỉ số Test của GP-1 (cùng định nghĩa mục 2.1.2), P/R/F1/Acc từng khía cạnh, hai tập con teencode.
  4. Bootstrap ghép cặp GP-2 trừ GP-1 (1.000 mẫu, hạt giống 42) nếu có --gp2-npz.
  5. Độ trễ: 30 câu Dev khởi động, đo 200 câu Dev kế tiếp, mỗi lần một câu, tính từ văn bản thô đến
     nhãn (tiền xử lý + VnCoreNLP + mô hình). GP-2 đo qua PhoBertPredictor nếu có --phobert-dir.
  6. Nếu có --phobert-dir: đếm bình luận Test dài hơn max_seq_length token (TH-10).

Chạy (từ thư mục ml/ của Aspectra-core, máy dùng để báo cáo, không chạy việc nặng khác cùng lúc):
  uv run --extra phobert --with scikit-learn --with pandas python ../docs/research/thi_nghiem/gp1_va_do_tre.py \
      --data ../data/raw/visfd --gp2-npz GP2_test_42.npz --phobert-dir ../models/phobert-base-v2-s42 --out ket_qua_gp1

Kết quả: <out>/ket_qua_gp1.json (gửi Claude) và <out>/GP1_test.npz (dự đoán Test của GP-1).
"""

import argparse
import json
import os
import platform
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

from aspectra_ml.preprocess.preprocessor import Preprocessor
from aspectra_ml.preprocess.segmenter import WordSegmenter
from aspectra_ml.preprocess.teencode import TeencodeDictionary

ASPECTS = ["BATTERY", "CAMERA", "DESIGN", "FEATURES", "GENERAL", "PERFORMANCE", "PRICE", "SCREEN",
           "SER&ACC", "STORAGE"]
POLARITY = {"Positive": 1, "Negative": 2, "Neutral": 3}
CAP = 10.0
SEED = 42


def parse_label(s: str) -> np.ndarray:
    y = np.zeros(11, int)
    for aspect, pol in re.findall(r"\{([^#}]+)#?([A-Za-z]*)\}", s):
        if aspect == "OTHERS":
            y[10] = 1
        else:
            y[ASPECTS.index(aspect)] = POLARITY[pol]
    return y


def f1(tp, fp, fn):
    return 0.0 if tp == 0 else 2 * tp / (2 * tp + fp + fn)


def metrics(g: np.ndarray, p: np.ndarray) -> dict:
    """Mục 2.1.2: F1 khía cạnh (10 và 11 nhãn), macro F1 cảm xúc 30 cặp, F1 có điều kiện (2.4)."""
    asp, sen, per = [], [], {}
    for a in range(10):
        gp, pp = g[:, a] > 0, p[:, a] > 0
        tp, fp, fn = int((gp & pp).sum()), int((~gp & pp).sum()), int((gp & ~pp).sum())
        asp.append(f1(tp, fp, fn))
        per[ASPECTS[a]] = {"n": int(gp.sum()), "P": 100 * tp / max(tp + fp, 1), "R": 100 * tp / max(tp + fn, 1),
                           "F1": 100 * asp[-1], "Acc": 100 * float((g[:, a] == p[:, a]).mean())}
        for c in (1, 2, 3):
            gc, pc = g[:, a] == c, p[:, a] == c
            sen.append(f1(int((gc & pc).sum()), int((~gc & pc).sum()), int((gc & ~pc).sum())))
    go, po = g[:, 10] > 0, p[:, 10] > 0
    oth = f1(int((go & po).sum()), int((~go & po).sum()), int((go & ~po).sum()))
    tp_o, fp_o, fn_o = int((go & po).sum()), int((~go & po).sum()), int((go & ~po).sum())
    per["OTHERS"] = {"n": int(go.sum()), "P": 100 * tp_o / max(tp_o + fp_o, 1), "R": 100 * tp_o / max(tp_o + fn_o, 1),
                     "F1": 100 * oth, "Acc": 100 * float((go == po).mean())}
    present = g[:, :10] > 0
    gs, ps = g[:, :10][present], p[:, :10][present]
    cond = np.mean([f1(int(((gs == c) & (ps == c)).sum()), int(((gs != c) & (ps == c)).sum()),
                       int(((gs == c) & (ps != c)).sum())) for c in (1, 2, 3)])
    return {"f1_aspect10": 100 * np.mean(asp), "f1_aspect11": 100 * (sum(asp) + oth) / 11,
            "f1_sent30": 100 * np.mean(sen), "f1_cond": 100 * cond, "f1_others": 100 * oth,
            "exact10": 100 * float((g[:, :10] == p[:, :10]).all(1).mean()), "per_aspect": per}


def class_weight(y: np.ndarray) -> dict:
    """Công thức (5.1), chặn trần 10 như GP-2."""
    classes, counts = np.unique(y, return_counts=True)
    return {int(c): min(len(y) / (len(classes) * n), CAP) for c, n in zip(classes, counts)}


class GP1:
    def __init__(self, C: float):
        self.C = C

    def fit(self, docs, Y):
        self.vec = TfidfVectorizer(ngram_range=(1, 2), min_df=2, token_pattern=r"\S+")
        X = self.vec.fit_transform(docs)
        self.clfs = [LogisticRegression(C=self.C, class_weight=class_weight(Y[:, j]), max_iter=3000).fit(X, Y[:, j])
                     for j in range(11)]
        return self

    def predict(self, docs) -> np.ndarray:
        X = self.vec.transform(docs)
        return np.stack([c.predict(X) for c in self.clfs], 1)


def latency(fn, texts) -> dict:
    for t in texts[:30]:
        fn(t)
    ms = []
    for t in texts[30:230]:
        t0 = time.perf_counter()
        fn(t)
        ms.append(1000 * (time.perf_counter() - t0))
    ms = np.array(ms)
    return {"n": len(ms), "mean": float(ms.mean()), "sd": float(ms.std(ddof=1)), "p50": float(np.percentile(ms, 50)),
            "p95": float(np.percentile(ms, 95)), "max": float(ms.max())}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--gp2-npz", type=Path)
    ap.add_argument("--phobert-dir", type=Path)
    ap.add_argument("--out", type=Path, default=Path("ket_qua_gp1"))
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)

    raw = {s: pd.read_csv(a.data / f"{s}.csv") for s in ("Train", "Dev", "Test")}
    Y = {s: np.stack([parse_label(x) for x in df["label"]]) for s, df in raw.items()}
    seg = WordSegmenter()
    teen = TeencodeDictionary.packaged("v1")
    pre = {True: Preprocessor(seg, teen), False: Preprocessor(seg, TeencodeDictionary({"\x00": "\x00"}, "none"))}
    docs = {tc: {s: [pre[tc].process(t) for t in df["comment"]] for s, df in raw.items()} for tc in (True, False)}

    grid = []
    for tc in (True, False):
        for C in (0.1, 1.0, 10.0):
            m = GP1(C).fit(docs[tc]["Train"], Y["Train"])
            d = metrics(Y["Dev"], m.predict(docs[tc]["Dev"]))
            grid.append({"C": C, "teencode": tc, "dev_f1_sent30": d["f1_sent30"], "dev_f1_aspect10": d["f1_aspect10"]})
            print(grid[-1], flush=True)
    best = max(grid, key=lambda r: r["dev_f1_sent30"])
    tc, C = best["teencode"], best["C"]
    t0 = time.perf_counter()
    model = GP1(C).fit(docs[tc]["Train"], Y["Train"])
    fit_s = time.perf_counter() - t0
    pred = model.predict(docs[tc]["Test"])
    res = {"chosen": best, "dev_grid": grid, "fit_seconds_without_segmentation": fit_s,
           "test": metrics(Y["Test"], pred)}
    has_teen = np.array([d1 != d0 for d1, d0 in zip(docs[True]["Test"], docs[False]["Test"])])
    res["teencode_subsets"] = {k: {"n": int(m.sum()), **{x: v for x, v in metrics(Y["Test"][m], pred[m]).items()
                                                         if x != "per_aspect"}}
                               for k, m in (("co", has_teen), ("khong", ~has_teen))}
    np.savez(a.out / "GP1_test.npz", index=np.arange(len(pred)), gold=Y["Test"], pred=pred)

    if a.gp2_npz:
        z = np.load(a.gp2_npz)
        assert (z["gold"] == Y["Test"]).all(), "GP2 npz không cùng thứ tự Test"
        p2 = z["pred"]
        rng = np.random.default_rng(SEED)
        diffs = []
        for _ in range(1000):
            i = rng.integers(0, len(pred), len(pred))
            m1, m2 = metrics(Y["Test"][i], pred[i]), metrics(Y["Test"][i], p2[i])
            diffs.append((m2["f1_aspect10"] - m1["f1_aspect10"], m2["f1_sent30"] - m1["f1_sent30"]))
        diffs = np.array(diffs)
        res["bootstrap_gp2_minus_gp1"] = {k: {"mean": float(diffs[:, j].mean()),
                                              "ci95": [float(np.percentile(diffs[:, j], 2.5)),
                                                       float(np.percentile(diffs[:, j], 97.5))]}
                                          for j, k in enumerate(("f1_aspect10", "f1_sent30"))}

    dev_texts = list(raw["Dev"]["comment"])
    p = pre[tc]
    res["latency_gp1_ms"] = latency(lambda t: model.predict([p.process(t)]), dev_texts)
    if a.phobert_dir:
        import torch
        from aspectra_ml.phobert import PhoBertPredictor
        gp2 = PhoBertPredictor(a.phobert_dir, seg)
        res["latency_gp2_ms"] = latency(lambda t: gp2.predict([t]), dev_texts)
        res["torch_threads"] = torch.get_num_threads()
        res["torch_version"] = torch.__version__
        limit = gp2.params.max_seq_length
        lengths = [len(gp2.tokenizer(gp2.preprocessor.process(t))["input_ids"]) for t in raw["Test"]["comment"]]
        res["test_longer_than_max_tokens"] = {"max_seq_length": limit,
                                              "index": [i for i, n in enumerate(lengths) if n > limit]}

    cpu = platform.processor()
    try:
        cpu = next(l.split(":", 1)[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name"))
    except (OSError, StopIteration):
        pass
    res["env"] = {"cpu": cpu, "logical_cpus": os.cpu_count(), "python": platform.python_version(),
                  "sklearn": sklearn.__version__, "os": platform.platform()}
    (a.out / "ket_qua_gp1.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k not in ("dev_grid",)}, ensure_ascii=False, indent=1)[:4000])


if __name__ == "__main__":
    main()
