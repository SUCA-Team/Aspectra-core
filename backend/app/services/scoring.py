"""ScoringService (report 5.3.4, 5.3.6): the only place with the smoothing formula, the display
threshold and the IQR rule, so the batch, product pages and recommendations agree.

    smoothed = (N_hits + C * P) / (N_total + C)                       (công thức 5.2)

with P = p_global (positive score) or p_global_neg (negative score, used by IQR; Bảng 5.48).
Display threshold: N_total >= C (= 8). IQR, two tiers: only products with N_total >= C; Tukey
fences on their smoothed negative scores; above the upper fence -> high_negative ("chê bất
thường"), below the lower fence -> low_negative ("tốt bất thường").
Quartiles use linear interpolation between order statistics (statistics "inclusive"), which
reproduces Bảng 5.48 (Q1 = 35,5%, Q3 = 47,4%, fences 17,8% / 65,2%).
"""

import statistics
from collections.abc import Hashable, Mapping
from dataclasses import dataclass

from app.models.enums import AnomalyFlag


@dataclass(frozen=True)
class Prior:
    p_pos: float
    p_neg: float
    c: float


def smoothed(n_hits: int, n_total: int, prior_rate: float, c: float) -> float:
    return (n_hits + c * prior_rate) / (n_total + c)


def enough_data(n_total: int, c: float) -> bool:
    return n_total >= c


def composite(scores: list[float]) -> float:
    """UC04 step 4: mean of the smoothed scores of the chosen aspects (TC-13)."""
    return sum(scores) / len(scores)


@dataclass(frozen=True)
class Fences:
    q1: float
    q3: float
    lower: float
    upper: float


def tukey_fences(values: list[float]) -> Fences | None:
    """None with fewer than 2 values (no spread to compare against)."""
    if len(values) < 2:
        return None
    q1, _, q3 = statistics.quantiles(values, n=4, method="inclusive")
    iqr = q3 - q1
    return Fences(q1, q3, q1 - 1.5 * iqr, q3 + 1.5 * iqr)


def iqr_flags[K: Hashable](
    negative_scores: Mapping[K, float], n_totals: Mapping[K, int], c: float
) -> dict[K, AnomalyFlag]:
    """Flag per product for one aspect. Products below the display threshold get NONE."""
    eligible = {k: v for k, v in negative_scores.items() if enough_data(n_totals[k], c)}
    flags = {k: AnomalyFlag.NONE for k in negative_scores}
    fences = tukey_fences(list(eligible.values()))
    if fences is None:
        return flags
    for k, v in eligible.items():
        if v > fences.upper:
            flags[k] = AnomalyFlag.HIGH_NEGATIVE
        elif v < fences.lower:
            flags[k] = AnomalyFlag.LOW_NEGATIVE
    return flags
