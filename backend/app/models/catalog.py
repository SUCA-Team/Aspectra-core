from datetime import datetime
from typing import Any

from sqlalchemy import (
    CHAR,
    BigInteger,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Money
from app.models.enums import ProductStatus, StockReason, product_status_enum, stock_reason_enum


class Brand(Base):
    __tablename__ = "brands"

    id: Mapped[int] = mapped_column(Integer, Identity(always=True), primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)


class Aspect(Base):
    __tablename__ = "aspects"

    code: Mapped[str] = mapped_column(String(12), primary_key=True)
    name_vi: Mapped[str] = mapped_column(String(40), unique=True)
    sort_order: Mapped[int] = mapped_column(SmallInteger, unique=True)


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        Index("products_ix0", "brand_id", "price"),
        Index("products_ix1", "specs", postgresql_using="gin"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    brand_id: Mapped[int] = mapped_column(Integer, ForeignKey("brands.id"))
    sku: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(160))
    price: Mapped[int] = mapped_column(Money)  # CHECK > 0
    description: Mapped[str | None] = mapped_column(Text)
    image_url: Mapped[str | None] = mapped_column(Text)  # cover image
    # Detail-page gallery: JSON array of URLs. CHECK jsonb_typeof = array.
    images: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'"))
    specs: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    data_group: Mapped[str] = mapped_column(CHAR(1))  # CHECK IN ('A', 'B')
    # Only InventoryService changes stock (report 5.3.4). CHECK >= 0.
    stock: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    status: Mapped[ProductStatus] = mapped_column(
        product_status_enum, server_default=text("'active'")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class InventoryMovement(Base):
    __tablename__ = "inventory_movements"
    __table_args__ = (Index("inventory_movements_ix0", "product_id", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"))
    quantity: Mapped[int] = mapped_column(Integer)  # signed: negative = stock out
    reason: Mapped[StockReason] = mapped_column(stock_reason_enum)
    order_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("orders.id"))
    actor_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
