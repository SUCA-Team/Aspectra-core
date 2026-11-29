from load import *
import numpy as np, json
from pyvi import ViTokenizer
df = frame()
tr = df[df.split=="Train"]
out = {}

# ---- P_global: chi tren Train (nguyen tac ranh gioi du lieu) ----
pg = {}
for a in ASP:
    c = tr[a]; m = (c!="none").sum(); pos=(c=="Positive").sum()
    c2 = df[a]; m2=(c2!="none").sum(); pos2=(c2=="Positive").sum()
    pg[a] = dict(mentions=int(m), pos=int(pos), p_train=round(pos/m,4), p_all=round(pos2/m2,4))
out["P_global"] = pg

# ---- trong so lop: w_c = N_train / (K * N_c,train) ----
N = len(tr); W = {}
for a in ASP:
    cnt = {k:int((tr[a]==k).sum()) for k in ["none","Positive","Negative","Neutral"]}
    W[a] = {k:(round(N/(4*v),2) if v else None) for k,v in cnt.items()}
    W[a]["_counts"] = cnt
cnt = {k:int(v) for k,v in tr["OTHERS"].value_counts().items()}
W["OTHERS"] = {k:round(N/(2*v),2) for k,v in cnt.items()}; W["OTHERS"]["_counts"]=cnt
out["weights"] = W

# ---- do dai sau tach tu PyVi ----
df["nsyl"] = df.comment.astype(str).str.split().map(len)
df["seg"]  = df.comment.astype(str).map(ViTokenizer.tokenize)
df["nwrd"] = df.seg.str.split().map(len)
r = (df.nwrd/df.nsyl)
q = lambda s: [int(s.min()), int(s.max()), round(float(s.mean()),2)] + [round(float(v),1) for v in np.percentile(s,[50,75,90,95,99])]
out["len"] = dict(syll_all=q(df.nsyl), word_all=q(df.nwrd),
                  ratio_mean=round(float(r.mean()),3), ratio_median=round(float(r.median()),3),
                  ratio_total=round(df.nwrd.sum()/df.nsyl.sum(),3))
df[["split","comment","seg","nsyl","nwrd"]].to_csv("segmented.csv", index=False)
json.dump(out, open("measure2.json","w"), ensure_ascii=False, indent=1)
print(json.dumps(out["P_global"], indent=0, ensure_ascii=False))
print(json.dumps(out["len"], ensure_ascii=False))
for a in ASP+["OTHERS"]:
    print(a, {k:v for k,v in W[a].items() if k!="_counts"}, W[a]["_counts"])
