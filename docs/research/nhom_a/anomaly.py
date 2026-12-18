"""Phat hien bat thuong bang IQR: (1) trong du lieu dau vao, (2) giua cac dong may Nhom A.
Chay: python anomaly.py  -> in ket qua va ghi anomaly_result.json"""
import json, numpy as np, pandas as pd
from load import frame, ASP, parse

C = 8          # tham so lam min (muc 7.3.3)
MIN_N = 8      # nguong hien thi / dieu kien xet bat thuong

def fences(x):
    q1, q3 = np.percentile(x, [25, 75]); iqr = q3 - q1
    return q1, q3, iqr, q1 - 1.5 * iqr, q3 + 1.5 * iqr

df = frame(); tr = df[df.split == "Train"]; out = {}

# --- 1. Bat thuong trong du lieu ---
n = df.comment.astype(str).str.split().map(len)
q1, q3, iqr, lo, hi = fences(n)
out["do_dai"] = dict(Q1=q1, Q3=q3, IQR=iqr, rao_duoi=lo, rao_tren=hi,
                     so_bl_vuot_rao_tren=int((n > hi).sum()), ti_le=round(float((n > hi).mean()) * 100, 1),
                     so_bl_duoi_rao_duoi=int((n < lo).sum()))
pos = sum((df[a] == "Positive").astype(int) for a in ASP)
neg = sum((df[a] == "Negative").astype(int) for a in ASP)
out["sao_mau_thuan"] = dict(nam_sao_chi_che=int(((df.n_star == 5) & (neg > 0) & (pos == 0)).sum()),
                            mot_sao_chi_khen=int(((df.n_star == 1) & (pos > 0) & (neg == 0)).sum()))
d = pd.to_datetime(df.date_time, format="%d/%m/%Y", errors="coerce")
out["ngay"] = dict(tuyet_doi=int(d.notna().sum()), tong=len(df), ti_le=round(float(d.notna().mean()) * 100, 1),
                   tu=str(d.min().date()), den=str(d.max().date()), tuong_doi=int(d.isna().sum()))

# --- 2. Bat thuong giua cac dong may (Nhom A), diem CHE da lam min ---
g = pd.read_csv("groupA_final.csv"); lab = g.label.map(parse)
for a in ASP: g[a] = lab.map(lambda dd: dd.get(a, "none"))
res = {}
for a in ASP:
    Pn = (tr[a] == "Negative").sum() / (tr[a] != "none").sum()
    rows = []
    for m in sorted(g.model.unique()):
        gm = g[g.model == m]; k = int((gm[a] == "Negative").sum()); nn = int((gm[a] != "none").sum())
        rows.append(dict(model=m, n=nn, k=k, tho=(k / nn if nn else None), lam_min=(C * Pn + k) / (C + nn)))
    t = pd.DataFrame(rows)
    # cach SAI de doi chieu: ti le tho, khong nguong
    tt = t.dropna(subset=["tho"])
    _, _, _, lo_r, hi_r = fences(tt.tho.values) if len(tt) >= 4 else (0, 0, 0, -1, 2)
    # cach DUNG: diem lam min, chi xet dong may co >= MIN_N luot nhac
    e = t[t.n >= MIN_N]
    if len(e) >= 4:
        q1, q3, iqr, lo_s, hi_s = fences(e.lam_min.values)
        flags = {r.model: ("che_bat_thuong" if r.lam_min > hi_s else "tot_bat_thuong" if r.lam_min < lo_s else "")
                 for r in e.itertuples()}
    else:
        q1 = q3 = iqr = lo_s = hi_s = None; flags = {}
    res[a] = dict(P_global_che=round(float(Pn), 4), so_dong_may_du_dk=int(len(e)),
                  Q1=q1, Q3=q3, IQR=iqr, rao_duoi=lo_s, rao_tren=hi_s,
                  co_cach_dung={k: v for k, v in flags.items() if v},
                  co_cach_sai_tho={r.model: ("che" if r.tho > hi_r else "tot") for r in tt.itertuples() if r.tho > hi_r or r.tho < lo_r},
                  bang=t.round(4).to_dict("records"))
out["nhom_A"] = res
json.dump(out, open("anomaly_result.json", "w"), ensure_ascii=False, indent=1, default=float)
print(json.dumps({k: v for k, v in out.items() if k != "nhom_A"}, ensure_ascii=False, indent=1))
for a, r in res.items():
    print(a, "du dk:", r["so_dong_may_du_dk"], "| dung:", r["co_cach_dung"], "| sai (tho):", r["co_cach_sai_tho"])
