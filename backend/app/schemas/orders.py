import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.models.enums import OrderStatus, PaymentMethod, PaymentStatus
from app.schemas.common import Page

_PHONE = re.compile(r"^(0|\+84)\d{9,10}$")


def _phone(value: str) -> str:
    compact = re.sub(r"[\s.\-]", "", value)
    if not _PHONE.match(compact):
        raise ValueError("Số điện thoại không hợp lệ.")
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
    brand: str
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


def _distinct_products(items: list[CartItemIn] | None) -> list[CartItemIn] | None:
    if items is not None and len({i.product_id for i in items}) != len(items):
        raise ValueError("Mỗi sản phẩm chỉ được xuất hiện một lần.")
    return items


class CheckoutIn(BaseModel):
    # An unknown field must fail instead of silently ordering the whole cart (BE-01).
    model_config = ConfigDict(extra="forbid")

    recipient_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
    ]
    phone: Annotated[str, AfterValidator(_phone)]
    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)]
    note: Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=500)] = None
    payment_method: PaymentMethod
    # "Mua ngay" (UC25 1a): order exactly these lines; the cart is neither read nor cleared.
    items: Annotated[
        list[CartItemIn] | None,
        Field(min_length=1, max_length=50),
        AfterValidator(_distinct_products),
    ] = None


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
    item_count: int  # total quantity
    line_count: int
    first_item_name: str


class OrderItemOut(BaseModel):
    id: int
    product_id: int
    product_name: str  # snapshot at purchase
    unit_price: int  # snapshot at purchase
    quantity: int
    line_total: int
    image_url: str | None  # current cover image of the product
    reviewed: bool
    review_id: int | None
    can_review: bool  # delivered and not reviewed yet (UC10)


class StatusChange(BaseModel):
    from_status: OrderStatus | None
    to_status: OrderStatus
    note: str | None
    actor_name: str  # buyers see "Bạn" or "Cửa hàng"; staff see the person's name
    created_at: datetime


class RefundOut(BaseModel):
    actor_name: str
    note: str | None
    refunded_at: datetime


class OrderDetail(OrderSummary):
    subtotal: int
    shipping_fee: int
    recipient_name: str
    phone: str
    address: str
    note: str | None
    cancel_reason: str | None
    payment_id: int | None
    refund: RefundOut | None  # set once staff marked the payment refunded (UC28 3b)
    items: list[OrderItemOut]
    history: list[StatusChange]


# ---- UC28: staff -----------------------------------------------------------------------------

StaffOrderSort = Literal["waiting_longest", "newest"]
StaffOrderColumn = Literal["code", "created_at", "customer_name", "total", "status", "payment"]


class StaffOrderSummary(OrderSummary):
    customer_name: str  # recipient of the order
    refund_pending: bool


class StaffOrderCounts(BaseModel):
    """Whole shop, whatever the current filters are (cards of MH-12)."""

    pending_confirmation: int = 0
    confirmed: int = 0
    shipping: int = 0
    delivered: int = 0
    cancelled: int = 0
    refund_pending: int = 0


class StaffOrderPage(Page[StaffOrderSummary]):
    counts: StaffOrderCounts


Note = Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=500)]


class OrderStatusIn(BaseModel):
    to_status: OrderStatus
    note: Note = None  # required when cancelling (3a)


class OrderPaymentIn(BaseModel):
    status: Literal[PaymentStatus.REFUNDED]
    note: Note = None
