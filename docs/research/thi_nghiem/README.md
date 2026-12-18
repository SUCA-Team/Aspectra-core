# Thí nghiệm 7.3.2 và 7.3.4 (báo cáo v4.10.15)

| Tệp | Nội dung | Mục báo cáo |
|---|---|---|
| `common.py` | Đọc UIT-ViSFD, tách nhãn, P_global từ Train (như `backend/app/batch/reference_data.py`) | |
| `tn_so_sao.py` | Số sao che giấu thông tin: hồ sơ cảm xúc theo mức sao, hệ số bất định U theo khía cạnh, bản đồ nhiệt tỉ lệ chê | 7.3.2, Bảng 7.4, 7.5, Hình 7.1 |
| `tn_xep_hang.py` | Xếp hạng theo khía cạnh so với số sao trung bình trên 8 dòng máy Nhóm A; điểm làm mịn C = 8, chèn sản phẩm chưa đủ dữ liệu ở vị trí thứ 5 như `RecommendationService`; Kendall τ | 7.3.4, Bảng 7.7 |
| `ket_qua/` | `tn_so_sao.json`, `tn_xep_hang.json`, `Hinh_ti_le_che_theo_sao.png` | |

Dùng nhãn gốc do người gán (không cần mô hình). Không có bước ngẫu nhiên, chạy lại cho đúng số trong báo cáo.

```bash
pip install scipy matplotlib     # hoặc: uv run --with scipy --with matplotlib ...
cd docs/research/thi_nghiem
python3 tn_so_sao.py ../../../data/raw/visfd ket_qua
python3 tn_xep_hang.py ../../../data/raw/visfd ../nhom_b/groupA_final.csv ket_qua
```
