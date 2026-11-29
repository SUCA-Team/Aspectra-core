# Rà soát Nhóm A và đo lại tham số C (mục 4.3.3, 5.3.6, 7.3.3)

| Tệp | Nội dung |
|---|---|
| `groupA.py` | Bộ lọc tự động tên dòng máy, sinh `groupA_auto.csv` (328 bình luận, 8 dòng máy) |
| `groupA_reviewed.csv` | Cả 328 bình luận, cột `keep` (1 giữ, 0 loại) và `ly_do_loai` |
| `groupA_final.csv` | 298 bình luận giữ lại (keep = 1) - đầu vào của các script dưới |
| `estimate_C.py` | Đo C: kiểm định chéo chia đôi (400 lần), Bayes thực nghiệm, lấy mẫu lại theo dòng máy (300 lần). Hạt giống 2026. Khoảng 10 phút |
| `anomaly.py` | Phát hiện bất thường IQR hai tầng trên Nhóm A (Bảng 5.48) |
| `ve_hinh_chon_C.py`, `ve_hinh_spec_prior.py` | Vẽ Hình 7.1 và Hình 5.26 |
| `C_result.json`, `anomaly_result.json`, `*.png` | Kết quả đã chạy |

Chạy: đặt `VISFD_DIR=<thư mục Train/Dev/Test.csv>` rồi `python3 estimate_C.py && python3 ve_hinh_chon_C.py && python3 anomaly.py`.

Kết quả (298 bình luận): C kiểm định chéo 7,5 (vùng phẳng 5,5 - 11), Bayes thực nghiệm 7 (KTC 95% 4 - 12,5); lấy mẫu lại: trung vị 8,25 (4,5 - 23) và 7 (3,5 - 22). Sai số tại C = 8: 21,1 điểm %; tỉ lệ thô 26,8; chỉ trung bình 24,6. Đối chiếu: 328 bình luận chưa rà soát cho 8 và 6,5; bỏ hẳn Galaxy A50 (296 bình luận) cho 7,5 và 7.

Bình luận bị loại khi rà soát (30): Galaxy A50 10, iPhone 7 Plus 4, Vsmart Joy 3 6, Redmi Note 9S 3, Galaxy A71 3, Galaxy A51 2, Galaxy A50s 1, Galaxy A70 1. Lý do chủ yếu: so sánh với máy khác hoặc khuyên mua máy khác mà bộ từ khóa không bắt được.
