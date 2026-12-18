"""UC-A1 result as shown to people: POST /analyze (UC06) and right after writing a review (UC10)."""

from aspectra_ml import Prediction

from app.batch.reference_data import ASPECTS
from app.schemas.analyze import AnalyzedAspect, AnalyzeResponse

NAMES = dict(ASPECTS)
ORDER = {code: i for i, (code, _) in enumerate(ASPECTS)}


def to_response(p: Prediction) -> AnalyzeResponse:
    aspects = sorted(p.aspects.items(), key=lambda kv: ORDER.get(kv[0], 99))
    return AnalyzeResponse(
        aspects=[
            AnalyzedAspect(
                aspect_code=code,
                name_vi=NAMES.get(code, code),
                polarity=a.polarity,
                confidence=a.confidence,
                below_tau=a.below_tau,
            )
            for code, a in aspects
        ],
        is_others=p.is_others,
        truncated=p.truncated,
    )
