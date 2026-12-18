-- Lược đồ CSDL Aspectra, sinh từ schema_spec.py. PostgreSQL 16.
BEGIN;
CREATE TYPE user_role AS ENUM ('buyer', 'sales_staff', 'category_manager', 'cs_agent', 'admin');
CREATE TYPE product_status AS ENUM ('active', 'discontinued');
CREATE TYPE review_source AS ENUM ('visfd', 'user');
CREATE TYPE order_status AS ENUM ('pending_payment', 'pending_confirmation', 'confirmed', 'shipping', 'delivered', 'cancelled');
CREATE TYPE payment_method AS ENUM ('cod', 'mock_online');
CREATE TYPE payment_status AS ENUM ('pending', 'succeeded', 'failed', 'refund_pending', 'refunded');
CREATE TYPE polarity AS ENUM ('positive', 'negative', 'neutral');
CREATE TYPE model_status AS ENUM ('candidate', 'active', 'retired');
CREATE TYPE run_status AS ENUM ('running', 'pending_publish', 'published', 'superseded', 'rejected', 'failed');
CREATE TYPE anomaly_flag AS ENUM ('none', 'high_negative', 'low_negative');
CREATE TYPE ticket_status AS ENUM ('open', 'in_progress', 'answered', 'closed');
CREATE TYPE label_review_status AS ENUM ('pending', 'confirmed', 'corrected');
CREATE TYPE label_review_source AS ENUM ('below_tau', 'author_correction');
CREATE TYPE moderation_status AS ENUM ('visible', 'held', 'rejected');
CREATE TYPE feedback_target AS ENUM ('product', 'seller', 'shipping', 'platform', 'irrelevant');
CREATE TYPE stock_reason AS ENUM ('order', 'order_cancel', 'restock', 'stocktake', 'damage');
CREATE TYPE monitor_metric AS ENUM ('author_correction_rate', 'label_review_correction_rate', 'below_tau_rate', 'prediction_psi', 'oov_rate', 'mean_length', 'latency_p95_ms');
CREATE TABLE users (
  id bigint GENERATED ALWAYS AS IDENTITY,
  email varchar(255) NOT NULL UNIQUE,
  password_hash varchar(255) NOT NULL,
  full_name varchar(120) NOT NULL,
  role user_role NOT NULL,
  is_active boolean DEFAULT true NOT NULL,
  preference_consent_at timestamptz,
  created_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (id),
  CHECK (email = lower(email))
);
CREATE TABLE brands (
  id int GENERATED ALWAYS AS IDENTITY,
  name varchar(60) NOT NULL UNIQUE,
  PRIMARY KEY (id)
);
CREATE TABLE aspects (
  code varchar(12),
  name_vi varchar(40) NOT NULL UNIQUE,
  sort_order smallint NOT NULL UNIQUE,
  PRIMARY KEY (code)
);
CREATE TABLE products (
  id bigint GENERATED ALWAYS AS IDENTITY,
  brand_id int NOT NULL REFERENCES brands (id),
  sku varchar(40) NOT NULL UNIQUE,
  name varchar(160) NOT NULL,
  price numeric(12,0) NOT NULL,
  description text,
  image_url text,
  images jsonb DEFAULT '[]' NOT NULL,
  specs jsonb DEFAULT '{}' NOT NULL,
  data_group char(1) NOT NULL,
  stock int DEFAULT 0 NOT NULL,
  status product_status DEFAULT 'active' NOT NULL,
  created_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (id),
  CHECK (price > 0),
  CHECK (stock >= 0),
  CHECK (data_group IN ('A', 'B')),
  CHECK (jsonb_typeof(images) = 'array')
);
CREATE INDEX products_ix0 ON products (brand_id, price);
CREATE INDEX products_ix1 ON products USING gin (specs);
CREATE TABLE auth_sessions (
  id uuid,
  user_id bigint NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  created_at timestamptz DEFAULT now() NOT NULL,
  expires_at timestamptz NOT NULL,
  revoked_at timestamptz,
  PRIMARY KEY (id),
  CHECK (expires_at > created_at)
);
CREATE INDEX auth_sessions_ix0 ON auth_sessions (user_id);
CREATE TABLE user_preference_aspects (
  user_id bigint REFERENCES users (id) ON DELETE CASCADE,
  aspect_code varchar(12) REFERENCES aspects (code) ON DELETE CASCADE,
  weight smallint DEFAULT 1 NOT NULL,
  PRIMARY KEY (user_id, aspect_code),
  CHECK (weight BETWEEN 1 AND 3)
);
CREATE TABLE audit_logs (
  id bigint GENERATED ALWAYS AS IDENTITY,
  actor_id bigint REFERENCES users (id),
  action varchar(40) NOT NULL,
  target_type varchar(40) NOT NULL,
  target_id bigint NOT NULL,
  detail jsonb,
  created_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (id)
);
CREATE INDEX audit_logs_ix0 ON audit_logs (target_type, target_id);
CREATE INDEX audit_logs_ix1 ON audit_logs (actor_id, created_at);
CREATE FUNCTION audit_logs_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'audit_logs chỉ cho phép thêm dòng (%)', TG_OP USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE TRIGGER audit_logs_no_update_delete BEFORE UPDATE OR DELETE ON audit_logs
  FOR EACH ROW EXECUTE FUNCTION audit_logs_append_only();
CREATE TRIGGER audit_logs_no_truncate BEFORE TRUNCATE ON audit_logs
  FOR EACH STATEMENT EXECUTE FUNCTION audit_logs_append_only();
CREATE TABLE cart_items (
  user_id bigint REFERENCES users (id) ON DELETE CASCADE,
  product_id bigint REFERENCES products (id) ON DELETE CASCADE,
  quantity int NOT NULL,
  added_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (user_id, product_id),
  CHECK (quantity > 0)
);
CREATE TABLE orders (
  id bigint GENERATED ALWAYS AS IDENTITY,
  code varchar(20) NOT NULL UNIQUE,
  user_id bigint NOT NULL REFERENCES users (id),
  idempotency_key uuid NOT NULL,
  status order_status NOT NULL,
  payment_method payment_method NOT NULL,
  subtotal numeric(12,0) NOT NULL,
  shipping_fee numeric(12,0) NOT NULL,
  total numeric(12,0) NOT NULL,
  recipient_name varchar(120) NOT NULL,
  phone varchar(20) NOT NULL,
  address text NOT NULL,
  note text,
  cancel_reason text,
  created_at timestamptz DEFAULT now() NOT NULL,
  updated_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (id),
  UNIQUE (user_id, idempotency_key),
  UNIQUE (id, user_id),
  CHECK (subtotal >= 0 AND shipping_fee >= 0),
  CHECK (total = subtotal + shipping_fee),
  CHECK (status <> 'cancelled' OR cancel_reason IS NOT NULL),
  CHECK (status <> 'pending_payment' OR payment_method = 'mock_online')
);
CREATE INDEX orders_ix0 ON orders (status, created_at);
CREATE INDEX orders_ix1 ON orders (user_id, created_at);
CREATE TABLE inventory_movements (
  id bigint GENERATED ALWAYS AS IDENTITY,
  product_id bigint NOT NULL REFERENCES products (id),
  quantity int NOT NULL,
  reason stock_reason NOT NULL,
  order_id bigint REFERENCES orders (id),
  actor_id bigint REFERENCES users (id),
  note text,
  created_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (id),
  CHECK (quantity <> 0),
  CHECK ((reason IN ('order', 'order_cancel')) = (order_id IS NOT NULL)),
  CHECK (reason <> 'order' OR quantity < 0),
  CHECK (reason NOT IN ('order_cancel', 'restock') OR quantity > 0),
  CHECK (reason IN ('order', 'order_cancel') OR actor_id IS NOT NULL)
);
CREATE INDEX inventory_movements_ix0 ON inventory_movements (product_id, created_at);
CREATE TABLE order_items (
  id bigint GENERATED ALWAYS AS IDENTITY,
  order_id bigint NOT NULL REFERENCES orders (id),
  product_id bigint NOT NULL REFERENCES products (id),
  product_name varchar(160) NOT NULL,
  unit_price numeric(12,0) NOT NULL,
  quantity int NOT NULL,
  PRIMARY KEY (id),
  UNIQUE (order_id, product_id),
  UNIQUE (id, product_id),
  CHECK (unit_price > 0),
  CHECK (quantity > 0)
);
CREATE TABLE reviews (
  id bigint GENERATED ALWAYS AS IDENTITY,
  product_id bigint NOT NULL REFERENCES products (id),
  order_item_id bigint UNIQUE,
  source review_source NOT NULL,
  source_ref varchar(40) UNIQUE,
  content text NOT NULL,
  star smallint NOT NULL,
  posted_at date,
  moderation_status moderation_status DEFAULT 'visible' NOT NULL,
  feedback_target feedback_target,
  created_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (id),
  CHECK (star BETWEEN 1 AND 5),
  CHECK (length(btrim(content)) > 0),
  CHECK ((source = 'visfd' AND source_ref IS NOT NULL AND order_item_id IS NULL) OR (source = 'user' AND order_item_id IS NOT NULL AND source_ref IS NULL)),
  FOREIGN KEY (order_item_id, product_id) REFERENCES order_items (id, product_id)
);
CREATE INDEX reviews_ix0 ON reviews (product_id);
CREATE TABLE support_tickets (
  id bigint GENERATED ALWAYS AS IDENTITY,
  code varchar(20) NOT NULL UNIQUE,
  user_id bigint REFERENCES users (id),
  order_id bigint,
  product_id bigint REFERENCES products (id),
  source_review_id bigint REFERENCES reviews (id),
  aspect_code varchar(12) REFERENCES aspects (code),
  topic varchar(40) NOT NULL,
  content text NOT NULL,
  contact_email varchar(255),
  status ticket_status DEFAULT 'open' NOT NULL,
  is_repeated boolean DEFAULT false NOT NULL,
  reply text,
  assignee_id bigint REFERENCES users (id),
  created_at timestamptz DEFAULT now() NOT NULL,
  answered_at timestamptz,
  PRIMARY KEY (id),
  CHECK (length(content) BETWEEN 1 AND 2000),
  CHECK (user_id IS NOT NULL OR source_review_id IS NOT NULL),
  CHECK (order_id IS NULL OR user_id IS NOT NULL),
  CHECK (user_id IS NULL OR contact_email IS NOT NULL),
  CHECK (status NOT IN ('answered', 'closed') OR (reply IS NOT NULL AND answered_at IS NOT NULL)),
  FOREIGN KEY (order_id, user_id) REFERENCES orders (id, user_id)
);
CREATE INDEX support_tickets_ix0 ON support_tickets (status, created_at);
CREATE TABLE payments (
  id bigint GENERATED ALWAYS AS IDENTITY,
  order_id bigint NOT NULL REFERENCES orders (id),
  amount numeric(12,0) NOT NULL,
  status payment_status DEFAULT 'pending' NOT NULL,
  mock_ref varchar(40) UNIQUE,
  created_at timestamptz DEFAULT now() NOT NULL,
  completed_at timestamptz,
  refunded_at timestamptz,
  refunded_by bigint REFERENCES users (id),
  refund_note text,
  PRIMARY KEY (id),
  CHECK (amount > 0),
  CHECK (status = 'pending' OR completed_at IS NOT NULL),
  CHECK ((status = 'refunded') = (refunded_at IS NOT NULL AND refunded_by IS NOT NULL))
);
CREATE UNIQUE INDEX payments_uq0 ON payments (order_id) WHERE status IN ('succeeded', 'refund_pending', 'refunded');
CREATE TABLE order_status_history (
  id bigint GENERATED ALWAYS AS IDENTITY,
  order_id bigint NOT NULL REFERENCES orders (id),
  from_status order_status,
  to_status order_status NOT NULL,
  actor_id bigint REFERENCES users (id),
  note text,
  created_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (id),
  CHECK (from_status IS DISTINCT FROM to_status)
);
CREATE INDEX order_status_history_ix0 ON order_status_history (order_id, created_at);
CREATE TABLE model_versions (
  id int GENERATED ALWAYS AS IDENTITY,
  name varchar(60) NOT NULL UNIQUE,
  encoder varchar(60) NOT NULL,
  artifact_path text NOT NULL,
  temperature real NOT NULL,
  tau real NOT NULL,
  others_threshold real NOT NULL,
  f1_aspect real,
  f1_sentiment real,
  metrics jsonb DEFAULT '{}' NOT NULL,
  status model_status DEFAULT 'candidate' NOT NULL,
  created_at timestamptz DEFAULT now() NOT NULL,
  approved_by bigint REFERENCES users (id),
  approved_at timestamptz,
  PRIMARY KEY (id),
  CHECK (temperature > 0),
  CHECK (tau BETWEEN 0 AND 1),
  CHECK (others_threshold BETWEEN 0 AND 1),
  CHECK (status = 'candidate' OR approved_at IS NOT NULL),
  CHECK (jsonb_typeof(metrics) = 'object')
);
CREATE UNIQUE INDEX model_versions_uq0 ON model_versions (status) WHERE status = 'active';
CREATE UNIQUE INDEX model_versions_uq1 ON model_versions (status) WHERE status = 'candidate';
CREATE TABLE analysis_runs (
  id bigint GENERATED ALWAYS AS IDENTITY,
  model_version_id int NOT NULL REFERENCES model_versions (id),
  full_rerun boolean DEFAULT false NOT NULL,
  triggered_by bigint REFERENCES users (id),
  started_at timestamptz DEFAULT now() NOT NULL,
  finished_at timestamptz,
  status run_status DEFAULT 'running' NOT NULL,
  published_by bigint REFERENCES users (id),
  published_at timestamptz,
  PRIMARY KEY (id),
  CHECK (status NOT IN ('published', 'superseded') OR published_at IS NOT NULL),
  CHECK (status IN ('running', 'failed') OR finished_at IS NOT NULL),
  CHECK (full_rerun OR status NOT IN ('pending_publish', 'rejected'))
);
CREATE UNIQUE INDEX analysis_runs_uq0 ON analysis_runs (status) WHERE status = 'published';
CREATE TABLE batch_schedule (
  id smallint DEFAULT 1,
  enabled boolean DEFAULT false NOT NULL,
  interval_days smallint DEFAULT 1 NOT NULL,
  run_time time DEFAULT '02:00' NOT NULL,
  next_run_at timestamptz,
  set_by bigint REFERENCES users (id),
  updated_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (id),
  CHECK (id = 1),
  CHECK (interval_days > 0),
  CHECK (NOT enabled OR next_run_at IS NOT NULL)
);
CREATE TABLE aspect_priors (
  aspect_code varchar(12) REFERENCES aspects (code),
  p_global real NOT NULL,
  c_value real NOT NULL,
  updated_at timestamptz DEFAULT now() NOT NULL,
  p_global_neg real NOT NULL,
  PRIMARY KEY (aspect_code),
  CHECK (p_global BETWEEN 0 AND 1),
  CHECK (c_value > 0),
  CHECK (p_global_neg BETWEEN 0 AND 1),
  CHECK (p_global + p_global_neg <= 1)
);
CREATE TABLE analysis_results (
  id bigint GENERATED ALWAYS AS IDENTITY,
  run_id bigint NOT NULL REFERENCES analysis_runs (id),
  review_id bigint NOT NULL REFERENCES reviews (id),
  is_others boolean NOT NULL,
  truncated boolean NOT NULL,
  PRIMARY KEY (id),
  UNIQUE (run_id, review_id)
);
CREATE INDEX analysis_results_ix0 ON analysis_results (review_id);
CREATE TABLE aspect_sentiments (
  result_id bigint REFERENCES analysis_results (id),
  aspect_code varchar(12) REFERENCES aspects (code),
  polarity polarity NOT NULL,
  confidence real NOT NULL,
  below_tau boolean NOT NULL,
  PRIMARY KEY (result_id, aspect_code),
  CHECK (confidence BETWEEN 0 AND 1)
);
CREATE INDEX aspect_sentiments_ix0 ON aspect_sentiments (aspect_code, polarity);
CREATE TABLE product_aspect_summary (
  run_id bigint REFERENCES analysis_runs (id),
  product_id bigint REFERENCES products (id),
  aspect_code varchar(12) REFERENCES aspects (code),
  n_pos int NOT NULL,
  n_neg int NOT NULL,
  n_neu int NOT NULL,
  n_total int NOT NULL,
  smoothed_score real NOT NULL,
  anomaly anomaly_flag DEFAULT 'none' NOT NULL,
  PRIMARY KEY (run_id, product_id, aspect_code),
  CHECK (n_pos >= 0 AND n_neg >= 0 AND n_neu >= 0),
  CHECK (n_total = n_pos + n_neg + n_neu),
  CHECK (smoothed_score BETWEEN 0 AND 1)
);
CREATE INDEX product_aspect_summary_ix0 ON product_aspect_summary (run_id, aspect_code, smoothed_score DESC);
CREATE TABLE label_reviews (
  result_id bigint REFERENCES analysis_results (id),
  aspect_code varchar(12) REFERENCES aspects (code),
  source label_review_source NOT NULL,
  status label_review_status DEFAULT 'pending' NOT NULL,
  corrected_polarity polarity,
  reviewer_id bigint REFERENCES users (id),
  reviewed_at timestamptz,
  PRIMARY KEY (result_id, aspect_code),
  CHECK (status <> 'corrected' OR corrected_polarity IS NOT NULL),
  CHECK ((status = 'pending') = (reviewed_at IS NULL))
);
CREATE TABLE review_aspect_feedback (
  review_id bigint REFERENCES reviews (id),
  aspect_code varchar(12) REFERENCES aspects (code),
  polarity polarity,
  model_polarity polarity,
  model_confidence real,
  created_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (review_id, aspect_code),
  CHECK (polarity IS NOT NULL OR model_polarity IS NOT NULL),
  CHECK ((model_polarity IS NULL) = (model_confidence IS NULL)),
  CHECK (model_confidence BETWEEN 0 AND 1)
);
CREATE TABLE run_metrics (
  run_id bigint REFERENCES analysis_runs (id),
  metric_code monitor_metric,
  value real NOT NULL,
  baseline real,
  threshold real,
  sample_size int NOT NULL,
  flagged boolean DEFAULT false NOT NULL,
  computed_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (run_id, metric_code),
  CHECK (sample_size >= 0),
  CHECK (value >= 0),
  CHECK (metric_code NOT IN ('author_correction_rate', 'label_review_correction_rate', 'below_tau_rate', 'oov_rate') OR value BETWEEN 0 AND 1),
  CHECK (NOT flagged OR threshold IS NOT NULL)
);
COMMIT;
