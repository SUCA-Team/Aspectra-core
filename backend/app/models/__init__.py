"""ORM models for the 25 tables of docs/db/schema.sql. Import from here so metadata is complete."""

from app.models.analysis import (
    AnalysisResult,
    AnalysisRun,
    AspectPrior,
    AspectSentiment,
    BatchSchedule,
    LabelReview,
    ModelVersion,
    ProductAspectSummary,
    RunMetric,
)
from app.models.audit import AuditLog
from app.models.base import Base, Money
from app.models.catalog import Aspect, Brand, InventoryMovement, Product
from app.models.orders import CartItem, Order, OrderItem, OrderStatusHistory, Payment
from app.models.reviews import Review, ReviewAspectFeedback, SupportTicket
from app.models.users import AuthSession, User, UserPreferenceAspect

__all__ = [
    "AnalysisResult",
    "AnalysisRun",
    "Aspect",
    "AspectPrior",
    "AspectSentiment",
    "AuditLog",
    "AuthSession",
    "Base",
    "BatchSchedule",
    "Brand",
    "CartItem",
    "InventoryMovement",
    "LabelReview",
    "ModelVersion",
    "Money",
    "Order",
    "OrderItem",
    "OrderStatusHistory",
    "Payment",
    "Product",
    "ProductAspectSummary",
    "Review",
    "RunMetric",
    "ReviewAspectFeedback",
    "SupportTicket",
    "User",
    "UserPreferenceAspect",
]
