# Định dạng thư mục mô hình (format_version 1)

Mỗi phiên bản mô hình là **một thư mục** trong volume mô hình (báo cáo mục 5.3.1, 5.3.6 "Đóng gói và phục vụ"). Backend nạp thư mục theo `model_versions.artifact_path`. Trước khi nạp trọng số, Backend kiểm tra `params.json`; nếu không khớp với codebase thì **từ chối nạp**.

## Cấu trúc

```
<tên-phiên-bản>/              # ví dụ phobert-base-v2-s42
├── params.json               # bắt buộc, xem dưới
├── teencode.json             # bắt buộc: đúng từ điển đã dùng khi huấn luyện
├── config.json               # cấu hình encoder (save_pretrained của Transformers)
├── model.safetensors         # trọng số encoder + đầu phân loại
└── tokenizer files           # bpe.codes, vocab.txt, tokenizer_config.json ... (save_pretrained)
```

Cách lưu trọng số và đầu phân loại (10 × 4 lớp + 1 OTHERS) sẽ chốt cùng bạn ML ở bước 5b. Ba tệp `params.json`, `teencode.json` và thứ tự khía cạnh thì cố định ngay từ bây giờ.

## params.json

```json
{
  "format_version": 1,
  "encoder": "vinai/phobert-base-v2",
  "aspect_order": ["BATTERY", "CAMERA", "DESIGN", "FEATURES", "GENERAL",
                   "PERFORMANCE", "PRICE", "SCREEN", "SER&ACC", "STORAGE"],
  "temperature": 0.5936,
  "tau": 0.80,
  "others_threshold": 0.39,
  "max_seq_length": 160,
  "teencode_version": "v1"
}
```

| Trường | Ý nghĩa | Ràng buộc |
|---|---|---|
| `aspect_order` | Thứ tự 10 khía cạnh trong vectơ nhãn khi huấn luyện (mục 5.2.6 bước 5) | Phải **trùng** `ml/aspectra_ml/aspects.py`, nếu không Backend từ chối nạp |
| `temperature` | T: chia logit cho T trước softmax | > 0 |
| `tau` | Độ tin cậy dưới τ thì gắn cờ `below_tau` | [0, 1] |
| `others_threshold` | sigmoid(OTHERS) > ngưỡng thì là Đánh giá khác | [0, 1] |
| `max_seq_length` | Số token tối đa; dài hơn thì cắt và đánh dấu `truncated` | > 0 |
| `teencode_version` | Tên phiên bản của `teencode.json` | |

Lớp của mỗi khía cạnh: 0 = không đề cập, 1 = tích cực, 2 = tiêu cực, 3 = trung tính. Mỗi khía cạnh chọn lớp có xác suất cao nhất (argmax).

## Tiền xử lý phải trùng khi huấn luyện

Chuỗi đưa vào mô hình phải đi qua đúng `aspectra_ml.Preprocessor.process`: chuẩn hóa (NFC, gộp khoảng trắng, đặt dấu kiểu "khoẻ", tách dấu câu dính chữ) → thay teencode → tách từ VnCoreNLP 1.2. Cài gói này khi huấn luyện:

```bash
pip install "git+<repo>#subdirectory=ml"     # thêm [phobert] nếu cần torch, transformers
python -m aspectra_ml.preprocess.fetch_vncorenlp
```

Nếu bạn ML đã tiền xử lý bằng mã riêng, cần đối chiếu: chạy `Preprocessor.process` trên tập Train và so với chuỗi đã dùng khi huấn luyện. Mọi khác biệt phải sửa ở **một phía** trước khi đưa mô hình vào phục vụ.
