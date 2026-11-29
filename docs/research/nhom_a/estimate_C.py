"""Do tham so lam min C tren Nhom A bang 2 phuong phap doc lap + lay mau lai (bootstrap).

Dau vao : groupA_final.csv (groupA.py sinh groupA_auto.csv 328 binh luan; ra soat thu cong trong groupA_reviewed.csv, giu keep=1) va ba tep Train/Dev/Test.csv cua UIT-ViSFD (qua load.py).
Dau ra  : C_result.json. Thoi gian chay khoang 10 phut (phan bootstrap chiem phan lon).

Cong thuc lam min:  diem = (C * P_global + so_khen) / (C + so_luot_nhac)
"""
import numpy as np, pandas as pd, json
from scipy.special import betaln
from load import frame, ASP, parse
rng = np.random.default_rng(2026)          # hat giong co dinh de tai lap dung so lieu trong bao cao

# P_global: ti le khen trung binh cua tung khia canh, CHI tinh tren tap huan luyen
df = frame(); tr = df[df.split=="Train"]
P = {a: ((tr[a]=="Positive").sum() / (tr[a]!="none").sum()) for a in ASP}

# Nhom A: 8 dong may, 298 binh luan sau ra soat thu cong, nhan khia canh do nguoi gan
g = pd.read_csv("groupA_final.csv")
lab = g.label.map(parse)
for a in ASP: g[a] = lab.map(lambda d: d.get(a, "none"))
MODELS = sorted(g.model.unique())

# Cac gia tri C duoc thu: 0 -> 60 buoc 0,5; 60 -> 300 buoc 5
GRID = np.unique(np.concatenate([np.arange(0, 60.5, 0.5), np.arange(60, 301, 5)]))

def cells(sub):
    """Moi cap (dong may, khia canh) co it nhat 1 luot nhac: tra ve (may, khia canh, so nhac n, so khen k)."""
    out=[]
    for m in MODELS if sub is None else sub:
        gm = g[g.model==m]
        for a in ASP:
            ment = gm[a]!="none"
            n = int(ment.sum()); k = int((gm[a]=="Positive").sum())
            if n>0: out.append((m,a,n,k))
    return out

# ---------- Phuong phap 1: kiem dinh cheo chia doi, lap `reps` lan ----------
def cv_curve(models, reps=400):
    """Tra ve sai so binh phuong trung binh (theo ti le, 0..1) cho tung C trong GRID.
    Moi lan: chia ngau nhien binh luan cua tung may thanh nua A / nua B;
    diem lam min tinh tren nua A, so voi ti le khen tho cua nua B (dap an).
    Cap nao nua B khong co luot nhac thi bo qua; trong so = so luot nhac o nua B.
    Tra ve them sai so cua cach 'chi dung trung binh' (moi cap du doan bang P_global, tuc C -> vo cung)
    tren DUNG cac lan chia do, de so sanh cong bang."""
    loss = np.zeros(len(GRID)); loss_mean = 0.0; wsum = 0.0
    for _ in range(reps):
        for m in models:
            gm = g[g.model==m]
            mask = rng.random(len(gm)) < 0.5
            A, B = gm[mask], gm[~mask]
            for a in ASP:
                nA = (A[a]!="none").sum(); kA = (A[a]=="Positive").sum()
                nB = (B[a]!="none").sum(); kB = (B[a]=="Positive").sum()
                if nB==0: continue
                with np.errstate(invalid="ignore", divide="ignore"):
                    est = (GRID*P[a] + kA) / (GRID + nA)
                est = np.where(GRID+nA>0, est, P[a])      # C = 0 va nua A khong co luot nhac: dung P_global
                loss += nB * (est - kB/nB)**2; wsum += nB
                loss_mean += nB * (P[a] - kB/nB)**2
    return loss / wsum, loss_mean / wsum

# ---------- Phuong phap 2: Bayes thuc nghiem (cuc dai hop ly Beta - nhi thuc) ----------
def loglik(models):
    """Log hop ly cua mo hinh Beta - nhi thuc cho tung C: ti le khen that ~ Beta(C*P, C*(1-P))."""
    ll = np.zeros(len(GRID))
    for (m,a,n,k) in cells(models):
        al = np.maximum(GRID,1e-9)*P[a]; be = np.maximum(GRID,1e-9)*(1-P[a])
        ll += betaln(k+al, n-k+be) - betaln(al, be)
    return ll

cv, cv_mean_only = cv_curve(MODELS); ll = loglik(MODELS)
C_cv = float(GRID[np.argmin(cv)]); C_eb = float(GRID[1:][np.argmax(ll[1:])])
tol = cv.min()*1.01
flat = GRID[cv <= tol]                                    # vung sai so chenh duoi 1% so voi day
prof = GRID[1:][ll[1:] >= ll[1:].max() - 1.92]          # khoang tin cay 95% theo hop ly ho so

# ---------- Lay mau lai co hoan lai theo dong may, 300 lan ----------
bs_cv, bs_eb = [], []
for b in range(300):
    smp = list(rng.choice(MODELS, size=len(MODELS), replace=True))
    c1, _ = cv_curve(smp, reps=25); bs_cv.append(float(GRID[np.argmin(c1)]))
    l2 = loglik(smp); bs_eb.append(float(GRID[1:][np.argmax(l2[1:])]))

res = dict(models={m:int((g.model==m).sum()) for m in MODELS}, n_comments=len(g),
  P_global_train={a:round(float(P[a]),4) for a in ASP},
  C_cv=C_cv, cv_flat_within_1pct=[float(flat.min()), float(flat.max())],
  C_eb=C_eb, eb_profile_CI95=[float(prof.min()), float(prof.max())],
  boot_cv_p5_p50_p95=[float(np.percentile(bs_cv,q)) for q in (5,50,95)],
  boot_eb_p5_p50_p95=[float(np.percentile(bs_eb,q)) for q in (5,50,95)],
  cv_mean_only=round(float(cv_mean_only),5),
  cv_loss_at={str(c): round(float(cv[np.argmin(abs(GRID-c))]),5) for c in (0,2,5,10,20,30,50,100,200,300)})
json.dump(dict(res, grid=GRID.tolist(), cv=cv.tolist(), ll=ll.tolist()), open("C_result.json","w"), indent=1)
print(json.dumps(res, indent=1, ensure_ascii=False))
