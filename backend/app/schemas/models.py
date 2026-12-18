"""Phụ lục C: /admin/models (UC20, UC22)."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.models.enums import ModelStatus
from app.schemas.runs import RunOut


class ModelOut(BaseModel):
    id: int
    name: str
    encoder: str
    status: ModelStatus
    created_at: datetime  # training date: "số ngày kể từ lần huấn luyện trước" counts from here
    temperature: float  # T
    tau: float  # τ
    others_threshold: float
    f1_aspect: float | None  # macro F1 on the test set
    f1_sentiment: float | None
    # Written by the training script: per_aspect_f1, ece, bootstrap (UC22 step 2), notes...
    metrics: dict[str, Any]
    approved_at: datetime | None  # time of the last decision (approve, or reject: CHECK)
    approved_by: str | None  # name of the admin who decided


class AspectPriorOut(BaseModel):
    aspect_code: str
    p_global: float
    p_global_neg: float
    c_value: float


class ModelsOverview(BaseModel):
    items: list[ModelOut]  # active first, then candidate, then retired newest first
    aspect_priors: list[AspectPriorOut]  # current smoothing constants (not per version)
    # QT-04 step 2: reviews with at least one aspect corrected by the author since the active
    # model was trained, against the target (~780).
    corrected_reviews: int
    corrected_target: int
    days_since_training: int | None  # active model; None when there is none
    retrain_after_days: int


class DecisionIn(BaseModel):
    note: str | None = Field(None, max_length=1000)


class ModelsChanged(BaseModel):
    models: list[ModelOut]  # the versions whose status changed


class ModelApproved(ModelsChanged):
    run: RunOut  # the full rerun created by the approval (UC22 step 4)
