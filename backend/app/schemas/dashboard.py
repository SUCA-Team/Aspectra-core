"""UC12 (Phụ lục C): GET /dashboard/aspects."""

from datetime import date
from typing import Literal

from pydantic import BaseModel

from app.models.enums import AnomalyFlag
from app.schemas.catalog import BrandOut

DashboardPeriod = Literal["7d", "30d", "90d", "all"]  # by posting date (UC12 step 3)


class DashboardCell(BaseModel):
    aspect: str
    smoothed_negative: float  # (N_neg + C·P_global_neg) / (N_total + C), report 5.3.6
    n_pos: int
    n_neg: int
    n_neu: int
    n_total: int
    enough_data: bool  # N_total >= C; below it the UI shows "chưa đủ dữ liệu" (2a)
    anomaly: AnomalyFlag  # IQR per data_group over the same period (UC13 shows it, GĐ2)


class DashboardProduct(BaseModel):
    id: int
    name: str
    brand: BrandOut


class DashboardRow(BaseModel):
    product: DashboardProduct
    cells: list[DashboardCell]  # one per aspect, in display order


class DashboardSummary(BaseModel):
    review_count: int
    product_count: int
    negative_rate: float  # negative mentions / all mentions (labels at or above tau)


class AspectMedian(BaseModel):
    aspect: str
    median_negative: float | None  # over cells with enough data; None when there are none


class DashboardOut(BaseModel):
    run_id: int | None  # None: nothing published yet
    # Periods count back from this date (the latest posting date, at most today), shown as
    # "tính đến dd/mm/yyyy"; None when no review has a posting date.
    as_of: date | None
    summary: DashboardSummary
    rows: list[DashboardRow]
    aspect_medians: list[AspectMedian]
