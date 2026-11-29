"""Thong ke ket qua gan Nhom B: so binh luan moi bac, o duoi nguong 8, ti le tu khoa so sanh.
Chay: python3 tools/thong_ke.py <thu muc Train/Dev/Test.csv>  (tu thu muc nhomb, sau assign_groupB.py)"""
import sys, re, pandas as pd, unicodedata
import os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from load import parse, ASP
d = sys.argv[1]
df = pd.concat([pd.read_csv(f"{d}/{s}.csv").assign(split=s) for s in ("Train","Dev","Test")], ignore_index=True)
df["ref"] = df.split.str.lower() + ":" + df["index"].astype(str)
ra = pd.read_csv("review_assignment.csv"); ex = pd.read_csv("excluded_real_names.csv")
pr = pd.read_csv("products_groupB.csv").set_index("product_key")
CMP = re.compile(r"so với|hơn|thua|máy cũ|không bằng|lên đời|từng dùng")
txt = dict(zip(df.ref, df.comment.map(lambda t: unicodedata.normalize("NFC", str(t)).lower())))
lab = dict(zip(df.ref, df.label.map(parse)))
B = ra[ra.data_group=="B"]
nA = (ra.data_group=="A").sum(); out = len(df) - nA
print(f"ngoai Nhom A {out}; loai {len(ex)} ({len(ex)/out*100:.1f}%); Nhom B {len(B)}")
cnt = B.product_key.value_counts()
for t in ("pho_bien","trung_binh","it"):
    ks = pr.index[pr.tier==t]; print(t, cnt.reindex(ks).min(), "-", cnt.reindex(ks).max())
under = {"pb_tb":0, "it":0}; asp_under = {}
for k, g in B.groupby("product_key"):
    tier = pr.loc[k,"tier"]
    for a in ASP:
        n = sum(1 for r in g.source_ref if lab[r].get(a,"none")!="none")
        if n < 8:
            under["it" if tier=="it" else "pb_tb"] += 1
            asp_under.setdefault((tier=="it", a), 0); asp_under[(tier=="it", a)] += 1
print("duoi nguong:", under, "/", (14*10, 8*10)); print(sorted(asp_under.items(), key=lambda x:-x[1]))
r = lambda refs: sum(bool(CMP.search(txt[x])) for x in refs)/len(refs)*100
print(f"tu khoa so sanh: bi loai {r(ex.source_ref):.1f}%, duoc gan {r(B.source_ref):.1f}%")
# phan_bo_nhom_B.csv: so luot nhac tung khia canh (nhan goc) va so binh luan cua moi san pham Nhom B
rows = []
for k, g in B.groupby("product_key"):
    r = {"product_key": k}
    for a in ASP: r[a] = sum(1 for x in g.source_ref if lab[x].get(a, "none") != "none")
    r.update(n=len(g), name=pr.loc[k, "name"], tier=pr.loc[k, "tier"]); rows.append(r)
cols = ["product_key","GENERAL","PERFORMANCE","BATTERY","FEATURES","CAMERA","PRICE","SER&ACC","DESIGN","SCREEN","STORAGE","n","name","tier"]
pd.DataFrame(rows)[cols].to_csv("phan_bo_nhom_B.csv", index=False)
