from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from app.models.enums import ProductStatus, StockReason

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Sku = Annotated[
    str, StringConstraints(strip_whitespace=True, to_upper=True, min_length=1, max_length=40)
]
ImageUrl = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
SpecKey = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
SpecValue = str | int | float | bool


def _blank_to_none(value: str | None) -> str | None:
    return value or None


class ProductIn(BaseModel):
    """POST and PUT /admin/products. On PUT, description/specs/images left out keep their value."""

    name: Name
    brand_id: int
    sku: Sku  # stored upper-case, unique (409 SKU_EXISTS)
    price: int = Field(gt=0, lt=10**12)
    description: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, max_length=5000),
        AfterValidator(_blank_to_none),
    ] = None
    specs: Annotated[dict[SpecKey, SpecValue], Field(max_length=50)] | None = None
    # The first image is the cover (image_url) of the product card.
    images: Annotated[list[ImageUrl], Field(max_length=20)] | None = None


class ProductStatusIn(BaseModel):
    status: ProductStatus


ProductColumn = Literal["name", "price", "stock", "avg_star", "status"]
StockState = Literal["low", "out"]  # low: 1..5 units, out: 0


class StockMovementIn(BaseModel):
    reason: Literal[StockReason.RESTOCK, StockReason.STOCKTAKE, StockReason.DAMAGE]
    # restock: units received; damage (damaged or lost): units removed;
    # stocktake: units actually counted, the server records the signed difference.
    quantity: int = Field(ge=0, le=100_000)
    note: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, max_length=500),
        AfterValidator(_blank_to_none),
    ] = None


class StockMovementOut(BaseModel):
    id: int
    reason: StockReason
    quantity: int  # signed: + in, - out
    note: str | None
    actor: str | None  # None: done by the system (order placed or cancelled)
    order_code: str | None
    created_at: datetime


class StockMovementCreated(BaseModel):
    stock: int
    movement: StockMovementOut
