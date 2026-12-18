from datetime import datetime, time
from typing import Literal

from pydantic import BaseModel, Field

from app.models.enums import MonitorMetric, RunStatus


class RunCreate(BaseModel):
    scope: Literal["new", "all"] = "new"


class RunOut(BaseModel):
    id: int
    model_version_id: int
    model_name: str
    scheduled: bool  # created by the schedule, not by someone pressing "run now"
    scope: Literal["new", "all"]
    status: RunStatus
    triggered_by: int | None
    started_at: datetime
    finished_at: datetime | None
    published_at: datetime | None
    processed: int | None = None  # progress while running (MH-23)
    total: int | None = None


class ScheduleIn(BaseModel):
    enabled: bool
    interval_days: int = Field(ge=1, le=365)
    run_time: time  # Vietnam local time, e.g. "02:00"


class ScheduleOut(ScheduleIn):
    next_run_at: datetime | None
    set_by: int | None
    updated_at: datetime


class PublishIn(BaseModel):
    sample_checked: bool = False
    note: str | None = Field(None, max_length=1000)


class RejectIn(BaseModel):
    note: str | None = Field(None, max_length=1000)


class FlipChange(BaseModel):
    aspect_code: str
    old: str
    new: str


class FlipSample(BaseModel):
    review_id: int
    content: str
    changes: list[FlipChange]


class TopChange(BaseModel):
    aspect_code: str
    old_top: str | None
    new_top: str | None


class CellRef(BaseModel):
    product: str
    aspect_code: str


class DiffOut(BaseModel):
    run_id: int
    compared_with_run_id: int | None
    products_rank_changed: int
    max_rank_change: int
    mean_rank_change: float
    top_changes: list[TopChange]
    entered_enough_data: list[CellRef]
    left_enough_data: list[CellRef]
    reviews_compared: int
    reviews_flipped: int
    flip_rate: float
    flip_threshold: float
    flip_samples: list[FlipSample]


class MonitoringPoint(BaseModel):
    run_id: int
    run_started_at: datetime
    metric_code: MonitorMetric
    value: float
    baseline: float | None
    threshold: float | None
    sample_size: int
    flagged: bool
