# Aspectra

Sàn thương mại điện tử bán điện thoại, gợi ý sản phẩm theo khía cạnh từ phân tích cảm xúc bình luận tiếng Việt. Đồ án chuyên ngành HK261.

> Repo đang dựng khung: đã có tài liệu, lược đồ CSDL, `infra/` (Docker Compose), khung `backend/` và gói `ml/` (tiền xử lý + mô hình giả). `frontend/` sẽ được dựng ở các bước tiếp theo.

## Thư mục hiện có

- `backend/` — FastAPI (Python 3.12, quản lý gói bằng `uv`), ba tầng router/service/repository.
- `ml/` — gói `aspectra_ml` dùng chung cho huấn luyện và Backend: tiền xử lý (chuẩn hóa, teencode, VnCoreNLP), `AcsaPredictor`, `StubPredictor`. Định dạng thư mục mô hình: `ml/MODEL_FORMAT.md`.
- `infra/` — `docker-compose.yml` và `env.example` (biến môi trường mẫu).
- `docs/context/` — bối cảnh, quyết định và toàn văn báo cáo thiết kế (dạng Markdown). Cách cập nhật: xem `docs/context/README.md`.
- `docs/db/` — `schema.sql` cho PostgreSQL 16 và bộ sinh `schema_spec.py`.
- `docs/research/do_tham_so/` — mã đo tham số làm mịn C, IQR, teencode, dữ liệu Nhóm A.
- `docs/bao_cao/` — bản .docx của báo cáo.

## Chạy CSDL

```bash
cp infra/env.example infra/.env        # lần đầu; sửa POSTGRES_PASSWORD
docker compose -f infra/docker-compose.yml up -d --wait
docker compose -f infra/docker-compose.yml exec db psql -U aspectra -d aspectra   # mở psql
docker compose -f infra/docker-compose.yml down        # dừng (giữ dữ liệu); thêm -v để xóa dữ liệu
```

Từ máy, CSDL nghe ở `localhost:5433` (đổi bằng `DB_PORT` trong `infra/.env`). Cổng mặc định là 5433 để không đụng PostgreSQL cài sẵn trên máy. Bảng do migration (Alembic) tạo: container Backend tự chạy `alembic upgrade head` mỗi lần khởi động.

## Chạy Backend

Trong Docker (cùng CSDL), sửa code trong `backend/app` là tự nạp lại:

```bash
docker compose -f infra/docker-compose.yml up -d --build --wait
curl localhost:8000/api/v1/health          # {"status":"ok","db":"ok"}
```

Tài liệu API (OpenAPI): <http://localhost:8000/api/v1/docs>.

Trên máy (để IDE gợi ý code và chạy test), cần `uv` (`sudo pacman -S uv`):

```bash
cd backend
cp env.example .env                        # lần đầu; khớp mật khẩu với infra/.env
uv sync                                    # tạo .venv với Python 3.12
uv run pytest                              # cần service db đang chạy
uv run ruff check . && uv run ruff format .
```

## Khởi tạo dữ liệu (chạy một lần trên CSDL mới)

1. Tải UIT-ViSFD (không commit) vào `data/raw/visfd/`:

   ```bash
   mkdir -p data/raw/download data/raw/visfd
   curl -sSfL -o data/raw/download/UIT-ViSFD.zip \
     https://raw.githubusercontent.com/LuongPhan/UIT-ViSFD/4b11ec2e4e97839600e6035b49d1645c79023354/UIT-ViSFD.zip
   sha256sum data/raw/download/UIT-ViSFD.zip   # d3c068814d23b11473c6bf774a81ffe1916b304501ac10e0c99fcd15f11a16a8
   unzip -o data/raw/download/UIT-ViSFD.zip -d data/raw/visfd
   ```

2. Chạy các lệnh trong container Backend (dữ liệu được mount chỉ đọc ở `/data/catalog`, `/data/visfd`):

   ```bash
   c() { docker compose -f infra/docker-compose.yml exec backend python -m app.cli "$@"; }
   c seed-reference      # 10 khía cạnh, aspect_priors (P_global từ Train, C = 8), mô hình stub
   c load-catalog        # CatalogLoader: 10 hãng, 30 sản phẩm, 8.812 đánh giá; in số dòng bị loại kèm lý do
   c create-admin --email admin@aspectra.vn --full-name "Quản trị hệ thống"   # hỏi mật khẩu
   c seed-users          # tuỳ chọn: banhang@, nganhhang@, cskh@, nguoimua@aspectra.vn (hỏi mật khẩu chung)
   ```

   Các lệnh chạy lại được: `load-catalog` không nạp trùng đánh giá và không ghi đè tồn kho đã thay đổi.

   Sau khi nâng lên migration `0003` (thêm `p_global_neg`), chạy lại `seed-reference`: migration xóa `aspect_priors` cũ vì không tự tính được tỉ lệ chê.

## Batch và đo NF-03

Lượt chạy batch thực thi trong tác vụ nền của tiến trình API (uvicorn 1 worker): quản trị viên bấm `POST /api/v1/admin/runs` hoặc đặt lịch `PUT /api/v1/admin/runs/schedule`. Quy tắc và lý do: `docs/context/THAY_DOI_CAN_DUA_VAO_BAO_CAO.md`.

Đo P95 của `/analyze` trong lúc batch chạy (NF-03 < 150 ms), cần nâng tạm giới hạn lượt:

```bash
ANALYZE_RATE_LIMIT_PER_MINUTE=100000 docker compose -f infra/docker-compose.yml up -d --wait
docker compose -f infra/docker-compose.yml exec backend python scripts/measure_nf03.py   # --scope all --reject-after: đo trên lượt chạy lại toàn bộ
docker compose -f infra/docker-compose.yml up -d --wait                                   # trả giới hạn về 10/phút
```

Người mua tự đăng ký (`POST /api/v1/auth/register`); tài khoản nhân viên do quản trị viên tạo (`POST /api/v1/admin/users`, quản trị viên đặt mật khẩu ban đầu). Token đăng nhập ký bằng `JWT_SECRET` (đặt trong `infra/.env` và `backend/.env`, chuỗi ngẫu nhiên dài), hiệu lực `ACCESS_TOKEN_TTL_MINUTES` (mặc định 720). Đăng xuất hoặc bị khóa tài khoản thì token hết hiệu lực ngay.

## Gói ML (`ml/`)

Cần Java (`sudo pacman -S jre-openjdk-headless`) để chạy VnCoreNLP.

```bash
cd ml
uv sync
uv run python -m aspectra_ml.preprocess.fetch_vncorenlp   # tải VnCoreNLP 1.2 vào ml/vendor/ (có kiểm tra SHA-256)
uv run pytest
```

Backend chọn mô hình bằng `ACSA_PREDICTOR` (`stub` cho tới khi có thư mục mô hình thật). Trong Docker, JRE và VnCoreNLP đã có sẵn trong image.

## Migration (Alembic)

Migration tái tạo đúng `docs/db/schema.sql` (sinh từ `schema_spec.py`): `0001` là lược đồ 23 bảng ban đầu, `0002` thêm `run_metrics` (báo cáo v4.10.4). Test `tests/test_migrations.py` so lược đồ sau `upgrade head` với `docs/db/schema.sql` (qua `pg_dump`), kiểm tra 29/29 thao tác vi phạm bị chặn và hạ cấp về CSDL trống; cần `psql`, `pg_dump` trên máy.

Đổi lược đồ: sửa `docs/db/schema_spec.py` → sinh lại `schema.sql` → chạy `kiem_tra_rang_buoc.sql` → viết **migration mới** (không sửa `0001`).

```bash
cd backend
uv run alembic upgrade head        # chạy trên máy, theo DATABASE_URL trong backend/.env
uv run alembic current             # phiên bản hiện tại
uv run alembic revision -m "add x" # tạo migration mới (viết tay, không autogenerate)
```

## Kiểm tra nhanh lược đồ CSDL

Nạp `schema.sql` vào một CSDL tạm trong container đang chạy, chạy bộ kiểm tra ràng buộc, rồi xóa CSDL tạm:

```bash
c() { docker compose -f infra/docker-compose.yml exec -T db psql -U aspectra "$@"; }
c -d aspectra -qc "CREATE DATABASE schema_check"
c -d schema_check -v ON_ERROR_STOP=1 -q < docs/db/schema.sql
c -d schema_check < docs/db/kiem_tra_rang_buoc.sql 2>&1 | grep -c "OK  bị từ chối"   # kỳ vọng 27
c -d aspectra -qc "DROP DATABASE schema_check"
```

Trên Arch cần Docker: `sudo pacman -S docker docker-compose`, `sudo systemctl enable --now docker`, rồi thêm user vào nhóm `docker` (`sudo usermod -aG docker $USER`, đăng xuất và đăng nhập lại).
