"""Thí nghiệm 7.3.4 - Xếp hạng theo khía cạnh so với số sao trung bình (VĐ-4).
Dữ liệu: 8 dòng máy Nhóm A, 298 bình luận đã rà soát (groupA_final.csv), nhãn gốc UIT-ViSFD.
Điểm làm mịn và điểm tổng hợp tính đúng như hệ thống (ScoringService, RecommendationService):
  smoothed = (n_khen + C*P_global) / (n_nhắc + C), C = 8, P_global lấy từ Train;
  điểm tổng hợp = trung bình điểm làm mịn của các khía cạnh được chọn;
  đủ dữ liệu khi mọi khía cạnh được chọn có từ 8 lượt nhắc; sản phẩm chưa đủ dữ liệu
  được chèn vào mỗi vị trí thứ 5 (recommend_explore_every = 5).
Chạy: python tn_xep_hang.py <thư mục visfd> <groupA_final.csv> <thư mục kết quả>
"""
import csv, json, sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path
from scipy.stats import kendalltau
from docs.research.thi_nghiem.common import NAME, global_rates_from_train, labels

visfd, groupA, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
C, MIN_N, EVERY = 8.0, 8, 5
P = global_rates_from_train(visfd)
SHORT = {"Samsung Galaxy A50": "A50", "Samsung Galaxy A50s": "A50s", "Samsung Galaxy A51": "A51",
         "Samsung Galaxy A70": "A70", "Samsung Galaxy A71": "A71", "Vsmart Joy 3": "Joy 3",
         "Xiaomi Redmi Note 9S": "Note 9S", "iPhone 7 Plus": "iPhone 7 Plus"}

stars = defaultdict(list); cnt = defaultdict(lambda: defaultdict(lambda: [0, 0]))
with open(groupA, encoding="utf-8", newline="") as f:
    for r in csv.DictReader(f):
        m = r["model"]; stars[m].append(int(r["n_star"]))
        for a, pol in labels(r["label"]).items():
            cnt[m][a][1] += 1; cnt[m][a][0] += pol == "pos"
models = sorted(stars)
avg = {m: sum(stars[m]) / len(stars[m]) for m in models}
star_rank = sorted(models, key=lambda m: (-avg[m], m))

def smoothed(m, a):
    k, n = cnt[m][a]; return (k + C * P[a]) / (n + C)

def ranking(sel):
    sc = {m: sum(smoothed(m, a) for a in sel) / len(sel) for m in models}
    ok = {m: all(cnt[m][a][1] >= MIN_N for a in sel) for m in models}
    pure = sorted(models, key=lambda m: (-sc[m], m))
    ready = [m for m in pure if ok[m]]; expl = [m for m in pure if not ok[m]]
    sysr = []
    while ready or expl:
        slot = len(sysr) + 1
        sysr.append(expl.pop(0) if expl and (not ready or slot % EVERY == 0) else ready.pop(0))
    return sc, ok, pure, sysr

def tau(order):
    pos = {m: i for i, m in enumerate(order)}
    return kendalltau([pos[m] for m in models], [star_rank.index(m) for m in models]).statistic

CRIT = ["GENERAL", "PERFORMANCE", "BATTERY", "FEATURES"]
sets = [(a,) for a in CRIT] + list(combinations(CRIT[1:], 2)) + [tuple(CRIT[1:]), tuple(CRIT)]
res = []
for sel in sets:
    sc, ok, pure, sysr = ranking(sel)
    # chỉ so trên các dòng máy đủ dữ liệu, để tách ảnh hưởng của dòng máy ít đánh giá
    full = [m for m in models if ok[m]]
    pos_s = {m: i for i, m in enumerate([x for x in star_rank if x in full])}
    pos_a = {m: i for i, m in enumerate([x for x in pure if x in full])}
    t_full = kendalltau([pos_a[m] for m in full], [pos_s[m] for m in full]).statistic if len(full) > 2 else None
    res.append(dict(
        criteria=[NAME[a] for a in sel], codes=list(sel),
        system_order=[SHORT[m] for m in sysr], pure_order=[SHORT[m] for m in pure],
        scores={SHORT[m]: round(sc[m], 4) for m in models},
        not_enough=[SHORT[m] for m in models if not ok[m]],
        tau_all=round(tau(pure), 3), tau_enough=None if t_full is None else round(t_full, 3),
        n_enough=len(full),
        top1_same=sysr[0] == star_rank[0], top3_overlap=len(set(sysr[:3]) & set(star_rank[:3]))))

table = [dict(model=SHORT[m], n=len(stars[m]), avg_star=round(avg[m], 3),
              **{a: cnt[m][a] for a in CRIT}) for m in star_rank]
json.dump(dict(C=C, P_global={a: P[a] for a in CRIT}, products=table,
               star_order=[SHORT[m] for m in star_rank], rankings=res),
          open(out / "tn_xep_hang.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
for t in table: print(t)
print("Thứ tự theo số sao:", [SHORT[m] for m in star_rank])
for r in res:
    print(r["criteria"], "| hệ thống:", r["system_order"], "| chưa đủ:", r["not_enough"],
          "| tau:", r["tau_all"], r["tau_enough"], r["n_enough"], "| top1 giống:", r["top1_same"], "| top3 chung:", r["top3_overlap"])
