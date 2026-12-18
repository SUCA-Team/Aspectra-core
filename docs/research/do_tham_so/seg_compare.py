"""So sanh bo tach tu tren UIT-ViSFD. Can chay seg_vncore.py truoc (tao vncore_seg.json).
Do: (1) do dai sau tach tu VnCoreNLP va ti le phu cua max_seq_length; (2) muc trung khop PyVi, underthesea voi VnCoreNLP tren Train."""
import json, sys, numpy as np, pandas as pd
from collections import Counter
from pyvi import ViTokenizer
from underthesea import word_tokenize
D = sys.argv[1] if len(sys.argv) > 1 else "data"
seg = json.load(open("vncore_seg.json"))
out = {}
nv = np.array([len(x) for s in ["Train", "Dev", "Test"] for x in seg[s]])
nsyl = np.array([len(str(c).split()) for s in ["Train", "Dev", "Test"] for c in pd.read_csv(f"{D}/{s}.csv").comment])
out["vncore_ratio_total"] = round(nv.sum() / nsyl.sum(), 3)
out["vncore_pct"] = np.percentile(nv, [50, 75, 90, 95, 99]).round(1).tolist()
out["coverage"] = {f"{f}@{L}": round(float(((nv * f + 2) <= L).mean() * 100), 2) for f in [1.25, 1.35] for L in [128, 160, 192, 256]}
tr = [" ".join(str(c).split()) for c in pd.read_csv(f"{D}/Train.csv").comment]
V = seg["Train"]
def comp(t): return Counter(w.lower().replace(" ", "_") for w in t if (" " in w or "_" in w))
def agree(A, B):
    same = tp = fn = 0
    for a, b in zip(A, B):
        ca, cb = comp(a), comp(b); i = sum((ca & cb).values()); tp += i; fn += sum(ca.values()) - i
        same += [w.lower().replace(" ", "_") for w in a] == [w.lower().replace(" ", "_") for w in b]
    return dict(identical_pct=round(100 * same / len(A), 1), vncore_compound_recall_pct=round(100 * tp / (tp + fn), 1))
out["pyvi_vs_vncore"] = agree(V, [ViTokenizer.tokenize(c).split() for c in tr])
out["underthesea_vs_vncore"] = agree(V, [word_tokenize(c) for c in tr])
json.dump(out, open("seg_compare.json", "w"), ensure_ascii=False, indent=1); print(json.dumps(out, ensure_ascii=False, indent=1))
