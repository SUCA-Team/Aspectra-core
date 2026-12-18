from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from app.models.enums import (
    OrderStatus,
    PaymentMethod,
    PaymentStatus,
    Polarity,
    ReviewSource,
)
from app.schemas.analyze import AnalyzeResponse
from app.schemas.catalog import ReviewOut

REVIEW_MAX_CHARS = 1000  # same limit as POST /analyze (Bảng 5.56)


class ReviewIn(BaseModel):
    star: int = Field(ge=1, le=5)
    content: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=REVIEW_MAX_CHARS)
    ]


class ReviewWritten(BaseModel):
    review: ReviewOut  # labels stay empty until a batch run with this review is published
    analysis: AnalyzeResponse  # shown to the author only (UC10 step 5)


class FeedbackItemIn(BaseModel):
    aspect_code: str
    polarity: Polarity | None  # None: the author removes an aspect the model found


def _one_per_aspect(items: list[FeedbackItemIn]) -> list[FeedbackItemIn]:
    if len({i.aspect_code for i in items}) != len(items):
        raise ValueError("Mỗi khía cạnh chỉ được xuất hiện một lần.")
    return items


class AspectFeedbackIn(BaseModel):
    items: Annotated[
        list[FeedbackItemIn], Field(min_length=1, max_length=10), AfterValidator(_one_per_aspect)
    ]


class FeedbackItemOut(BaseModel):
    aspect_code: str
    polarity: Polarity | None
    model_polarity: Polarity | None  # None: the author added an aspect the model missed
    model_confidence: float | None
    differs_from_model: bool  # GĐ2: goes to the review queue (UC17)


class AspectFeedbackOut(BaseModel):
    review_id: int
    items: list[FeedbackItemOut]


# ---- UC16: review search for customer service and category managers -------------------------

ReviewColumn = Literal["created_at", "star", "product", "confidence", "source"]


class SearchLabel(BaseModel):
    aspect_code: str
    polarity: Polarity
    confidence: float
    below_tau: bool  # "chờ xác nhận": not counted in the statistics (UC16 step 3)


class ProductRef(BaseModel):
    id: int
    name: str


class ReviewSearchItem(BaseModel):
    """No author identity (UC16 rule)."""

    id: int
    content: str
    star: int
    posted_at: date | None
    source: ReviewSource
    product: ProductRef
    has_order: bool  # UIT-ViSFD reviews have no order
    labels: list[SearchLabel]  # every label of the published run, below tau included


class OrderLineRef(BaseModel):
    id: int  # product id
    name: str  # name and price at the time of the order
    unit_price: int
    quantity: int


class ReviewOrderSummary(BaseModel):
    """Read-only; never the recipient's name, phone or address (UC16 rule)."""

    order_code: str
    order_status: OrderStatus
    delivered_at: datetime | None
    payment_method: PaymentMethod
    payment_status: PaymentStatus | None
    product: OrderLineRef
