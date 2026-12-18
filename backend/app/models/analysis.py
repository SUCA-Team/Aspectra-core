from datetime import datetime, time
from typing import Any

from sqlalchemy import (
    REAL,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.enums import (
    AnomalyFlag,
    LabelReviewSource,
    LabelReviewStatus,
    ModelStatus,
    MonitorMetric,
    Polarity,
    RunStatus,
    anomaly_flag_enum,
    label_review_source_enum,
    label_review_status_enum,
    model_status_enum,
    monitor_metric_enum,
    polarity_enum,
    run_status_enum,
)


class ModelVersion(Base):
    __tablename__ = "model_versions"
    __table_args__ = (
        # Exactly one active model at a time.
        Index(
            "model_versions_uq0",
            "status",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        # At most one candidate at a time.
        Index(
            "model_versions_uq1",
            "status",
            unique=True,
            postgresql_where=text("status = 'candidate'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, Identity(always=True), primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    encoder: Mapped[str] = mapped_column(String(60))
    artifact_path: Mapped[str] = mapped_column(Text)  # folder in the model volume
    temperature: Mapped[float] = mapped_column(REAL)  # calibration T
    tau: Mapped[float] = mapped_column(REAL)  # confidence threshold τ
    others_threshold: Mapped[float] = mapped_column(REAL)
    f1_aspect: Mapped[float | None] = mapped_column(REAL)
    f1_sentiment: Mapped[float | None] = mapped_column(REAL)
    # per_aspect_f1, ece, bootstrap (UC20, UC22). CHECK jsonb_typeof = object.
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    status: Mapped[ModelStatus] = mapped_column(
        model_status_enum, server_default=text("'candidate'")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    approved_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AnalysisRun(Base):
    """A batch run. Scheduled runs publish at once; full reruns go through two approvals."""

    __tablename__ = "analysis_runs"
    __table_args__ = (
        # Exactly one published run: the UI always reads this one.
        Index(
            "analysis_runs_uq0",
            "status",
            unique=True,
            postgresql_where=text("status = 'published'"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    model_version_id: Mapped[int] = mapped_column(Integer, ForeignKey("model_versions.id"))
    full_rerun: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    triggered_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[RunStatus] = mapped_column(run_status_enum, server_default=text("'running'"))
    published_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AspectPrior(Base):
    """Global positive/negative rate per aspect (Train labels) and smoothing constant C (= 8)."""

    __tablename__ = "aspect_priors"

    aspect_code: Mapped[str] = mapped_column(
        String(12), ForeignKey("aspects.code"), primary_key=True
    )
    p_global: Mapped[float] = mapped_column(REAL)  # global positive rate (Train)
    c_value: Mapped[float] = mapped_column(REAL)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    p_global_neg: Mapped[float] = mapped_column(REAL)  # global negative rate (Train), for IQR


class AnalysisResult(Base):
    __tablename__ = "analysis_results"
    __table_args__ = (
        UniqueConstraint("run_id", "review_id"),
        Index("analysis_results_ix0", "review_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    run_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("analysis_runs.id"))
    review_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("reviews.id"))
    is_others: Mapped[bool] = mapped_column(Boolean)
    truncated: Mapped[bool] = mapped_column(Boolean)


class AspectSentiment(Base):
    __tablename__ = "aspect_sentiments"
    __table_args__ = (Index("aspect_sentiments_ix0", "aspect_code", "polarity"),)

    result_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("analysis_results.id"), primary_key=True
    )
    aspect_code: Mapped[str] = mapped_column(
        String(12), ForeignKey("aspects.code"), primary_key=True
    )
    polarity: Mapped[Polarity] = mapped_column(polarity_enum)
    confidence: Mapped[float] = mapped_column(REAL)
    below_tau: Mapped[bool] = mapped_column(Boolean)


class ProductAspectSummary(Base):
    __tablename__ = "product_aspect_summary"

    run_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("analysis_runs.id"), primary_key=True
    )
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), primary_key=True)
    aspect_code: Mapped[str] = mapped_column(
        String(12), ForeignKey("aspects.code"), primary_key=True
    )
    n_pos: Mapped[int] = mapped_column(Integer)
    n_neg: Mapped[int] = mapped_column(Integer)
    n_neu: Mapped[int] = mapped_column(Integer)
    n_total: Mapped[int] = mapped_column(Integer)  # CHECK = n_pos + n_neg + n_neu
    smoothed_score: Mapped[float] = mapped_column(REAL)
    anomaly: Mapped[AnomalyFlag] = mapped_column(anomaly_flag_enum, server_default=text("'none'"))


Index(
    "product_aspect_summary_ix0",
    ProductAspectSummary.run_id,
    ProductAspectSummary.aspect_code,
    ProductAspectSummary.smoothed_score.desc(),
)


class LabelReview(Base):
    """GĐ2: chưa dùng (rà soát nhãn, S3)."""

    __tablename__ = "label_reviews"

    result_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("analysis_results.id"), primary_key=True
    )
    aspect_code: Mapped[str] = mapped_column(
        String(12), ForeignKey("aspects.code"), primary_key=True
    )
    source: Mapped[LabelReviewSource] = mapped_column(label_review_source_enum)
    status: Mapped[LabelReviewStatus] = mapped_column(
        label_review_status_enum, server_default=text("'pending'")
    )
    corrected_polarity: Mapped[Polarity | None] = mapped_column(polarity_enum)
    reviewer_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RunMetric(Base):
    """Monitoring metric computed by ModelMonitor at the end of a batch run (Bảng 5.55).

    threshold/baseline are stored per row; below the minimum sample size threshold is NULL
    and flagged is false ("chưa đủ mẫu").
    """

    __tablename__ = "run_metrics"

    run_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("analysis_runs.id"), primary_key=True
    )
    metric_code: Mapped[MonitorMetric] = mapped_column(monitor_metric_enum, primary_key=True)
    value: Mapped[float] = mapped_column(REAL)
    baseline: Mapped[float | None] = mapped_column(REAL)
    threshold: Mapped[float | None] = mapped_column(REAL)
    sample_size: Mapped[int] = mapped_column(Integer)
    flagged: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class BatchSchedule(Base):
    """Batch schedule set by the system admin (UC21). Exactly one row (CHECK id = 1).

    run_time is Vietnam local time; scheduled runs record triggered_by = set_by.
    """

    __tablename__ = "batch_schedule"

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, server_default=text("1"))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    interval_days: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))
    run_time: Mapped[time] = mapped_column(Time, server_default=text("'02:00'"))
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    set_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
