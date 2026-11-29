"""ModelMonitor (report 5.3.6, Bảng 5.55; Hình 5.12 pha 4): metrics at the end of a batch run.

Conventions (written to THAY_DOI_CAN_DUA_VAO_BAO_CAO.md):
- `threshold` is always the UPPER bound. Two-sided metrics (below_tau_rate, mean_length) flag
  when the value leaves [2 * baseline - threshold, threshold].
- Below the minimum sample size, the row is still written with threshold = NULL and
  flagged = false ("chưa đủ mẫu"). Without a baseline, threshold is NULL as well.
- `flagged` is per run. The QT-04 rule "labelled metric flagged in two consecutive runs" is
  evaluated when reading the series (UC20), not stored.
- label_review_correction_rate is Giai đoạn 2 (needs label_reviews): not computed.
"""

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import (
    AnalysisResult,
    AnalysisRun,
    AspectSentiment,
    Review,
    ReviewAspectFeedback,
    RunMetric,
)
from app.models.enums import MonitorMetric, ReviewSource, RunStatus

PSI_CLASSES = ("none", "positive", "negative", "neutral")
PSI_ZERO = 0.0001
BASELINE_FILE = Path(__file__).with_name("monitor_baseline.json")


def psi(expected: Sequence[float], actual: Sequence[float]) -> float:
    """PSI = sum (a - e) * ln(a / e); zero proportions replaced by 0.0001 (Bảng 5.55)."""
    total = 0.0
    for e, a in zip(expected, actual, strict=True):
        e, a = max(e, PSI_ZERO), max(a, PSI_ZERO)
        total += (a - e) * math.log(a / e)
    return total


@dataclass(frozen=True)
class MonitorBaseline:
    """Unlabelled-metric baselines. Train vocabulary and lengths come from monitor_baseline.json
    (built by `python -m app.cli build-monitor-baseline`); the prediction distribution on Test
    comes from Khoa's monitoring_baseline.json and stays empty until delivered."""

    train_vocab: frozenset[str]
    oov_rate_test: float | None
    mean_length_train: float | None
    prediction_distribution: dict[str, tuple[float, float, float, float]] | None

    @classmethod
    def empty(cls) -> "MonitorBaseline":
        return cls(frozenset(), None, None, None)


@lru_cache
def load_baseline(khoa_file: Path | None) -> MonitorBaseline:
    base = MonitorBaseline.empty()
    if BASELINE_FILE.exists():
        data = json.loads(BASELINE_FILE.read_text(encoding="utf-8"))
        base = MonitorBaseline(
            frozenset(data["train_vocab"]), data["oov_rate_test"], data["mean_length_train"], None
        )
    if khoa_file is not None and khoa_file.exists():
        dist = json.loads(khoa_file.read_text(encoding="utf-8"))["prediction_distribution"]
        base = MonitorBaseline(
            base.train_vocab,
            base.oov_rate_test,
            base.mean_length_train,
            {a: tuple(v) for a, v in dist.items()},
        )
    return base


@dataclass
class RunTextStats:
    """Collected by the batch runner while it predicts, so text is processed only once."""

    n_reviews: int = 0
    syllables: int = 0
    words: int = 0
    oov_words: int = 0


@dataclass(frozen=True)
class MetricValue:
    metric: MonitorMetric
    value: float
    baseline: float | None
    threshold: float | None
    sample_size: int
    flagged: bool


def evaluate_upper(
    metric: MonitorMetric,
    value: float,
    sample: int,
    min_sample: int,
    baseline: float | None,
    threshold: float | None,
    inclusive: bool = False,
) -> MetricValue:
    if threshold is None or sample < min_sample:
        return MetricValue(metric, value, baseline, None, sample, False)
    over = value >= threshold if inclusive else value > threshold
    return MetricValue(metric, value, baseline, threshold, sample, over)


def evaluate_band(
    metric: MonitorMetric,
    value: float,
    sample: int,
    min_sample: int,
    baseline: float | None,
    half_width: float | None,
) -> MetricValue:
    if baseline is None or half_width is None or sample < min_sample:
        return MetricValue(metric, value, baseline, None, sample, False)
    upper = baseline + half_width
    return MetricValue(metric, value, baseline, upper, sample, abs(value - baseline) > half_width)


def _p95(values: Sequence[float]) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    rank = max(0, math.ceil(0.95 * len(ordered)) - 1)  # nearest-rank
    return ordered[rank]


class ModelMonitor:
    def __init__(self, settings: Settings, baseline: MonitorBaseline) -> None:
        self.s = settings
        self.baseline = baseline

    async def compute(
        self,
        db: AsyncSession,
        run: AnalysisRun,
        aspects: Sequence[str],
        stats: RunTextStats,
        latencies_ms: Sequence[float],
    ) -> list[MetricValue]:
        rows = [
            await self._author_correction(db, run),
            await self._below_tau(db, run),
            await self._psi(db, run, aspects),
            self._oov(stats),
            self._mean_length(stats),
            evaluate_upper(
                MonitorMetric.LATENCY_P95_MS,
                _p95(latencies_ms),
                len(latencies_ms),
                self.s.monitor_min_sample_latency,
                self.s.monitor_latency_baseline_ms,
                self.s.monitor_latency_threshold_ms,
            ),
        ]
        for m in rows:
            db.add(
                RunMetric(
                    run_id=run.id,
                    metric_code=m.metric,
                    value=m.value,
                    baseline=m.baseline,
                    threshold=m.threshold,
                    sample_size=m.sample_size,
                    flagged=m.flagged,
                )
            )
        await db.flush()
        return rows

    async def _author_correction(self, db: AsyncSession, run: AnalysisRun) -> MetricValue:
        user_results = (
            select(AnalysisResult.id, AnalysisResult.review_id)
            .join(Review, Review.id == AnalysisResult.review_id)
            .where(AnalysisResult.run_id == run.id, Review.source == ReviewSource.USER)
            .subquery()
        )
        assigned = await db.scalar(
            select(func.count())
            .select_from(AspectSentiment)
            .join(user_results, user_results.c.id == AspectSentiment.result_id)
        )
        corrected = await db.scalar(
            select(func.count())
            .select_from(ReviewAspectFeedback)
            .join(user_results, user_results.c.review_id == ReviewAspectFeedback.review_id)
            .where(
                ReviewAspectFeedback.polarity.is_distinct_from(ReviewAspectFeedback.model_polarity)
            )
        )
        assigned, corrected = assigned or 0, corrected or 0
        value = min(1.0, corrected / assigned) if assigned else 0.0
        baseline = await self._author_baseline(db, run)
        threshold = None if baseline is None else baseline + self.s.monitor_author_correction_delta
        return evaluate_upper(
            MonitorMetric.AUTHOR_CORRECTION_RATE,
            value,
            assigned,
            self.s.monitor_min_sample_rate,
            baseline,
            threshold,
            inclusive=True,  # "cao hơn nền từ 5 điểm phần trăm"
        )

    async def _author_baseline(self, db: AsyncSession, run: AnalysisRun) -> float | None:
        """Mean of the first four scheduled runs (same model) with enough sample."""
        values = (
            await db.scalars(
                select(RunMetric.value)
                .join(AnalysisRun, AnalysisRun.id == RunMetric.run_id)
                .where(
                    RunMetric.metric_code == MonitorMetric.AUTHOR_CORRECTION_RATE,
                    RunMetric.sample_size >= self.s.monitor_min_sample_rate,
                    AnalysisRun.model_version_id == run.model_version_id,
                    AnalysisRun.full_rerun.is_(False),
                    AnalysisRun.status.in_([RunStatus.PUBLISHED, RunStatus.SUPERSEDED]),
                    AnalysisRun.id < run.id,
                )
                .order_by(AnalysisRun.id)
                .limit(4)
            )
        ).all()
        return sum(values) / 4 if len(values) == 4 else None

    async def _below_tau(self, db: AsyncSession, run: AnalysisRun) -> MetricValue:
        total, below = (
            await db.execute(
                select(func.count(), func.count().filter(AspectSentiment.below_tau))
                .select_from(AspectSentiment)
                .join(AnalysisResult, AnalysisResult.id == AspectSentiment.result_id)
                .where(AnalysisResult.run_id == run.id)
            )
        ).one()
        value = below / total if total else 0.0
        return evaluate_band(
            MonitorMetric.BELOW_TAU_RATE,
            value,
            total,
            self.s.monitor_min_sample_rate,
            self.s.monitor_below_tau_baseline,
            self.s.monitor_below_tau_band,
        )

    async def _psi(self, db: AsyncSession, run: AnalysisRun, aspects: Sequence[str]) -> MetricValue:
        n_reviews = await db.scalar(
            select(func.count()).select_from(AnalysisResult).where(AnalysisResult.run_id == run.id)
        )
        n_reviews = n_reviews or 0
        counts = (
            await db.execute(
                select(AspectSentiment.aspect_code, AspectSentiment.polarity, func.count())
                .join(AnalysisResult, AnalysisResult.id == AspectSentiment.result_id)
                .where(AnalysisResult.run_id == run.id)
                .group_by(AspectSentiment.aspect_code, AspectSentiment.polarity)
            )
        ).all()
        by_aspect: dict[str, dict[str, int]] = {a: {} for a in aspects}
        for aspect, pol, n in counts:
            by_aspect.setdefault(aspect, {})[pol.value] = n
        actual = {a: run_distribution(by_aspect.get(a, {}), n_reviews) for a in aspects}
        expected = self.baseline.prediction_distribution
        if expected is None or n_reviews == 0:
            return MetricValue(MonitorMetric.PREDICTION_PSI, 0.0, None, None, n_reviews, False)
        value = max(psi(expected[a], actual[a]) for a in aspects)
        return evaluate_upper(
            MonitorMetric.PREDICTION_PSI,
            value,
            n_reviews,
            self.s.monitor_min_sample_psi,
            None,
            self.s.monitor_psi_threshold,
        )

    def _oov(self, stats: RunTextStats) -> MetricValue:
        value = stats.oov_words / stats.words if stats.words else 0.0
        base = self.baseline.oov_rate_test
        threshold = None if base is None else base * self.s.monitor_oov_factor
        return evaluate_upper(
            MonitorMetric.OOV_RATE,
            value,
            stats.words,
            self.s.monitor_min_sample_rate,
            base,
            threshold,
        )

    def _mean_length(self, stats: RunTextStats) -> MetricValue:
        value = stats.syllables / stats.n_reviews if stats.n_reviews else 0.0
        base = self.baseline.mean_length_train
        half = None if base is None else base * self.s.monitor_mean_length_rel
        return evaluate_band(
            MonitorMetric.MEAN_LENGTH,
            value,
            stats.n_reviews,
            self.s.monitor_min_sample_length,
            base,
            half,
        )


def run_distribution(polarity_counts: dict[str, int], n_reviews: int) -> tuple[float, ...]:
    """(none, positive, negative, neutral) shares of one aspect over the run's reviews."""
    if n_reviews == 0:
        return (1.0, 0.0, 0.0, 0.0)
    pos, neg, neu = (polarity_counts.get(k, 0) for k in ("positive", "negative", "neutral"))
    return (
        (n_reviews - pos - neg - neu) / n_reviews,
        pos / n_reviews,
        neg / n_reviews,
        neu / n_reviews,
    )
