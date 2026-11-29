"""AcsaPredictor interface, Prediction result type and StubPredictor.

Report 5.3.4 / DACN_05 class diagram: AcsaPredictor.predict(texts) -> list[Prediction];
AcsaPredictor owns the Preprocessor. predict() is synchronous (CPU work): /analyze is declared
with `def` so FastAPI runs it in the thread pool; the batch runner calls it directly.
"""

import hashlib
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Literal

from aspectra_ml.aspects import ASPECT_ORDER
from aspectra_ml.preprocess.preprocessor import Preprocessor

Polarity = Literal["positive", "negative", "neutral"]


@dataclass(frozen=True)
class AspectPrediction:
    polarity: Polarity
    confidence: float  # calibrated probability of the chosen class, in [0, 1]
    below_tau: bool


@dataclass(frozen=True)
class Prediction:
    """One review. Aspects the model predicts as "not mentioned" are absent from `aspects`.
    Maps to analysis_results (is_others, truncated) and aspect_sentiments (one row per aspect)."""

    aspects: dict[str, AspectPrediction] = field(default_factory=dict)
    is_others: bool = False
    truncated: bool = False
    # Model input after Preprocessor (lowercased, word-segmented); used for drift metrics
    # (oov_rate) so the batch does not segment the text twice.
    words: tuple[str, ...] = ()


class AcsaPredictor(ABC):
    def __init__(self, preprocessor: Preprocessor, tau: float, max_seq_length: int) -> None:
        self.preprocessor = preprocessor
        self.tau = tau
        self.max_seq_length = max_seq_length

    @abstractmethod
    def predict(self, texts: list[str]) -> list[Prediction]: ...


# --- Stub -------------------------------------------------------------------------------------
# Aspect keywords name the aspect; sentiment words ("đẹp", "nhanh") are kept out on purpose.
# Deterministic, keyword-based stand-in with the same interface, so Frontend/Backend can work
# before the real model is deployed. Text still goes through the full Preprocessor.

_ASPECT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "BATTERY": ("pin", "sạc", "hết_pin", "trâu"),
    "CAMERA": ("camera", "chụp", "ảnh", "quay", "selfie"),
    "DESIGN": ("thiết_kế", "mỏng", "màu", "vỏ", "cầm", "kiểu_dáng"),
    "FEATURES": ("vân_tay", "nhận_diện", "khuôn_mặt", "wifi", "loa", "bluetooth", "sóng"),
    "GENERAL": ("máy", "điện_thoại", "sản_phẩm"),
    "PERFORMANCE": ("mượt", "lag", "giật", "chơi", "game", "nóng", "cấu_hình", "chip"),
    "PRICE": ("giá", "tiền", "rẻ", "đắt", "triệu"),
    "SCREEN": ("màn_hình", "màn", "cảm_ứng", "hiển_thị"),
    "SER&ACC": ("nhân_viên", "tư_vấn", "giao_hàng", "bảo_hành", "phụ_kiện", "tai_nghe"),
    "STORAGE": ("bộ_nhớ", "dung_lượng", "rom", "gb", "thẻ_nhớ"),
}
_POSITIVE = ("tốt", "đẹp", "trâu", "mượt", "ổn", "ngon", "thích", "tuyệt", "nhiệt_tình", "rẻ", "ok")
_NEGATIVE = (
    "tệ",
    "kém",
    "chán",
    "yếu",
    "lag",
    "giật",
    "nóng",
    "lỗi",
    "đắt",
    "chậm",
    "thất_vọng",
    "mờ",
)
_NEGATORS = ("không", "chưa", "chẳng")
_CLAUSE_SPLIT = re.compile(r"[.,!?;:]|\bnhưng\b|\bmà\b")


def _stable_fraction(*parts: str) -> float:
    digest = hashlib.sha256("\x1f".join(parts).encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def _clause_polarity(words: list[str]) -> Polarity:
    score = 0
    for i, w in enumerate(words):
        sign = 1 if w in _POSITIVE else -1 if w in _NEGATIVE else 0
        if sign and i > 0 and words[i - 1] in _NEGATORS:
            sign = -sign
        score += sign
    return "positive" if score > 0 else "negative" if score < 0 else "neutral"


class StubPredictor(AcsaPredictor):
    def predict(self, texts: list[str]) -> list[Prediction]:
        return [self._predict_one(t) for t in texts]

    def _predict_one(self, text: str) -> Prediction:
        processed = self.preprocessor.process(text).lower()
        tokens = processed.split()
        found: dict[str, AspectPrediction] = {}
        for clause in _CLAUSE_SPLIT.split(processed):
            words = clause.split()
            for aspect in ASPECT_ORDER:
                if aspect in found or not any(k in words for k in _ASPECT_KEYWORDS[aspect]):
                    continue
                # Calibrated-looking confidence in [0.50, 0.99]; some fall below tau.
                confidence = round(0.50 + 0.49 * _stable_fraction(processed, aspect), 4)
                found[aspect] = AspectPrediction(
                    polarity=_clause_polarity(words),
                    confidence=confidence,
                    below_tau=confidence < self.tau,
                )
        if len(found) > 1:  # "máy"/"điện thoại" alone means a general opinion
            found.pop("GENERAL", None)
        return Prediction(
            aspects={a: found[a] for a in ASPECT_ORDER if a in found},
            is_others=not found,
            truncated=len(tokens) > self.max_seq_length,
            words=tuple(tokens),
        )
