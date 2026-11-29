# Danh mục sản phẩm và gán bình luận (báo cáo mục 4.3.3, 5.2.6, Bảng 4.9)

| Tệp | Nội dung |
|---|---|
| `products_groupA.csv` | 8 dòng máy thật của Nhóm A (A01–A08): giá niêm yết khi ra mắt tại Việt Nam (VND), tồn kho ban đầu, `specs` (JSON) |
| `products_groupB.csv` | 22 sản phẩm hư cấu, 6 hãng hư cấu (B01–B22): giá (VND), bậc và `review_weight`, tồn kho ban đầu, `specs` (JSON) |
| `groupA_final.csv` | 298 bình luận Nhóm A sau rà soát thủ công (dòng máy theo cột `model`) |
| `nhom_A_ra_soat.csv` | Cả 328 bình luận do bộ lọc tự động giữ lại, cột `keep` và `ly_do_loai` |
| `real_names.py` | Mẫu nhận diện tên hãng, viết tắt (kể cả viết liền: ip7, ssa50; trừ IP65–IP68) và mã dòng máy có thật |
| `assign_groupB.py` | Gán bình luận: Nhóm A theo `groupA_final.csv` (mã A lấy từ `products_groupA.csv` theo tên); bỏ bình luận nhắc tên thật; còn lại băm SHA-256 ("261:" + source_ref) chọn sản phẩm theo trọng số |
| `review_assignment.csv` | Kết quả: source_ref (`train:12`), product_key, data_group – 298 dòng A + 8.514 dòng B |
| `excluded_real_names.csv` | 2.310 bình luận bị loại và mẫu đã khớp |
| `phan_bo_nhom_B.csv` | Số bình luận và số lượt nhắc từng khía cạnh (theo nhãn gốc) của mỗi sản phẩm Nhóm B |
| `tools/thong_ke.py` | Sinh các số trong đoạn "Kết quả gán" (mục 5.2.6) và `phan_bo_nhom_B.csv` |

Chạy lại: `python3 assign_groupB.py <thư mục Train/Dev/Test.csv> groupA_final.csv && python3 tools/thong_ke.py <thư mục>`. Kết quả xác định (SHA-256 của review_assignment.csv: `323cfcc2…11f84950`).

`source_ref` = tên tập viết thường + ":" + cột `index` gốc. `CatalogLoader` nạp `products_groupA.csv` + `products_groupB.csv` vào `brands`, `products`, rồi nạp `reviews` (source = visfd) theo `review_assignment.csv`. Bình luận trong `excluded_real_names.csv` và 30 bình luận Nhóm A bị loại khi rà soát (đều nhắc tên máy thật nên nằm trong `excluded_real_names.csv`) không nạp vào `reviews` nhưng vẫn dùng để huấn luyện mô hình.

Nguồn giá và thông số Nhóm A: Samsung Newsroom Việt Nam (A50, A50s, A51, A71), Sforum/CellphoneS (A70), Viettel Store (Vsmart Joy 3), Quản Trị Mạng (Redmi Note 9S), VnBusiness/VietNamNet (iPhone 7 Plus). Giá là giá ra mắt, không phải giá thị trường ở thời điểm thu thập dữ liệu.
