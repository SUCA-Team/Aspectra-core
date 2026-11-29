from typing import Literal

from pydantic import BaseModel


class AnalyzeRequest(BaseModel):
    text: str  # 1..1000 characters, checked in the handler -> 422 TEXT_INVALID (TC-18)


class AnalyzedAspect(BaseModel):
    aspect_code: str
    name_vi: str
    polarity: Literal["positive", "negative", "neutral"]
    confidence: float
    below_tau: bool


class AnalyzeResponse(BaseModel):
    aspects: list[AnalyzedAspect]  # empty: no supported aspect mentioned (TC-20)
    is_others: bool
    truncated: bool
