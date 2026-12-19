# Định dạng thư mục mô hình (format_version 1)

Mỗi phiên bản mô hình là **một thư mục** trong volume mô hình (báo cáo mục 5.3.1, 5.3.6 "Đóng gói và phục vụ"). Backend nạp thư mục theo `model_versions.artifact_path`. Trước khi nạp trọng số, Backend kiểm tra `params.json`; nếu không khớp với codebase thì **từ chối nạp**.

## Cấu trúc

```
<tên-phiên-bản>/              # ví dụ phobert-base-v2-s42
├── params.json               # bắt buộc, xem dưới
├── teencode.json             # bắt buộc: đúng từ điển đã dùng khi huấn luyện
├── config.json               # cấu hình encoder (save_pretrained của Transformers)
├── model.safetensors         # trọng số encoder + đầu phân loại
├── tokenizer files           # bpe.codes, vocab.txt, tokenizer_config.json ... (save_pretrained)
├── metrics.json              # tùy chọn: chỉ số trên tập Test, `register-model` ghi vào model_versions
└── monitoring_baseline.json  # tùy chọn: phân phối dự đoán trên Test, nền của PSI (Bảng 5.55)
```

Thư mục nằm trong `models/` ở gốc repo (không commit; trong Docker là `/models`), tên thư mục chính là `model_versions.artifact_path`. Đăng ký thành mô hình ứng viên: `python -m app.cli register-model <tên-thư-mục>`, sau đó duyệt qua UC22 và UC23.

## Trọng số và đầu phân loại (chốt 20/12/2026)

`model.safetensors` là `state_dict` của mạng dưới đây, nạp với `strict=True` (`aspectra_ml/phobert.py`, cùng cấu trúc với `train.py` của bạn ML):

- `encoder.*`: encoder PhoBERT (`AutoModel`, kể cả pooler dù không dùng).
- `head.weight` [41, 768], `head.bias` [41]: lớp tuyến tính trên trạng thái ẩn của **token đầu** (`last_hidden_state[:, 0]`).
- 40 logit đầu xếp thành 10 × 4 theo `aspect_order`; xác suất = softmax(logit / T). Logit cuối là OTHERS: sigmoid > `others_threshold`.
- Đầu vào: chuỗi sau `Preprocessor.process`, **không** viết thường; tokenizer chậm (`use_fast=False`), tối đa `max_seq_length` token.
- Một khía cạnh có mặt khi lớp argmax khác 0; độ tin cậy là xác suất của lớp đó, dưới τ thì gắn `below_tau`.

## metrics.json (tùy chọn)

```json
{"f1_aspect": 0.8826, "f1_sentiment": 0.6815,
 "metrics": {"ece": 0.0096, "per_aspect_f1": {"BATTERY": 0.9682}, "bootstrap": []}}
```

Giá trị dạng phân số (0..1). `f1_aspect`, `f1_sentiment` vào cột riêng của `model_versions`; `metrics` vào cột JSON cùng tên, trang mô hình (MH-22) và điểm duyệt UC22 đọc từ đây.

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
