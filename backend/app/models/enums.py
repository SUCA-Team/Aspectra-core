"""The 17 enum types of schema.sql. Types already exist in the database (create_type=False)."""

from enum import StrEnum

from sqlalchemy.dialects.postgresql import ENUM


class UserRole(StrEnum):
    BUYER = "buyer"
    SALES_STAFF = "sales_staff"
    CATEGORY_MANAGER = "category_manager"
    CS_AGENT = "cs_agent"
    ADMIN = "admin"


class ProductStatus(StrEnum):
    ACTIVE = "active"
    DISCONTINUED = "discontinued"


class ReviewSource(StrEnum):
    VISFD = "visfd"
    USER = "user"


class OrderStatus(StrEnum):
    PENDING_PAYMENT = "pending_payment"
    PENDING_CONFIRMATION = "pending_confirmation"
    CONFIRMED = "confirmed"
    SHIPPING = "shipping"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


class PaymentMethod(StrEnum):
    COD = "cod"
    MOCK_ONLINE = "mock_online"


class PaymentStatus(StrEnum):
    PENDING = "pending"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    REFUND_PENDING = "refund_pending"
    REFUNDED = "refunded"


class Polarity(StrEnum):
    POSITIVE = "positive"
    NEGATIVE = "negative"
    NEUTRAL = "neutral"


class ModelStatus(StrEnum):
    CANDIDATE = "candidate"
    ACTIVE = "active"
    RETIRED = "retired"


class RunStatus(StrEnum):
    RUNNING = "running"
    PENDING_PUBLISH = "pending_publish"
    PUBLISHED = "published"
    SUPERSEDED = "superseded"
    REJECTED = "rejected"
    FAILED = "failed"


class AnomalyFlag(StrEnum):
    NONE = "none"
    HIGH_NEGATIVE = "high_negative"
    LOW_NEGATIVE = "low_negative"


class TicketStatus(StrEnum):  # GĐ2
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    ANSWERED = "answered"
    CLOSED = "closed"


class LabelReviewStatus(StrEnum):  # GĐ2
    PENDING = "pending"
    CONFIRMED = "confirmed"
    CORRECTED = "corrected"


class LabelReviewSource(StrEnum):  # GĐ2
    BELOW_TAU = "below_tau"
    AUTHOR_CORRECTION = "author_correction"


class ModerationStatus(StrEnum):  # GĐ2 column reviews.moderation_status
    VISIBLE = "visible"
    HELD = "held"
    REJECTED = "rejected"


class FeedbackTarget(StrEnum):  # GĐ2 column reviews.feedback_target
    PRODUCT = "product"
    SELLER = "seller"
    SHIPPING = "shipping"
    PLATFORM = "platform"
    IRRELEVANT = "irrelevant"


class StockReason(StrEnum):
    ORDER = "order"
    ORDER_CANCEL = "order_cancel"
    RESTOCK = "restock"
    STOCKTAKE = "stocktake"
    DAMAGE = "damage"


class MonitorMetric(StrEnum):
    """Model monitoring metrics (report Bảng 5.55). label_review_correction_rate is GĐ2."""

    AUTHOR_CORRECTION_RATE = "author_correction_rate"
    LABEL_REVIEW_CORRECTION_RATE = "label_review_correction_rate"
    BELOW_TAU_RATE = "below_tau_rate"
    PREDICTION_PSI = "prediction_psi"
    OOV_RATE = "oov_rate"
    MEAN_LENGTH = "mean_length"
    LATENCY_P95_MS = "latency_p95_ms"


def pg_enum(enum_cls: type[StrEnum], name: str) -> ENUM:
    """Map a StrEnum to an existing PostgreSQL enum type, storing the .value strings."""
    return ENUM(
        enum_cls,
        name=name,
        create_type=False,
        values_callable=lambda e: [m.value for m in e],
    )


user_role_enum = pg_enum(UserRole, "user_role")
product_status_enum = pg_enum(ProductStatus, "product_status")
review_source_enum = pg_enum(ReviewSource, "review_source")
order_status_enum = pg_enum(OrderStatus, "order_status")
payment_method_enum = pg_enum(PaymentMethod, "payment_method")
payment_status_enum = pg_enum(PaymentStatus, "payment_status")
polarity_enum = pg_enum(Polarity, "polarity")
model_status_enum = pg_enum(ModelStatus, "model_status")
run_status_enum = pg_enum(RunStatus, "run_status")
anomaly_flag_enum = pg_enum(AnomalyFlag, "anomaly_flag")
ticket_status_enum = pg_enum(TicketStatus, "ticket_status")
label_review_status_enum = pg_enum(LabelReviewStatus, "label_review_status")
label_review_source_enum = pg_enum(LabelReviewSource, "label_review_source")
moderation_status_enum = pg_enum(ModerationStatus, "moderation_status")
feedback_target_enum = pg_enum(FeedbackTarget, "feedback_target")
stock_reason_enum = pg_enum(StockReason, "stock_reason")
monitor_metric_enum = pg_enum(MonitorMetric, "monitor_metric")
