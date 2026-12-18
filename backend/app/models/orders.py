import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Money
from app.models.enums import (
    OrderStatus,
    PaymentMethod,
    PaymentStatus,
    order_status_enum,
    payment_method_enum,
    payment_status_enum,
)


class CartItem(Base):
    __tablename__ = "cart_items"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    product_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("products.id", ondelete="CASCADE"), primary_key=True
    )
    quantity: Mapped[int] = mapped_column(Integer)  # CHECK > 0
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Order(Base):
    """Only OrderService changes `status` (report 5.3.4)."""

    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key"),  # NF-07: resubmit returns same order
        UniqueConstraint("id", "user_id"),  # target of support_tickets composite FK
        Index("orders_ix0", "status", "created_at"),
        Index("orders_ix1", "user_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    idempotency_key: Mapped[uuid.UUID] = mapped_column(Uuid)
    status: Mapped[OrderStatus] = mapped_column(order_status_enum)
    payment_method: Mapped[PaymentMethod] = mapped_column(payment_method_enum)
    subtotal: Mapped[int] = mapped_column(Money)
    shipping_fee: Mapped[int] = mapped_column(Money)
    total: Mapped[int] = mapped_column(Money)  # CHECK = subtotal + shipping_fee
    recipient_name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(20))
    address: Mapped[str] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class OrderItem(Base):
    """Name and unit price are snapshots taken when the order is placed."""

    __tablename__ = "order_items"
    __table_args__ = (
        UniqueConstraint("order_id", "product_id"),
        UniqueConstraint("id", "product_id"),  # target of reviews composite FK
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    order_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("orders.id"))
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"))
    product_name: Mapped[str] = mapped_column(String(160))
    unit_price: Mapped[int] = mapped_column(Money)
    quantity: Mapped[int] = mapped_column(Integer)


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        # NF-07: at most one successful payment per order.
        Index(
            "payments_uq0",
            "order_id",
            unique=True,
            postgresql_where=text("status IN ('succeeded', 'refund_pending', 'refunded')"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    order_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("orders.id"))
    amount: Mapped[int] = mapped_column(Money)
    status: Mapped[PaymentStatus] = mapped_column(
        payment_status_enum, server_default=text("'pending'")
    )
    mock_ref: Mapped[str | None] = mapped_column(String(40), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set together when status becomes refunded (CHECK).
    refunded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    refunded_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    refund_note: Mapped[str | None] = mapped_column(Text)


class OrderStatusHistory(Base):
    __tablename__ = "order_status_history"
    __table_args__ = (Index("order_status_history_ix0", "order_id", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    order_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("orders.id"))
    from_status: Mapped[OrderStatus | None] = mapped_column(order_status_enum)
    to_status: Mapped[OrderStatus] = mapped_column(order_status_enum)
    actor_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
