"""Thí nghiệm 7.3.2 - Lượng thông tin bị che giấu bởi số sao (VĐ-1).
Dữ liệu: toàn bộ 11.122 bình luận UIT-ViSFD (Train + Dev + Test), nhãn gốc do người gán.
Chạy: python tn_so_sao.py <thư mục visfd> <thư mục kết quả>
"""
import json, math, sys
from collections import Counter, defaultdict
from pathlib import Path
from docs.research.thi_nghiem.common import CODES, NAME, read_visfd

visfd, out = Path(sys.argv[1]), Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
rows = read_visfd(visfd)
STARS = [1, 2, 3, 4, 5]

def H(counter):
    n = sum(counter.values())
    return -sum(v / n * math.log2(v / n) for v in counter.values() if v)

# ---- 1. Theo mức sao
by_star = defaultdict(list)
for r in rows: by_star[r["star"]].append(r)
tab = []
for s in STARS:
    R = by_star[s]; n = len(R)
    has_pos = sum(any(v == "pos" for v in r["lab"].values()) for r in R)
    has_neg = sum(any(v == "neg" for v in r["lab"].values()) for r in R)
    mixed = sum(any(v == "pos" for v in r["lab"].values()) and any(v == "neg" for v in r["lab"].values()) for r in R)
    prof = Counter(tuple(sorted(r["lab"].items())) for r in R)
    tab.append(dict(star=s, n=n, share=n / len(rows), has_pos=has_pos / n, has_neg=has_neg / n,
                    mixed=mixed / n, n_profiles=len(prof),
                    top_profile_share=prof.most_common(1)[0][1] / n,
                    mean_aspects=sum(len(r["lab"]) for r in R) / n))

# ---- 2. Mức độ số sao giải thích cực cảm xúc của từng khía cạnh (trên các lượt nhắc)
#   U = I(sao; cực) / H(cực): tỉ lệ bất định về cực được số sao giải thích (0 = không, 1 = hoàn toàn).
#   acc_star: đoán cực của khía cạnh chỉ từ số sao (cực phổ biến nhất ở mỗi mức sao);
#   acc_base: luôn đoán cực phổ biến nhất của khía cạnh.
asp = []
heat = {}
for a in CODES:
    pairs = [(r["star"], r["lab"][a]) for r in rows if a in r["lab"]]
    pol = Counter(p for _, p in pairs); joint = Counter(pairs); st = Counter(s for s, _ in pairs)
    Hp = H(pol); Hp_s = sum(st[s] / len(pairs) * H(Counter({p: joint[(s, p)] for p in pol})) for s in st)
    best = {s: max(pol, key=lambda p: joint[(s, p)]) for s in st}
    acc_star = sum(best[s] == p for s, p in pairs) / len(pairs)
    acc_base = pol.most_common(1)[0][1] / len(pairs)
    asp.append(dict(aspect=a, name=NAME[a], mentions=len(pairs), pos=pol["pos"] / len(pairs),
                    neg=pol["neg"] / len(pairs), neu=pol["neu"] / len(pairs),
                    U=(Hp - Hp_s) / Hp, acc_star=acc_star, acc_base=acc_base))
    heat[a] = {s: (joint[(s, "neg")] / st[s] if st[s] else None, st[s]) for s in STARS}

# ---- 3. Mức bình luận: 4-5 sao có chê, 1-2 sao có khen
hi = [r for r in rows if r["star"] >= 4]; lo = [r for r in rows if r["star"] <= 2]
summary = dict(
    n=len(rows),
    hi_n=len(hi), hi_neg=sum(any(v == "neg" for v in r["lab"].values()) for r in hi) / len(hi),
    lo_n=len(lo), lo_pos=sum(any(v == "pos" for v in r["lab"].values()) for r in lo) / len(lo),
    n_profiles=len(Counter(tuple(sorted(r["lab"].items())) for r in rows)),
    five_neg_aspects=Counter(a for r in by_star[5] for a, v in r["lab"].items() if v == "neg").most_common(5),
)

# ---- 4. Ví dụ: hai bình luận 4 sao, độ dài vừa phải, hồ sơ trái ngược ở Pin và Camera
ex = []
for want in (("pos", "neg"), ("neg", "pos")):
    c = [r for r in by_star[4] if r["lab"].get("BATTERY") == want[0] and r["lab"].get("CAMERA") == want[1]
         and 40 <= len(r["comment"]) <= 160]
    c.sort(key=lambda r: (r["split"], int(r["index"])))
    if c: ex.append({k: c[0][k] for k in ("split", "index", "star", "comment", "lab")})

json.dump(dict(by_star=tab, by_aspect=asp, summary=summary, examples=ex,
               heat={a: {str(s): v for s, v in d.items()} for a, d in heat.items()}),
          open(out / "tn_so_sao.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)

# ---- Hình: tỉ lệ chê trên lượt nhắc theo mức sao và khía cạnh
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
plt.rcParams["font.family"] = "DejaVu Serif"
M = [[heat[a][s][0] * 100 if heat[a][s][0] is not None else float("nan") for s in STARS] for a in CODES]
fig, ax = plt.subplots(figsize=(6.4, 5.2), dpi=200)
im = ax.imshow(M, cmap="Reds", vmin=0, vmax=100, aspect="auto")
ax.set_xticks(range(5), [f"{s} sao" for s in STARS]); ax.set_yticks(range(len(CODES)), [NAME[a] for a in CODES])
for i, a in enumerate(CODES):
    for j, s in enumerate(STARS):
        v, n = heat[a][s]
        if v is not None:
            ax.text(j, i, f"{v*100:.0f}".replace(".", ","), ha="center", va="center", fontsize=8,
                    color="white" if v > 0.6 else "black")
cb = fig.colorbar(im, ax=ax, fraction=0.04); cb.set_label("Tỉ lệ chê trên số lượt nhắc (%)")
ax.set_xlabel("Số sao của bình luận")
fig.tight_layout(); fig.savefig(out / "Hinh_ti_le_che_theo_sao.png")
print(json.dumps(dict(by_star=tab, summary=summary), ensure_ascii=False, indent=1))
for x in asp: print(x)
for e in ex: print(e)
