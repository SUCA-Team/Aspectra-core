from typing import Literal

from pydantic import BaseModel, Field

SortOrder = Literal["asc", "desc"]  # staff lists: `order`, default asc (report 5.3.7)


class PageParams(BaseModel):
    page: int = Field(1, ge=1)
    size: int = Field(20, ge=1, le=50)

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.size


class ReviewPageParams(PageParams):
    """Review lists default to 10 rows (report 5.3.7)."""

    size: int = Field(10, ge=1, le=50)


class Page[T](BaseModel):
    items: list[T]
    page: int
    size: int
    total: int
