import numpy as np, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

P  = 0.5624          # P_global Pin (tap Train)
N  = 16              # luot nhac pin trung binh moi dong may (Nhom A, do thuc te: 15,6)
M  = 8               # so dong may Nhom A sau khi loc
mAh = np.linspace(3000, 5700, M)
x   = (mAh - mAh.mean()) / (mAh.max() - mAh.min())   # [-0.5, 0.5]

def draw(seed, spread):
    rng = np.random.default_rng(seed)
    p_true = np.clip(P + spread * x, .01, .99)
    y = rng.binomial(N, p_true) / N
    b, a = np.polyfit(x, y, 1)
    r = y - (a + b*x); sxx = ((x-x.mean())**2).sum()
    se = np.sqrt((r**2).sum()/(M-2)/sxx)
    return y, p_true, a, b, abs(b/se)

# Chon the hien dien hinh, khong phai truong hop ca biet
A = next((s, *draw(s,0.0))   for s in range(400) if 0.10 < draw(s,0.0)[3] < 0.22 and draw(s,0.0)[4] < 2.306)
B = next((s, *draw(s,0.20))  for s in range(400) if abs(draw(s,0.20)[3]) < 0.06 and draw(s,0.20)[4] < 2.306)

SURF, INK, INK2, BLUE, GREY = "#fcfcfb", "#0b0b0b", "#52514e", "#2a78d6", "#8a8984"
plt.rcParams.update({"font.family":"DejaVu Sans", "font.size":9.5})
fig, axes = plt.subplots(1, 2, figsize=(9.3, 3.9), sharey=True, facecolor=SURF)

panels = [
    (A, 0.0,  "Trường hợp 1 — thật ra KHÔNG có quan hệ"),
    (B, 0.20, "Trường hợp 2 — thật ra CÓ quan hệ mạnh (20 điểm %)"),
]
for ax, ((seed, y, p_true, a, b, t), spread, title) in zip(axes, panels):
    ax.set_facecolor(SURF)
    for s in ("top","right"): ax.spines[s].set_visible(False)
    for s in ("left","bottom"): ax.spines[s].set_color("#d8d7d2")
    ax.grid(axis="y", color="#ececea", lw=.8); ax.set_axisbelow(True)

    ax.plot(mAh, p_true*100, color=GREY, lw=2, ls=(0,(5,3)), zorder=2,
            label="Sự thật (quan hệ thật)")
    se1 = np.sqrt(P*(1-P)/N)*100
    ax.errorbar(mAh, y*100, yerr=se1, fmt="o", ms=8, color=BLUE,
                ecolor=BLUE, elinewidth=1.6, capsize=4, alpha=.95, zorder=4,
                markeredgecolor=SURF, markeredgewidth=2,
                label="Số đo được của 8 dòng máy (± sai số)")
    ax.plot(mAh, (a + b*x)*100, color=BLUE, lw=2, zorder=3,
            label="Đường khớp từ số đo được")
    ax.set_title(title, fontsize=10, color=INK, pad=11, loc="left")
    ax.set_xlabel("Dung lượng pin (mAh)", color=INK2)
    ax.set_xticks([3000,4000,5000]); ax.set_ylim(10, 110)
    ax.tick_params(colors=INK2, length=0)

axes[0].set_ylabel("Tỉ lệ khen pin (%)", color=INK2)
h, l = axes[0].get_legend_handles_labels()
order = [1,0,2]
fig.legend([h[i] for i in order], [l[i] for i in order], loc="lower center",
           ncol=3, frameon=False, fontsize=9, labelcolor=INK2,
           bbox_to_anchor=(.5,-.035))
fig.suptitle("Với 8 dòng máy và ~16 lượt nhắc mỗi máy, đường khớp không cho biết điều gì",
             fontsize=11.5, color=INK, x=.012, ha="left", y=1.0, weight="bold")
fig.tight_layout(rect=(0,.07,1,.93))
fig.savefig("/mnt/user-data/outputs/Hinh_sai_so_spec_prior.png", dpi=220,
            facecolor=SURF, bbox_inches="tight")
print("panel A seed/slope/t:", A[0], round(A[4],3), round(A[5],2))
print("panel B seed/slope/t:", B[0], round(B[4],3), round(B[5],2))
