# Kiểm thử tải (NF-02) và toàn vẹn đơn hàng khi đồng thời (NF-07)

Kết quả dùng cho mục 7.2 của báo cáo. Chạy trên **bản sao** CSDL (`<POSTGRES_DB>_loadtest`) để dữ liệu dev không bị ảnh hưởng bởi hàng nghìn đơn hàng thử.

Locust cài ngoài dự án: `pipx install locust` (Arch: `sudo pacman -S python-pipx` nếu chưa có pipx).

```bash
cd ~/workspace/datn/aspectra
# Hàm thay cho biến: zsh không tách "$DC" thành nhiều từ như bash.
dc() { docker compose -f infra/docker-compose.yml "$@"; }
lt() { docker compose -f infra/docker-compose.yml -f infra/docker-compose.loadtest.yml "$@"; }

# 1. Tạo bản sao CSDL (làm lại từ đầu: thêm dropdb trước)
dc exec -T db sh -c 'createdb -U "$POSTGRES_USER" "${POSTGRES_DB}_loadtest" &&
  pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB" | psql -q -U "$POSTGRES_USER" "${POSTGRES_DB}_loadtest"'

# 2. Chạy Backend trên bản sao, không --reload
lt up -d --wait backend

# 3. 200 tài khoản người mua + 1 quản lý ngành hàng, nâng tồn kho
lt exec -T backend python scripts/loadtest_seed.py --buyers 200

# 4. NF-02: tăng tải trong 10 giây, rồi đo 3 phút (--reset-stats bỏ số liệu lúc tăng tải,
#    gồm cả lượt đăng nhập ban đầu của mỗi người dùng ảo)
for u in 10 50 100 200; do
  locust -f backend/loadtest/locustfile.py --host http://127.0.0.1:8000 --headless \
    -u $u -r $((u / 10 > 1 ? u / 10 : 1)) -t 190s --reset-stats \
    --csv loadtest-out/u$u --html loadtest-out/u$u.html
done

# 5. NF-07
backend/.venv/bin/python backend/loadtest/nf07.py --out loadtest-out/nf07.json

# 6. Trở lại Backend dev
dc up -d backend
```

Kịch bản NF-02 (`locustfile.py`): danh sách sản phẩm 35%, trang sản phẩm và khía cạnh 25%, đánh giá 15%, gợi ý 15%, giỏ hàng + đặt hàng COD 10%; nghỉ 1-3 giây giữa hai thao tác. `POST /analyze` không nằm trong kịch bản (giới hạn 10 lượt/phút; NF-03 đo riêng bằng `scripts/measure_nf03.py`).
