# Aspectra

Sàn thương mại điện tử bán điện thoại, gợi ý sản phẩm theo khía cạnh (pin, camera, màn hình…) từ phân tích cảm xúc bình luận tiếng Việt (UIT-ViSFD). Đồ án chuyên ngành HK261, HCMUT.
## Cấu trúc

| Thư mục | Nội dung |
|---|---|
| `backend/` | FastAPI, Python 3.12, `uv`; ba tầng router → service → repository; SQLAlchemy async; Alembic; batch chạy trong tiến trình API |
| `ml/` | Gói `aspectra_ml` dùng chung cho huấn luyện và Backend: tiền xử lý (chuẩn hóa, teencode, VnCoreNLP), `AcsaPredictor`, mô hình giả. Định dạng thư mục mô hình: `ml/MODEL_FORMAT.md` |
| `infra/` | `docker-compose.yml` (ba container: `db`, `backend`, `frontend`), `env.example`, `docker-compose.loadtest.yml` |
| `.github/workflows/` | CI: lược đồ, `ml`, `backend` |
| `docs/phoi_hop/` | Yêu cầu qua lại giữa Frontend và Backend |
| `docs/context/` | Không nằm trong repo này: bối cảnh, quyết định, toàn văn báo cáo, tiến độ ở repo `SUCA-Team/Aspectra-context`. Lấy về: `git clone git@github.com:SUCA-Team/Aspectra-context.git docs/context` |
| `docs/db/` | `schema_spec.py` → `gen_sql.py` → `schema.sql` (25 bảng); `kiem_tra_rang_buoc.sql` (38 thao tác vi phạm phải bị chặn) |
| `docs/research/` | `do_tham_so/` (đo C, IQR, teencode), `nhom_a/`, `nhom_b/` (danh mục sản phẩm, gán bình luận) |
| `data/raw/` | UIT-ViSFD tải về, không commit |

## Chạy lần đầu

Cần Docker (Arch: `sudo pacman -S docker docker-compose`, `sudo systemctl enable --now docker`, `sudo usermod -aG docker $USER` rồi đăng nhập lại).

Container `frontend` được build từ repo giao diện [`Aspectra-ui`](https://github.com/SUCA-Team/Aspectra-ui), clone **cạnh** repo này (đổi đường dẫn bằng `FRONTEND_DIR` trong `infra/.env`):

```
workspace/
├── aspectra/      # repo này (Aspectra-core)
└── aspectra-ui/   # git clone git@github.com:SUCA-Team/Aspectra-ui.git aspectra-ui
```

```bash
# 1. Biến môi trường (không commit): sửa POSTGRES_PASSWORD, JWT_SECRET (chuỗi ngẫu nhiên dài)
cp infra/env.example infra/.env

# 2. Dữ liệu UIT-ViSFD (ghim commit, kiểm SHA-256)
mkdir -p data/raw/download data/raw/visfd
curl -sSfL -o data/raw/download/UIT-ViSFD.zip \
  https://raw.githubusercontent.com/LuongPhan/UIT-ViSFD/4b11ec2e4e97839600e6035b49d1645c79023354/UIT-ViSFD.zip
echo "d3c068814d23b11473c6bf774a81ffe1916b304501ac10e0c99fcd15f11a16a8  data/raw/download/UIT-ViSFD.zip" | sha256sum -c -
unzip -o data/raw/download/UIT-ViSFD.zip -d data/raw/visfd

# 3. Khởi động cả hệ thống: CSDL, Backend (tự chạy migration), Frontend
docker compose -f infra/docker-compose.yml up -d --build --wait
curl localhost:8080/api/v1/health          # {"status":"ok","db":"ok"} (qua nginx của Frontend)

# 4. Nạp dữ liệu và tạo tài khoản
c() { docker compose -f infra/docker-compose.yml exec backend python -m app.cli "$@"; }
c seed-reference      # 10 khía cạnh, aspect_priors (P_global, P_global_neg từ Train; C = 8), mô hình giả
c load-catalog        # 10 hãng, 30 sản phẩm, 8.812 đánh giá; in số dòng bị loại kèm lý do
c create-admin --email admin@aspectra.vn --full-name "Quản trị hệ thống"   # hỏi mật khẩu
c seed-users          # tuỳ chọn: banhang@, nganhhang@, cskh@, nguoimua@aspectra.vn (hỏi mật khẩu chung)
```

Sau khi nạp, đăng nhập quản trị và gọi `POST /api/v1/admin/runs` (`scope = new`) để chạy lượt batch đầu tiên; trang sản phẩm và gợi ý chỉ đọc số liệu của lượt đã công bố.

- Cửa hàng và khu quản trị: <http://localhost:8080> (đổi cổng bằng `FRONTEND_PORT`). nginx phục vụ bản build React và chuyển `/api` sang Backend.
- API và tài liệu OpenAPI: <http://localhost:8000/api/v1/docs>.
- Sửa mã Frontend thì build lại container: `docker compose -f infra/docker-compose.yml up -d --build frontend`. Khi phát triển giao diện nên chạy `npm run dev` trong `aspectra-ui` (Vite, `.env.local` đặt `VITE_ENABLE_MOCKS=false`) để có tải lại tức thì.
- Mạng Docker của dự án dùng dải cố định `172.30.61.0/24` (đổi bằng `DOCKER_SUBNET`). Máy đã chạy bản cũ (trước 02/12/2026) phải `docker compose -f infra/docker-compose.yml down` (không thêm `-v`, dữ liệu giữ nguyên) trước khi `up`, nếu không Backend báo không tìm thấy host `db`.
- CSDL từ máy: `localhost:5433` (đổi bằng `DB_PORT`); psql: `docker compose -f infra/docker-compose.yml exec db psql -U aspectra -d aspectra`.
- Các lệnh nạp chạy lại được: không nạp trùng đánh giá, không ghi đè tồn kho đã thay đổi.

## Phát triển Backend trên máy

Cần `uv` (`sudo pacman -S uv`), Java (`sudo pacman -S jre-openjdk-headless`), `psql` và `pg_dump` (gói `postgresql`), và service `db` đang chạy.

```bash
cd backend
cp env.example .env                        # lần đầu; DATABASE_URL khớp infra/.env, đặt JWT_SECRET
uv sync
uv run python -m aspectra_ml.preprocess.fetch_vncorenlp   # VnCoreNLP 1.2 vào ml/vendor/
uv run pytest                              # khoảng 30 giây; test tạo CSDL tạm, không đụng dữ liệu dev
uv run ruff check . && uv run ruff format .
```

Gói `ml/`: `cd ml && uv sync && uv run pytest`.

CI (`.github/workflows/ci.yml`) chạy cho mọi push vào `main` và mọi pull request: sinh lại `schema.sql` và so với bản đã commit; ruff và pytest của `ml/`; ruff và pytest của `backend/` trên PostgreSQL 16, kể cả các test trên dữ liệu thật.

## Lược đồ CSDL và migration

Quy trình đổi lược đồ (không sửa tay `schema.sql`):

1. Sửa `docs/db/schema_spec.py`; nếu thêm bảng, thêm tên bảng vào danh sách thứ tự trong `gen_sql.py`.
2. `cd docs/db && python gen_sql.py` sinh lại `schema.sql`.
3. Chạy `kiem_tra_rang_buoc.sql` (lệnh dưới), thêm thao tác vi phạm cho ràng buộc mới.
4. Viết migration mới trong `backend/alembic/versions/` (viết tay, không autogenerate; không sửa migration cũ). Test `tests/test_migrations.py` so lược đồ sau `upgrade head` với `schema.sql` qua `pg_dump`.

Hiện có `0001` (lược đồ ban đầu), `0002` (`run_metrics`), `0003` (`batch_schedule`, `aspect_priors.p_global_neg`; sau khi nâng phải chạy lại `seed-reference`), `0004` (`products.sku`, `description`, `images`; hoàn tiền trong `payments`; `model_versions.metrics`, `created_at`).

```bash
c() { docker compose -f infra/docker-compose.yml exec -T db psql -U aspectra "$@"; }
c -d aspectra -qc "CREATE DATABASE schema_check"
c -d schema_check -v ON_ERROR_STOP=1 -q < docs/db/schema.sql
c -d schema_check < docs/db/kiem_tra_rang_buoc.sql 2>&1 | grep -c "OK  bị từ chối"   # kỳ vọng 38
c -d aspectra -qc "DROP DATABASE schema_check"
```

## Batch và mô hình

- Lượt batch chạy trong tác vụ nền của tiến trình API (uvicorn 1 worker, khóa advisory). Quản trị viên chạy ngay bằng `POST /api/v1/admin/runs` hoặc đặt lịch bằng `PUT /api/v1/admin/runs/schedule`; lượt chạy lại toàn bộ chờ duyệt công bố (`/publish`, `/reject`).
- Mô hình: thư mục mô hình (theo `ml/MODEL_FORMAT.md`) đặt trong `models/` ở gốc repo (không commit; container đọc ở `/models`). Đăng ký thành ứng viên bằng `c register-model phobert-base-v2-s42`, rồi duyệt ở trang **Mô hình phân tích** và công bố lượt chạy lại ở **Phân tích lại và phê duyệt** (UC22, UC23; lượt chạy lại toàn bộ 8.813 đánh giá mất khoảng 12 phút trên CPU). `ACSA_PREDICTOR=phobert` phục vụ mỗi phiên bản bằng thư mục của nó; `stub` dùng mô hình giả cho mọi phiên bản (máy không có thư mục mô hình, CI).
- Đo P95 của `/analyze` trong lúc batch chạy (NF-03 < 150 ms):

  ```bash
  ANALYZE_RATE_LIMIT_PER_MINUTE=100000 docker compose -f infra/docker-compose.yml up -d --wait
  docker compose -f infra/docker-compose.yml exec backend python scripts/measure_nf03.py   # --scope all --reject-after: đo trên lượt chạy lại toàn bộ
  docker compose -f infra/docker-compose.yml up -d --wait                                   # trả giới hạn về 10/phút
  ```

## Tài khoản và xác thực

Người mua tự đăng ký (`POST /api/v1/auth/register`). Tài khoản nhân viên do quản trị viên tạo (`POST /api/v1/admin/users`, quản trị viên đặt mật khẩu ban đầu). Mật khẩu băm argon2id; token JWT gắn với một phiên trong `auth_sessions`, hiệu lực `ACCESS_TOKEN_TTL_MINUTES` (mặc định 720); đăng xuất hoặc bị khóa tài khoản thì token hết hiệu lực ngay.
