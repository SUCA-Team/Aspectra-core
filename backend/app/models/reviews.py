from datetime import date, datetime

from sqlalchemy import (
    REAL,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    SmallInteger,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.enums import (
    FeedbackTarget,
    ModerationStatus,
    Polarity,
    ReviewSource,
    TicketStatus,
    feedback_target_enum,
    moderation_status_enum,
    polarity_enum,
    review_source_enum,
    ticket_status_enum,
)


class Review(Base):
    """source = visfd → source_ref set (dataset + original row); source = user → order_item_id."""

    __tablename__ = "reviews"
    __table_args__ = (
        # A user review must belong to an order line of the same product.
        ForeignKeyConstraint(
            ["order_item_id", "product_id"], ["order_items.id", "order_items.product_id"]
        ),
        Index("reviews_ix0", "product_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"))
    order_item_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    source: Mapped[ReviewSource] = mapped_column(review_source_enum)
    source_ref: Mapped[str | None] = mapped_column(String(40), unique=True)
    content: Mapped[str] = mapped_column(Text)
    star: Mapped[int] = mapped_column(SmallInteger)  # CHECK 1..5
    posted_at: Mapped[date | None] = mapped_column(Date)
    # GĐ2 columns: kept at their defaults in GĐ1.
    moderation_status: Mapped[ModerationStatus] = mapped_column(
        moderation_status_enum, server_default=text("'visible'")
    )
    feedback_target: Mapped[FeedbackTarget | None] = mapped_column(feedback_target_enum)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ReviewAspectFeedback(Base):
    """Author's one-time confirmation/correction, kept apart from model labels.

    polarity NULL = author removed the aspect; model_polarity NULL = author added it.
    """

    __tablename__ = "review_aspect_feedback"

    review_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("reviews.id"), primary_key=True)
    aspect_code: Mapped[str] = mapped_column(
        String(12), ForeignKey("aspects.code"), primary_key=True
    )
    polarity: Mapped[Polarity | None] = mapped_column(polarity_enum)
    model_polarity: Mapped[Polarity | None] = mapped_column(polarity_enum)
    model_confidence: Mapped[float | None] = mapped_column(REAL)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SupportTicket(Base):
    """GĐ2: chưa dùng (yêu cầu hỗ trợ, S4)."""

    __tablename__ = "support_tickets"
    __table_args__ = (
        ForeignKeyConstraint(["order_id", "user_id"], ["orders.id", "orders.user_id"]),
        Index("support_tickets_ix0", "status", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    user_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    order_id: Mapped[int | None] = mapped_column(BigInteger)
    product_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("products.id"))
    source_review_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("reviews.id"))
    aspect_code: Mapped[str | None] = mapped_column(String(12), ForeignKey("aspects.code"))
    topic: Mapped[str] = mapped_column(String(40))
    content: Mapped[str] = mapped_column(Text)
    contact_email: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[TicketStatus] = mapped_column(ticket_status_enum, server_default=text("'open'"))
    is_repeated: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    reply: Mapped[str | None] = mapped_column(Text)
    assignee_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
