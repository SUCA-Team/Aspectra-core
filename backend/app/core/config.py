from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings, read from environment variables (and backend/.env when present)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # postgresql+psycopg://user:password@host:port/dbname
    database_url: str
    api_prefix: str = "/api/v1"

    # Auth (report 5.3.5, 5.3.7): one signed token per login, bound to an auth_sessions row,
    # so logout and account lock take effect immediately. No refresh token in the API spec.
    jwt_secret: str
    access_token_ttl_minutes: int = 720

    # ACSA model (aspectra_ml). "stub": the keyword stand-in for every model version (tests, CI,
    # machines without the model). "phobert": each model version is served from its folder,
    # models_root / model_versions.artifact_path (ml/MODEL_FORMAT.md); artifact paths starting
    # with "builtin:" (the stub version from seed-reference) still use the stand-in.
    acsa_predictor: Literal["stub", "phobert"] = "stub"
    # Model volume: /models in Docker, <repo>/models on the host.
    models_root: Path | None = None
    # VnCoreNLP jar + models; default: ml/vendor/vncorenlp on the host, /opt/vncorenlp in Docker.
    vncorenlp_dir: Path | None = None

    # UC04 step 5: every Nth recommendation slot goes to a product without enough data
    # (exploration; the report gives no ratio -> 5 = 20 %, THAY_DOI_CAN_DUA_VAO_BAO_CAO.md).
    recommend_explore_every: int = 5

    # Frontend route of the online payment page; POST /orders returns <prefix>/<payment_id>.
    mock_pay_page_prefix: str = "/thanh-toan"

    # Fixed shipping fee in VND ("phí giao hàng cố định theo cấu hình", report 5.1.3).
    shipping_fee: int = 30_000

    # UC06 /analyze: requests per minute per user (if logged in) or per IP (TC-19).
    analyze_rate_limit_per_minute: int = 10

    # Batch (UC21). Runs execute in a background task of the API process (decision 30/11/2026):
    # inference in small groups, yielding the CPU between groups so /analyze stays < 150 ms.
    batch_worker_enabled: bool = True
    batch_tick_seconds: float = 30.0
    batch_group_size: int = 16
    batch_yield_seconds: float = 0.02
    batch_timezone: str = "Asia/Ho_Chi_Minh"
    # UC23: polarity-flip rate above which a manual sample check is required (illustrative 3%).
    diff_flip_threshold: float = 0.03
    # QT-04 triggers shown on the model page (UC20, report 5.3.6): ~10% of the 7,786 training
    # reviews corrected by their authors, or this many days since the last training.
    retrain_review_target: int = 780
    retrain_after_days: int = 90

    # ModelMonitor (Bảng 5.55): starting thresholds; stored with every run_metrics row.
    monitor_min_sample_rate: int = 200  # aspects, for rates
    monitor_min_sample_psi: int = 500  # reviews
    monitor_min_sample_length: int = 200  # reviews (assumption: same as rates)
    monitor_min_sample_latency: int = 100  # /analyze requests (assumption)
    monitor_author_correction_delta: float = 0.05  # baseline + 5 points
    monitor_below_tau_baseline: float = 0.2273  # Dev, tau = 0.80 (Bảng 6.2)
    monitor_below_tau_band: float = 0.05  # outside 17.73%..27.73%
    monitor_psi_threshold: float = 0.25
    monitor_oov_factor: float = 1.5
    monitor_mean_length_rel: float = 0.30
    monitor_latency_baseline_ms: float = 121.5
    monitor_latency_threshold_ms: float = 150.0  # NF-03
    # Khoa's baseline (prediction distribution on Test) for prediction_psi; empty until delivered.
    monitoring_baseline_file: Path | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
