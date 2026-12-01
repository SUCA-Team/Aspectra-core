import re
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from app.models.enums import OrderStatus, PaymentMethod, PaymentStatus

_PHONE = re.compile(r"^(0|\+84)\d{9,10}$")


def _phone(value: str) -> str:
    compact = re.sub(r"[\s.\-]", "", value)
    if not _PHONE.match(compact):
        raise ValueError("số điện thoại không hợp lệ")
    return compact


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class CartItemIn(BaseModel):
    product_id: int
    quantity: int = Field(ge=1, le=99)


class CartQuantityIn(BaseModel):
    quantity: int = Field(ge=1, le=99)


class CartLine(BaseModel):
    product_id: int
    name: str
    image_url: str | None
    unit_price: int  # current price
    quantity: int
    line_total: int
    stock: int
    available: bool  # false: discontinued or not enough stock -> not counted, cannot order (5a)


class CartOut(BaseModel):
    lines: list[CartLine]
    item_count: int
    subtotal: int  # available lines only


class CheckoutIn(BaseModel):
    recipient_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
    ]
    phone: Annotated[str, AfterValidator(_phone)]
    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)]
    note: Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=500)] = None
    payment_method: PaymentMethod


class CheckoutOut(BaseModel):
    id: int
    code: str
    status: OrderStatus
    payment_method: PaymentMethod
    subtotal: int
    shipping_fee: int
    total: int
    payment_id: int
    redirect_url: str | None  # online payment page (mock_online)


class MockPayPage(BaseModel):
    payment_id: int
    order_id: int
    order_code: str
    amount: int
    payment_status: PaymentStatus
    order_status: OrderStatus
    qr_content: str  # text encoded in the QR code shown on the payment page


class MockPayIn(BaseModel):
    success: bool


class MockPayOut(BaseModel):
    order_id: int
    order_code: str
    order_status: OrderStatus
    payment_status: PaymentStatus


class CancelIn(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class OrderSummary(BaseModel):
    id: int
    code: str
    created_at: datetime
    total: int
    status: OrderStatus
    payment_method: PaymentMethod
    payment_status: PaymentStatus | None
    item_count: int


class OrderItemOut(BaseModel):
    id: int
    product_id: int
    product_name: str  # snapshot at purchase
    unit_price: int  # snapshot at purchase
    quantity: int
    line_total: int
    reviewed: bool
    can_review: bool  # delivered and not reviewed yet (UC10)


class StatusChange(BaseModel):
    from_status: OrderStatus | None
    to_status: OrderStatus
    note: str | None
    created_at: datetime


class OrderDetail(OrderSummary):
    subtotal: int
    shipping_fee: int
    recipient_name: str
    phone: str
    address: str
    note: str | None
    cancel_reason: str | None
    payment_id: int | None
    items: list[OrderItemOut]
    history: list[StatusChange]
