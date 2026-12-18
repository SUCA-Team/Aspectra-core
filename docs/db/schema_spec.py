# -*- coding: utf-8 -*-
"""Nguồn duy nhất của lược đồ CSDL Aspectra: sinh ra schema.sql và các sơ đồ ERD (Graphviz)."""

ENUMS = {
    "user_role": ["buyer", "sales_staff", "category_manager", "cs_agent", "admin"],
    "product_status": ["active", "discontinued"],
    "review_source": ["visfd", "user"],
    "order_status": ["pending_payment", "pending_confirmation", "confirmed", "shipping", "delivered", "cancelled"],
    "payment_method": ["cod", "mock_online"],
    "payment_status": ["pending", "succeeded", "failed", "refund_pending", "refunded"],
    "polarity": ["positive", "negative", "neutral"],
    "model_status": ["candidate", "active", "retired"],
    "run_status": ["running", "pending_publish", "published", "superseded", "rejected", "failed"],
    "anomaly_flag": ["none", "high_negative", "low_negative"],
    "ticket_status": ["open", "in_progress", "answered", "closed"],
    "label_review_status": ["pending", "confirmed", "corrected"],
    "label_review_source": ["below_tau", "author_correction"],
    "moderation_status": ["visible", "held", "rejected"],
    "feedback_target": ["product", "seller", "shipping", "platform", "irrelevant"],
    "stock_reason": ["order", "order_cancel", "restock", "stocktake", "damage"],
    "monitor_metric": ["author_correction_rate", "label_review_correction_rate", "below_tau_rate", "prediction_psi",
                       "oov_rate", "mean_length", "latency_p95_ms"],
}
# Kiểu liệt kê chỉ dùng ở Giai đoạn 2 (vẽ xám trên sơ đồ)
ENUMS_GD2 = {"ticket_status", "label_review_status", "label_review_source", "moderation_status", "feedback_target"}

# Cột: (tên, kiểu, cờ, tham chiếu). Cờ: P = khóa chính, N = NOT NULL, U = duy nhất một cột,
# G = cột thuộc Giai đoạn 2 (vẽ chữ xám).
# Tham chiếu "bảng.cột" tạo khóa ngoại một cột. Khóa ngoại phức hợp ghi trong "fks".
T = []
def table(name, area, cols, gd2=False, pk=None, uniques=(), checks=(), fks=(), indexes=(), note="", extra_sql=""):
    T.append(dict(name=name, area=area, cols=cols, gd2=gd2, pk=pk, uniques=list(uniques),
                  checks=list(checks), fks=list(fks), indexes=list(indexes), note=note, extra_sql=extra_sql))

ID = ("id", "bigint GENERATED ALWAYS AS IDENTITY", "PN", None)
NOW = "timestamptz NOT_NULL_DEFAULT"

# ---------- Tài khoản ----------
table("users", "account", [
    ID,
    ("email", "varchar(255)", "NU", None),
    ("password_hash", "varchar(255)", "N", None),
    ("full_name", "varchar(120)", "N", None),
    ("role", "user_role", "N", None),
    ("is_active", "boolean DEFAULT true", "N", None),
    ("preference_consent_at", "timestamptz", "", None),
    ("created_at", "timestamptz DEFAULT now()", "N", None)],
    checks=["email = lower(email)"])
table("auth_sessions", "account", [
    ("id", "uuid", "PN", None),
    ("user_id", "bigint", "N", "users.id"),
    ("created_at", "timestamptz DEFAULT now()", "N", None),
    ("expires_at", "timestamptz", "N", None),
    ("revoked_at", "timestamptz", "", None)],
    checks=["expires_at > created_at"], indexes=["(user_id)"])
table("user_preference_aspects", "account", [
    ("user_id", "bigint", "PN", "users.id"),
    ("aspect_code", "varchar(12)", "PN", "aspects.code"),
    ("weight", "smallint DEFAULT 1", "N", None)],
    gd2=True, pk=["user_id", "aspect_code"], checks=["weight BETWEEN 1 AND 3"])
table("audit_logs", "account", [
    ID,
    ("actor_id", "bigint", "", "users.id"),
    ("action", "varchar(40)", "N", None),
    ("target_type", "varchar(40)", "N", None),
    ("target_id", "bigint", "N", None),
    ("detail", "jsonb", "", None),
    ("created_at", "timestamptz DEFAULT now()", "N", None)],
    indexes=["(target_type, target_id)", "(actor_id, created_at)"],
    note="Chỉ thêm dòng: trigger chặn UPDATE, DELETE và TRUNCATE.",
    extra_sql="""CREATE FUNCTION audit_logs_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'audit_logs chỉ cho phép thêm dòng (%)', TG_OP USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE TRIGGER audit_logs_no_update_delete BEFORE UPDATE OR DELETE ON audit_logs
  FOR EACH ROW EXECUTE FUNCTION audit_logs_append_only();
CREATE TRIGGER audit_logs_no_truncate BEFORE TRUNCATE ON audit_logs
  FOR EACH STATEMENT EXECUTE FUNCTION audit_logs_append_only();""")

# ---------- Danh mục và đánh giá ----------
table("brands", "catalog", [
    ("id", "int GENERATED ALWAYS AS IDENTITY", "PN", None),
    ("name", "varchar(60)", "NU", None)])
table("products", "catalog", [
    ID,
    ("brand_id", "int", "N", "brands.id"),
    ("sku", "varchar(40)", "NU", None),
    ("name", "varchar(160)", "N", None),
    ("price", "numeric(12,0)", "N", None),
    ("description", "text", "", None),
    ("image_url", "text", "", None),
    ("images", "jsonb DEFAULT '[]'", "N", None),
    ("specs", "jsonb DEFAULT '{}'", "N", None),
    ("data_group", "char(1)", "N", None),
    ("stock", "int DEFAULT 0", "N", None),
    ("status", "product_status DEFAULT 'active'", "N", None),
    ("created_at", "timestamptz DEFAULT now()", "N", None)],
    checks=["price > 0", "stock >= 0", "data_group IN ('A', 'B')", "jsonb_typeof(images) = 'array'"],
    indexes=["(brand_id, price)", "USING gin (specs)"])
table("inventory_movements", "catalog", [
    ID,
    ("product_id", "bigint", "N", "products.id"),
    ("quantity", "int", "N", None),
    ("reason", "stock_reason", "N", None),
    ("order_id", "bigint", "", "orders.id"),
    ("actor_id", "bigint", "", "users.id"),
    ("note", "text", "", None),
    ("created_at", "timestamptz DEFAULT now()", "N", None)],
    checks=["quantity <> 0",
            "(reason IN ('order', 'order_cancel')) = (order_id IS NOT NULL)",
            "reason <> 'order' OR quantity < 0",
            "reason NOT IN ('order_cancel', 'restock') OR quantity > 0",
            "reason IN ('order', 'order_cancel') OR actor_id IS NOT NULL"],
    indexes=["(product_id, created_at)"],
    note="Mỗi thay đổi tồn kho một dòng: số lượng có dấu, lý do và người thực hiện; điều chỉnh tay bắt buộc có người thực hiện.")
table("aspects", "catalog", [
    ("code", "varchar(12)", "PN", None),
    ("name_vi", "varchar(40)", "NU", None),
    ("sort_order", "smallint", "NU", None)])
table("reviews", "catalog", [
    ID,
    ("product_id", "bigint", "N", "products.id"),
    ("order_item_id", "bigint", "U", None),
    ("source", "review_source", "N", None),
    ("source_ref", "varchar(40)", "U", None),
    ("content", "text", "N", None),
    ("star", "smallint", "N", None),
    ("posted_at", "date", "", None),
    ("moderation_status", "moderation_status DEFAULT 'visible'", "NG", None),
    ("feedback_target", "feedback_target", "G", None),
    ("created_at", "timestamptz DEFAULT now()", "N", None)],
    checks=["star BETWEEN 1 AND 5", "length(btrim(content)) > 0",
            "(source = 'visfd' AND source_ref IS NOT NULL AND order_item_id IS NULL) OR (source = 'user' AND order_item_id IS NOT NULL AND source_ref IS NULL)"],
    fks=[(["order_item_id", "product_id"], "order_items", ["id", "product_id"])],
    indexes=["(product_id)"],
    note="Khóa ngoại phức hợp (order_item_id, product_id) bảo đảm đánh giá gắn đúng sản phẩm của dòng đơn.")
table("support_tickets", "catalog", [
    ID,
    ("code", "varchar(20)", "NU", None),
    ("user_id", "bigint", "", "users.id"),
    ("order_id", "bigint", "", None),
    ("product_id", "bigint", "", "products.id"),
    ("source_review_id", "bigint", "", "reviews.id"),
    ("aspect_code", "varchar(12)", "", "aspects.code"),
    ("topic", "varchar(40)", "N", None),
    ("content", "text", "N", None),
    ("contact_email", "varchar(255)", "", None),
    ("status", "ticket_status DEFAULT 'open'", "N", None),
    ("is_repeated", "boolean DEFAULT false", "N", None),
    ("reply", "text", "", None),
    ("assignee_id", "bigint", "", "users.id"),
    ("created_at", "timestamptz DEFAULT now()", "N", None),
    ("answered_at", "timestamptz", "", None)],
    gd2=True,
    checks=["length(content) BETWEEN 1 AND 2000",
            "user_id IS NOT NULL OR source_review_id IS NOT NULL",
            "order_id IS NULL OR user_id IS NOT NULL",
            "user_id IS NULL OR contact_email IS NOT NULL",
            "status NOT IN ('answered', 'closed') OR (reply IS NOT NULL AND answered_at IS NOT NULL)"],
    fks=[(["order_id", "user_id"], "orders", ["id", "user_id"])],
    indexes=["(status, created_at)"],
    note="Khóa ngoại phức hợp (order_id, user_id) bảo đảm đơn được nêu thuộc chính người gửi; yêu cầu do hệ thống mở từ một đánh giá có source_review_id.")

# ---------- Mua bán ----------
table("cart_items", "sales", [
    ("user_id", "bigint", "PN", "users.id"),
    ("product_id", "bigint", "PN", "products.id"),
    ("quantity", "int", "N", None),
    ("added_at", "timestamptz DEFAULT now()", "N", None)],
    pk=["user_id", "product_id"], checks=["quantity > 0"])
table("orders", "sales", [
    ID,
    ("code", "varchar(20)", "NU", None),
    ("user_id", "bigint", "N", "users.id"),
    ("idempotency_key", "uuid", "N", None),
    ("status", "order_status", "N", None),
    ("payment_method", "payment_method", "N", None),
    ("subtotal", "numeric(12,0)", "N", None),
    ("shipping_fee", "numeric(12,0)", "N", None),
    ("total", "numeric(12,0)", "N", None),
    ("recipient_name", "varchar(120)", "N", None),
    ("phone", "varchar(20)", "N", None),
    ("address", "text", "N", None),
    ("note", "text", "", None),
    ("cancel_reason", "text", "", None),
    ("created_at", "timestamptz DEFAULT now()", "N", None),
    ("updated_at", "timestamptz DEFAULT now()", "N", None)],
    uniques=[["user_id", "idempotency_key"], ["id", "user_id"]],
    checks=["subtotal >= 0 AND shipping_fee >= 0", "total = subtotal + shipping_fee",
            "status <> 'cancelled' OR cancel_reason IS NOT NULL",
            "status <> 'pending_payment' OR payment_method = 'mock_online'"],
    indexes=["(status, created_at)", "(user_id, created_at)"])
table("order_items", "sales", [
    ID,
    ("order_id", "bigint", "N", "orders.id"),
    ("product_id", "bigint", "N", "products.id"),
    ("product_name", "varchar(160)", "N", None),
    ("unit_price", "numeric(12,0)", "N", None),
    ("quantity", "int", "N", None)],
    uniques=[["order_id", "product_id"], ["id", "product_id"]],
    checks=["unit_price > 0", "quantity > 0"])
table("payments", "sales", [
    ID,
    ("order_id", "bigint", "N", "orders.id"),
    ("amount", "numeric(12,0)", "N", None),
    ("status", "payment_status DEFAULT 'pending'", "N", None),
    ("mock_ref", "varchar(40)", "U", None),
    ("created_at", "timestamptz DEFAULT now()", "N", None),
    ("completed_at", "timestamptz", "", None),
    ("refunded_at", "timestamptz", "", None),
    ("refunded_by", "bigint", "", "users.id"),
    ("refund_note", "text", "", None)],
    checks=["amount > 0", "status = 'pending' OR completed_at IS NOT NULL",
            "(status = 'refunded') = (refunded_at IS NOT NULL AND refunded_by IS NOT NULL)"],
    indexes=["UNIQUE (order_id) WHERE status IN ('succeeded', 'refund_pending', 'refunded')"],
    note="Chỉ mục duy nhất một phần: mỗi đơn có tối đa một lần thanh toán thành công, kể cả khi đã chuyển sang cần hoàn tiền hoặc đã hoàn tiền.")
table("order_status_history", "sales", [
    ID,
    ("order_id", "bigint", "N", "orders.id"),
    ("from_status", "order_status", "", None),
    ("to_status", "order_status", "N", None),
    ("actor_id", "bigint", "", "users.id"),
    ("note", "text", "", None),
    ("created_at", "timestamptz DEFAULT now()", "N", None)],
    checks=["from_status IS DISTINCT FROM to_status"], indexes=["(order_id, created_at)"])

# ---------- Phân tích ----------
table("model_versions", "analysis", [
    ("id", "int GENERATED ALWAYS AS IDENTITY", "PN", None),
    ("name", "varchar(60)", "NU", None),
    ("encoder", "varchar(60)", "N", None),
    ("artifact_path", "text", "N", None),
    ("temperature", "real", "N", None),
    ("tau", "real", "N", None),
    ("others_threshold", "real", "N", None),
    ("f1_aspect", "real", "", None),
    ("f1_sentiment", "real", "", None),
    ("metrics", "jsonb DEFAULT '{}'", "N", None),
    ("status", "model_status DEFAULT 'candidate'", "N", None),
    ("created_at", "timestamptz DEFAULT now()", "N", None),
    ("approved_by", "bigint", "", "users.id"),
    ("approved_at", "timestamptz", "", None)],
    checks=["temperature > 0", "tau BETWEEN 0 AND 1", "others_threshold BETWEEN 0 AND 1",
            "status = 'candidate' OR approved_at IS NOT NULL", "jsonb_typeof(metrics) = 'object'"],
    indexes=["UNIQUE (status) WHERE status = 'active'", "UNIQUE (status) WHERE status = 'candidate'"],
    note="Hai chỉ mục duy nhất một phần: tại mỗi thời điểm có đúng một mô hình đang hoạt động và tối đa một ứng viên.")
table("analysis_runs", "analysis", [
    ID,
    ("model_version_id", "int", "N", "model_versions.id"),
    ("full_rerun", "boolean DEFAULT false", "N", None),
    ("triggered_by", "bigint", "", "users.id"),
    ("started_at", "timestamptz DEFAULT now()", "N", None),
    ("finished_at", "timestamptz", "", None),
    ("status", "run_status DEFAULT 'running'", "N", None),
    ("published_by", "bigint", "", "users.id"),
    ("published_at", "timestamptz", "", None)],
    checks=["status NOT IN ('published', 'superseded') OR published_at IS NOT NULL",
            "status IN ('running', 'failed') OR finished_at IS NOT NULL",
            "full_rerun OR status NOT IN ('pending_publish', 'rejected')"],
    indexes=["UNIQUE (status) WHERE status = 'published'"],
    note="Tại mỗi thời điểm có đúng một lượt chạy được công bố; lượt cũ chuyển sang superseded. Lượt theo lịch (full_rerun = false) công bố ngay, không qua chờ duyệt.")
table("batch_schedule", "analysis", [
    ("id", "smallint DEFAULT 1", "PN", None),
    ("enabled", "boolean DEFAULT false", "N", None),
    ("interval_days", "smallint DEFAULT 1", "N", None),
    ("run_time", "time DEFAULT '02:00'", "N", None),
    ("next_run_at", "timestamptz", "", None),
    ("set_by", "bigint", "", "users.id"),
    ("updated_at", "timestamptz DEFAULT now()", "N", None)],
    checks=["id = 1", "interval_days > 0", "NOT enabled OR next_run_at IS NOT NULL"],
    note="Lịch chạy batch do quản trị viên đặt (UC21); bảng chỉ có một dòng. Lượt theo lịch ghi triggered_by = set_by.")
table("aspect_priors", "analysis", [
    ("aspect_code", "varchar(12)", "PN", "aspects.code"),
    ("p_global", "real", "N", None),
    ("c_value", "real", "N", None),
    ("updated_at", "timestamptz DEFAULT now()", "N", None),
    ("p_global_neg", "real", "N", None)],
    checks=["p_global BETWEEN 0 AND 1", "c_value > 0", "p_global_neg BETWEEN 0 AND 1", "p_global + p_global_neg <= 1"],
    note="P_global (tỉ lệ khen) và P_global_neg (tỉ lệ chê) đo trên tập huấn luyện; C là tham số làm mịn. Điểm chê đã làm mịn dùng P_global_neg.")
table("analysis_results", "analysis", [
    ID,
    ("run_id", "bigint", "N", "analysis_runs.id"),
    ("review_id", "bigint", "N", "reviews.id"),
    ("is_others", "boolean", "N", None),
    ("truncated", "boolean", "N", None)],
    uniques=[["run_id", "review_id"]], indexes=["(review_id)"])
table("aspect_sentiments", "analysis", [
    ("result_id", "bigint", "PN", "analysis_results.id"),
    ("aspect_code", "varchar(12)", "PN", "aspects.code"),
    ("polarity", "polarity", "N", None),
    ("confidence", "real", "N", None),
    ("below_tau", "boolean", "N", None)],
    pk=["result_id", "aspect_code"], checks=["confidence BETWEEN 0 AND 1"],
    indexes=["(aspect_code, polarity)"])
table("product_aspect_summary", "analysis", [
    ("run_id", "bigint", "PN", "analysis_runs.id"),
    ("product_id", "bigint", "PN", "products.id"),
    ("aspect_code", "varchar(12)", "PN", "aspects.code"),
    ("n_pos", "int", "N", None),
    ("n_neg", "int", "N", None),
    ("n_neu", "int", "N", None),
    ("n_total", "int", "N", None),
    ("smoothed_score", "real", "N", None),
    ("anomaly", "anomaly_flag DEFAULT 'none'", "N", None)],
    pk=["run_id", "product_id", "aspect_code"],
    checks=["n_pos >= 0 AND n_neg >= 0 AND n_neu >= 0", "n_total = n_pos + n_neg + n_neu",
            "smoothed_score BETWEEN 0 AND 1"],
    indexes=["(run_id, aspect_code, smoothed_score DESC)"])
table("label_reviews", "analysis", [
    ("result_id", "bigint", "PN", "analysis_results.id"),
    ("aspect_code", "varchar(12)", "PN", "aspects.code"),
    ("source", "label_review_source", "N", None),
    ("status", "label_review_status DEFAULT 'pending'", "N", None),
    ("corrected_polarity", "polarity", "", None),
    ("reviewer_id", "bigint", "", "users.id"),
    ("reviewed_at", "timestamptz", "", None)],
    gd2=True, pk=["result_id", "aspect_code"],
    checks=["status <> 'corrected' OR corrected_polarity IS NOT NULL",
            "(status = 'pending') = (reviewed_at IS NULL)"],
    note="Khóa ngoại tới analysis_results và aspects (không tới aspect_sentiments) vì người viết có thể thêm khía cạnh mô hình bỏ sót.")
table("review_aspect_feedback", "analysis", [
    ("review_id", "bigint", "PN", "reviews.id"),
    ("aspect_code", "varchar(12)", "PN", "aspects.code"),
    ("polarity", "polarity", "", None),
    ("model_polarity", "polarity", "", None),
    ("model_confidence", "real", "", None),
    ("created_at", "timestamptz DEFAULT now()", "N", None)],
    pk=["review_id", "aspect_code"],
    checks=["polarity IS NOT NULL OR model_polarity IS NOT NULL",
            "(model_polarity IS NULL) = (model_confidence IS NULL)",
            "model_confidence BETWEEN 0 AND 1"],
    note="Phần người viết sửa, tách khỏi nhãn của mô hình. polarity rỗng: người viết bỏ khía cạnh; model_polarity rỗng: khía cạnh người viết thêm.")

table("run_metrics", "analysis", [
    ("run_id", "bigint", "PN", "analysis_runs.id"),
    ("metric_code", "monitor_metric", "PN", None),
    ("value", "real", "N", None),
    ("baseline", "real", "", None),
    ("threshold", "real", "", None),
    ("sample_size", "int", "N", None),
    ("flagged", "boolean DEFAULT false", "N", None),
    ("computed_at", "timestamptz DEFAULT now()", "N", None)],
    pk=["run_id", "metric_code"],
    checks=["sample_size >= 0", "value >= 0",
            "metric_code NOT IN ('author_correction_rate', 'label_review_correction_rate', 'below_tau_rate', 'oov_rate') OR value BETWEEN 0 AND 1",
            "NOT flagged OR threshold IS NOT NULL"],
    note="Chỉ số theo dõi mô hình, tính ở cuối mỗi lượt batch. Cờ flagged bật khi chỉ số vượt ngưỡng; ngưỡng lưu cùng dòng để biết dòng được đánh giá theo ngưỡng nào.")

BY = {t["name"]: t for t in T}
AREAS = {"account": "Tài khoản", "catalog": "Danh mục và đánh giá", "sales": "Mua bán", "analysis": "Phân tích"}
