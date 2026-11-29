# Mã nguồn đo tham số — ĐACN GĐ1

## Cài đặt

1. Tải UIT-ViSFD: `git clone https://github.com/LuongPhan/UIT-ViSFD` rồi giải nén `UIT-ViSFD.zip` vào thư mục `data/` cạnh các tệp này
   (hoặc đặt biến môi trường `VISFD_DIR` trỏ tới thư mục chứa Train.csv / Dev.csv / Test.csv).
2. Cài thư viện: `pip install pandas numpy scipy matplotlib pyvi`
   (thêm `underthesea JPype1` và Java 1.8+ nếu chạy phần bộ tách từ).

## Thứ tự chạy

| Lệnh | Làm gì | Kết quả | Mục báo cáo |
|---|---|---|---|
| `python measure2.py` | P_global, trọng số lớp, độ dài sau tách từ PyVi | `measure2.json`, `segmented.csv` | 5.2.7, 5.2.8 |
| `python groupA.py` | Dựng Nhóm A bằng bộ nhận dạng tên máy và các quy tắc lọc | `groupA_auto.csv` | 4.3.3 |
| `python estimate_C.py` | **Đo tham số làm mịn C** (kiểm định chéo, Bayes thực nghiệm, lấy mẫu lại). Chạy khoảng **10 phút** | `C_result.json` | 7.3.3 |
| `python ve_hinh_chon_C.py` | Vẽ biểu đồ sai số theo C từ `C_result.json` | `Hinh_chon_tham_so_C.png` | 7.3.3 |
| `python anomaly.py` | IQR trên dữ liệu và giữa các dòng máy Nhóm A | `anomaly_result.json` | 5.2.9, 5.3.6 |
| `python kiem_dinh_power_spec_prior.py`, `python ve_hinh_spec_prior.py` | Mô phỏng hướng suy điểm từ thông số kỹ thuật | hình mô phỏng | 5.3.6 |
| `python teencode.py data` | Từ điển teencode 43 mục, đo độ phủ | `teencode_result.json` | 5.2.6 |
| `python seg_vncore.py` rồi `python seg_compare.py data` | Tách từ bằng VnCoreNLP; so với PyVi, underthesea | `vncore_seg.json`, `seg_compare.json` | 5.2.5, 5.2.8 |

## Tham số C: đọc mã ở đâu

Toàn bộ phép đo C nằm trong `estimate_C.py`; tệp có chú thích cho từng phần:

- `cv_curve()`: kiểm định chéo chia đôi. Mỗi lần chia ngẫu nhiên bình luận của từng máy thành nửa A và nửa B. Điểm làm mịn tính trên nửa A, so với tỉ lệ khen thô của nửa B, trọng số theo số lượt nhắc ở nửa B. Lặp 400 lần. Hàm cũng trả về sai số của cách "chỉ dùng trung bình" trên đúng các lần chia đó.
- `loglik()`: Bayes thực nghiệm, log hợp lý Beta – nhị thức theo từng C.
- Vòng `for b in range(300)`: lấy mẫu lại có hoàn lại theo dòng máy.
- Hạt giống ngẫu nhiên cố định `2026`, nên chạy lại cho đúng các số trong báo cáo: C = 8 (vùng 6 – 11,5), Bayes thực nghiệm 6,5 (4 – 11,5), trung vị lấy mẫu lại 9 và 7,5.

Đổi sai số trong `C_result.json` sang điểm phần trăm: căn bậc hai rồi nhân 100. Ví dụ `cv_loss_at["0"] = 0.07214` cho 26,9 điểm %.

## Việc nhóm cần tự làm

- Rà soát tay toàn bộ `groupA_auto.csv` (thêm cột đúng/sai), loại dòng sai, chạy lại `estimate_C.py` và `ve_hinh_chon_C.py`.
- Đo hệ số nở BPE thật của PhoBERT:
  ```python
  from transformers import AutoTokenizer
  import pandas as pd
  tok = AutoTokenizer.from_pretrained("vinai/phobert-base-v2")
  s = pd.read_csv("segmented.csv")            # sinh ra bởi measure2.py
  n = s.seg.map(lambda x: len(tok(x)["input_ids"]))
  print((n / s.nsyl).describe(), n.quantile([.95, .99]), (n <= 160).mean())
  ```
