"""Ve Hinh_chon_tham_so_C.png (Hinh 7.x trong bao cao) tu C_result.json.

Can chay estimate_C.py truoc. Duong cong sai so lay tu C_result.json.
Muc "chi dung trung binh toan he thong" (moi may nhan P_global) cung lay tu C_result.json (khoa cv_mean_only).
Chay: python ve_hinh_chon_C.py  -> Hinh_chon_tham_so_C.png
"""
import json
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

R = json.load(open("C_result.json"))
grid = np.array(R["grid"]); rmse = np.sqrt(np.array(R["cv"])) * 100          # doi sang diem phan tram
c_min = R["C_cv"]; lo, hi = R["cv_flat_within_1pct"]
c_best = 8.0   # gia tri chon (muc 7.3.3): nam trong vung phang, trung nguong hien thi

# muc "chi dung trung binh" (C -> vo cung): estimate_C.py tinh tren dung cac lan chia do
mean_only = np.sqrt(R["cv_mean_only"]) * 100
print(f"tho (C=0): {rmse[0]:.1f}  |  C={c_best:g}: {rmse[grid == c_best][0]:.1f}  |  chi trung binh: {mean_only:.1f}  (diem %)")

# --- ve ---
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 13})
fig, ax = plt.subplots(figsize=(10.8, 5.0), dpi=170)
fig.patch.set_facecolor("#FCFCFA"); ax.set_facecolor("#FCFCFA")
keep = grid <= 100
ax.axvspan(lo, hi, color="#E3ECF8", zorder=0)
ax.plot(grid[keep], rmse[keep], color="#2A78D6", lw=2.6, zorder=3)
ax.axhline(mean_only, color="#8A8984", lw=2.4, ls=(0, (6, 4)), zorder=2)
yb = rmse[grid == c_best][0]
ax.scatter([c_best], [yb], s=110, color="#2A78D6", edgecolor="white", linewidth=2, zorder=4)
ax.annotate(f"C = {c_best:g} (chọn)  →  {yb:.1f} điểm %; cực tiểu tại C = {c_min:g}".replace(".", ","), xy=(c_best, yb), xytext=(30, yb),
            va="center", fontsize=14, arrowprops=dict(arrowstyle="-", color="#444444", lw=1.2))
ax.annotate(f"C = 0, tức tỉ lệ thô: {rmse[0]:.1f} điểm %".replace(".", ","), xy=(0.6, rmse[0]), xytext=(20, rmse[0] - 0.1),
            va="center", fontsize=13, color="#444444", arrowprops=dict(arrowstyle="-", color="#444444", lw=1.2))
ax.text(98, mean_only + 0.2, f"chỉ dùng trung bình toàn hệ thống: {mean_only:.1f} điểm %".replace(".", ","),
        ha="right", va="bottom", fontsize=13, color="#444444")
ax.text((lo + hi) / 2, rmse[0] - 1.0, f"vùng gần như\nbằng nhau\n(C từ {lo:g} đến {hi:g})".replace(".", ","),
        ha="center", va="center", fontsize=12, color="#444444")
ax.set_xlim(-2, 100); ax.set_xlabel("Tham số C (số lượt đánh giá giả định)", color="#444444")
ax.set_ylabel("Sai số dự đoán (điểm %)", color="#444444")
ax.grid(axis="y", color="#E6E6E6"); ax.spines[["top", "right"]].set_visible(False)
ax.set_title(f"Sai số thấp nhất khi C trong khoảng {lo:g} - {hi:g}".replace(".", ","),
             loc="left", fontsize=16, fontweight="bold", pad=34)
fig.tight_layout(); fig.savefig("Hinh_chon_tham_so_C.png", facecolor=fig.get_facecolor())
print("da luu Hinh_chon_tham_so_C.png")
