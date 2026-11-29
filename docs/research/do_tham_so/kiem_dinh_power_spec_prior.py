import numpy as np
rng = np.random.default_rng(42)

# Nhom A (dung lai, da kiem tay): 8 dong may, 328 binh luan -> ~41 bl/may
N_MODELS, COMMENTS_PER_MODEL, SIMS = 8, 41, 20000   # Nhom A sau khi loc: 8 dong may, 328 binh luan

# Tu visfd_profile: ti le binh luan co nhac khia canh, va P_global (positive / co phan cuc)
ASPECTS = {
    "PIN (BATTERY)":      (0.461, 2884/(1746+492+2884)),
    "HIEU NANG (PERF)":   (0.530, 3182/(2160+552+3182)),
    "MAN HINH (SCREEN)":  (0.120, 712/(542+85+712)),
    "LUU TRU (STORAGE)":  (0.012, 88/(29+15+88)),
}

def power(mention_rate, p_global, true_spread):
    """Xac suat hoi quy tuyen tinh y~spec cho slope khac 0 (alpha=.05, 2 duoi).
    true_spread = bien do that cua ti le khen giua may tot nhat va kem nhat."""
    n_mentions = max(1, round(COMMENTS_PER_MODEL * mention_rate))
    x = np.linspace(-0.5, 0.5, N_MODELS)              # thong so ky thuat (da chuan hoa)
    p_true = np.clip(p_global + true_spread * x, 0.01, 0.99)
    hits = 0
    for _ in range(SIMS):
        k = rng.binomial(n_mentions, p_true)           # dem khen quan sat duoc
        y = k / n_mentions
        if y.std() == 0:
            continue
        b, a = np.polyfit(x, y, 1)
        resid = y - (a + b*x)
        sxx = ((x - x.mean())**2).sum()
        se = np.sqrt((resid**2).sum() / (N_MODELS-2) / sxx)
        if se > 0 and abs(b/se) > 2.306:               # t(.975, df=8)
            hits += 1
    return n_mentions, hits/SIMS

for spread in (0.10, 0.20, 0.30, 0.40):
    print(f"\n=== Bien do that giua may tot nhat va kem nhat: {spread*100:.0f} diem % ===")
    print(f"{'Khia canh':<20} {'luot nhac/may':>14} {'SE cua 1 uoc luong':>20} {'Power':>8}")
    for name,(mr,pg) in ASPECTS.items():
        n, pw = power(mr, pg, spread)
        se1 = np.sqrt(pg*(1-pg)/n)
        print(f"{name:<20} {n:>14} {se1*100:>18.1f}pp {pw*100:>7.1f}%")
