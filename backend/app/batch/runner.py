"""BatchRunner (report Hình 5.12, pha 2-4; UC21). Executes one analysis run already created
with status = running by RunService.

Rules (decisions 30/11/2026, THAY_DOI_CAN_DUA_VAO_BAO_CAO.md):
- 3a. A review is "new" when it has no result from a published/superseded run of the active
  model. The effective result of a review is the one from the latest such run (or from this
  run). Statistics of every run are computed over the effective results of ALL visible reviews,
  so a scheduled run with few new reviews still publishes complete statistics.
- IQR fences are computed per aspect AND per data_group (A, B separately): Nhóm B reviews are
  assigned at random, so pooling would narrow the fences and flag Nhóm A (Bảng 5.48).
- Only labels with confidence >= tau are counted (below_tau excluded); only reviews with
  moderation_status = visible are analysed and counted (held/rejected are Giai đoạn 2).
- Inference runs in small groups in a worker thread, with a short sleep between groups to hand
  the CPU back to /analyze (NF-03). torch.set_num_threads is process-wide, so it is not used.
- Any error marks the run failed; the published run stays as it is (UC21 2a).
"""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

import anyio
from aspectra_ml import AcsaPredictor
from aspectra_ml.preprocess.normalize import normalize
from sqlalchemy import exists, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.batch.monitor import ModelMonitor, RunTextStats, load_baseline
from app.core.config import Settings
from app.core.latency import LatencyRecorder
from app.core.predictor import PredictorRegistry, models_root
from app.models import (
    AnalysisResult,
    AnalysisRun,
    Aspect,
    AspectPrior,
    AspectSentiment,
    ModelVersion,
    Product,
    ProductAspectSummary,
    Review,
)
from app.models.enums import ModerationStatus, Polarity, RunStatus
from app.services.model_rollback import roll_back_model
from app.services.scoring import Prior, iqr_flags, smoothed

log = logging.getLogger(__name__)

LINEAGE_STATUSES = (RunStatus.PUBLISHED, RunStatus.SUPERSEDED)


class BatchError(RuntimeError):
    pass


@dataclass
class Progress:
    processed: int = 0
    total: int = 0


@dataclass
class RunOutcome:
    run_id: int
    status: RunStatus
    reviews_analysed: int
    below_tau_labels: int
    anomaly_flags: int
    flagged_metrics: int
    progress: Progress = field(default_factory=Progress)


def effective_results_query(run: AnalysisRun):
    """Latest result per review among this run and (for scope = new) the published lineage of
    the same model. A full rerun only uses its own results."""
    lineage = select(AnalysisRun.id).where(AnalysisRun.id == run.id)
    if not run.full_rerun:
        lineage = select(AnalysisRun.id).where(
            AnalysisRun.model_version_id == run.model_version_id,
            (AnalysisRun.id == run.id) | AnalysisRun.status.in_(LINEAGE_STATUSES),
            AnalysisRun.id <= run.id,
        )
    return (
        select(AnalysisResult.id.label("result_id"), AnalysisResult.review_id)
        .where(AnalysisResult.run_id.in_(lineage))
        .distinct(AnalysisResult.review_id)
        .order_by(AnalysisResult.review_id, AnalysisResult.run_id.desc())
    )


def pending_reviews_query(run: AnalysisRun):
    query = select(Review.id, Review.content).where(
        Review.moderation_status == ModerationStatus.VISIBLE
    )
    if not run.full_rerun:
        analysed = (
            select(AnalysisResult.id)
            .join(AnalysisRun, AnalysisRun.id == AnalysisResult.run_id)
            .where(
                AnalysisResult.review_id == Review.id,
                AnalysisRun.model_version_id == run.model_version_id,
                AnalysisRun.status.in_(LINEAGE_STATUSES),
            )
        )
        query = query.where(~exists(analysed))
    return query.order_by(Review.id)


class BatchRunner:
    def __init__(
        self,
        sessionmaker: Callable[[], AsyncSession],
        predictor: "AcsaPredictor | PredictorRegistry",
        settings: Settings,
        monitor: ModelMonitor,
        latency: LatencyRecorder,
    ) -> None:
        self.sessionmaker = sessionmaker
        self.predictor = predictor
        # A PredictorRegistry gives each model version its own model; a single predictor (tests)
        # serves every run.
        self._predictor_for = (
            predictor.get if isinstance(predictor, PredictorRegistry) else lambda _path: predictor
        )
        self.s = settings
        self.monitor = monitor
        self.latency = latency
        self.progress: dict[int, Progress] = {}

    async def run(self, run_id: int) -> RunOutcome | None:
        try:
            return await self._run(run_id)
        except Exception:
            log.exception("batch run %s failed", run_id)
            await self._mark_failed(run_id)
            return None
        finally:
            self.progress.pop(run_id, None)

    async def _mark_failed(self, run_id: int) -> None:
        async with self.sessionmaker() as db:
            failed = await db.scalar(
                update(AnalysisRun)
                .where(AnalysisRun.id == run_id, AnalysisRun.status == RunStatus.RUNNING)
                .values(status=RunStatus.FAILED, finished_at=datetime.now(UTC))
                .returning(AnalysisRun)
            )
            if failed is not None:  # a new model's full rerun: the previous model comes back
                await roll_back_model(db, failed, None, "run_failed")
            await db.commit()

    def _monitor_for(self, artifact: str | None) -> ModelMonitor:
        """Prediction-distribution baseline (PSI) of the run's own model: monitoring_baseline.json
        in its model folder, delivered with the model. Otherwise the process-wide baseline."""
        if artifact and isinstance(self.predictor, PredictorRegistry):
            path = models_root(self.s) / artifact / "monitoring_baseline.json"
            if not artifact.startswith("builtin:") and path.exists():
                return ModelMonitor(self.s, load_baseline(path))
        return self.monitor

    async def _run(self, run_id: int) -> RunOutcome:
        async with self.sessionmaker() as db:
            run = await db.get(AnalysisRun, run_id)
            if run is None or run.status != RunStatus.RUNNING:
                raise BatchError(f"run {run_id} is not running")
            priors = await self._priors(db)
            reviews = (await db.execute(pending_reviews_query(run))).all()
            previous = await db.scalar(
                select(func.max(AnalysisRun.started_at)).where(AnalysisRun.id < run.id)
            )
            # /analyze latencies since the previous run started (first run: everything recorded).
            latency_since = previous.timestamp() if previous else 0.0
            artifact = await db.scalar(
                select(ModelVersion.artifact_path).where(ModelVersion.id == run.model_version_id)
            )
        # The model of this run: a full rerun after UC22 runs on the newly approved version.
        predictor = await anyio.to_thread.run_sync(self._predictor_for, artifact)
        monitor = self._monitor_for(artifact)

        progress = self.progress.setdefault(run_id, Progress(0, len(reviews)))
        progress.total = len(reviews)
        stats = RunTextStats()
        below_tau = 0
        vocab = monitor.baseline.train_vocab
        group = max(1, self.s.batch_group_size)
        for start in range(0, len(reviews), group):
            chunk = reviews[start : start + group]
            texts = [r.content for r in chunk]
            predictions = await anyio.to_thread.run_sync(predictor.predict, texts)
            async with self.sessionmaker() as db:
                below_tau += await self._save(db, run_id, chunk, predictions)
                await db.commit()
            for r, p in zip(chunk, predictions, strict=True):
                stats.n_reviews += 1
                stats.syllables += len(normalize(r.content).split())
                stats.words += len(p.words)
                if vocab:
                    stats.oov_words += sum(1 for w in p.words if w not in vocab)
            progress.processed += len(chunk)
            await asyncio.sleep(self.s.batch_yield_seconds)  # hand the CPU back to /analyze

        async with self.sessionmaker() as db:
            run = await db.get(AnalysisRun, run_id)
            flags = await self._summarise(db, run, priors)
            metrics = await monitor.compute(
                db, run, sorted(priors), stats, self.latency.since(latency_since)
            )
            status = await self._finish(db, run)
            await db.commit()
        return RunOutcome(
            run_id,
            status,
            len(reviews),
            below_tau,
            flags,
            sum(m.flagged for m in metrics),
            progress,
        )

    async def _priors(self, db: AsyncSession) -> dict[str, Prior]:
        codes = set((await db.scalars(select(Aspect.code))).all())
        rows = (await db.scalars(select(AspectPrior))).all()
        priors = {p.aspect_code: Prior(p.p_global, p.p_global_neg, p.c_value) for p in rows}
        if not codes or set(priors) != codes:
            raise BatchError("aspect_priors incomplete: run `python -m app.cli seed-reference`")
        return priors

    async def _save(self, db: AsyncSession, run_id: int, chunk, predictions) -> int:
        result_ids = (
            await db.scalars(
                insert(AnalysisResult).returning(AnalysisResult.id),
                [
                    {
                        "run_id": run_id,
                        "review_id": r.id,
                        "is_others": p.is_others,
                        "truncated": p.truncated,
                    }
                    for r, p in zip(chunk, predictions, strict=True)
                ],
            )
        ).all()
        rows = [
            {
                "result_id": rid,
                "aspect_code": code,
                "polarity": Polarity(a.polarity),
                "confidence": float(a.confidence),
                "below_tau": a.below_tau,
            }
            for rid, p in zip(result_ids, predictions, strict=True)
            for code, a in p.aspects.items()
        ]
        if rows:
            await db.execute(insert(AspectSentiment), rows)
        return sum(r["below_tau"] for r in rows)

    async def _summarise(self, db: AsyncSession, run: AnalysisRun, priors: dict[str, Prior]) -> int:
        eff = effective_results_query(run).subquery()
        counts = (
            await db.execute(
                select(
                    Review.product_id,
                    AspectSentiment.aspect_code,
                    func.count().filter(AspectSentiment.polarity == Polarity.POSITIVE),
                    func.count().filter(AspectSentiment.polarity == Polarity.NEGATIVE),
                    func.count().filter(AspectSentiment.polarity == Polarity.NEUTRAL),
                )
                .select_from(eff)
                .join(Review, Review.id == eff.c.review_id)
                .join(AspectSentiment, AspectSentiment.result_id == eff.c.result_id)
                .where(
                    Review.moderation_status == ModerationStatus.VISIBLE,
                    AspectSentiment.below_tau.is_(False),
                )
                .group_by(Review.product_id, AspectSentiment.aspect_code)
            )
        ).all()
        by_cell = {(pid, a): (pos, neg, neu) for pid, a, pos, neg, neu in counts}
        group_of = dict(
            (await db.execute(select(Product.id, Product.data_group).order_by(Product.id))).all()
        )

        rows = []
        n_flags = 0
        for aspect, prior in priors.items():
            neg_scores: dict[int, float] = {}
            totals: dict[int, int] = {}
            cells = {}
            for pid in group_of:
                pos, neg, neu = by_cell.get((pid, aspect), (0, 0, 0))
                total = pos + neg + neu
                cells[pid] = (pos, neg, neu, total)
                totals[pid] = total
                neg_scores[pid] = smoothed(neg, total, prior.p_neg, prior.c)
            # IQR per data_group (decision 30/11/2026): Nhóm B reviews are assigned at random,
            # so their scores cluster near the mean and would narrow the fences for Nhóm A.
            flags = {}
            for group in sorted(set(group_of.values())):
                members = [pid for pid, g in group_of.items() if g == group]
                flags |= iqr_flags(
                    {p: neg_scores[p] for p in members}, {p: totals[p] for p in members}, prior.c
                )
            for pid, (pos, neg, neu, total) in cells.items():
                n_flags += flags[pid].value != "none"
                rows.append(
                    {
                        "run_id": run.id,
                        "product_id": pid,
                        "aspect_code": aspect,
                        "n_pos": pos,
                        "n_neg": neg,
                        "n_neu": neu,
                        "n_total": total,
                        "smoothed_score": smoothed(pos, total, prior.p_pos, prior.c),
                        "anomaly": flags[pid],
                    }
                )
        if rows:
            await db.execute(insert(ProductAspectSummary), rows)  # SummaryRepository.replace
        return n_flags

    async def _finish(self, db: AsyncSession, run: AnalysisRun) -> RunStatus:
        now = datetime.now(UTC)
        if run.full_rerun:
            run.status = RunStatus.PENDING_PUBLISH  # waits for UC23
            run.finished_at = now
            return run.status
        # Scheduled / "new" run: publish at once. Supersede first (one published run, uq index).
        await db.execute(
            update(AnalysisRun)
            .where(AnalysisRun.status == RunStatus.PUBLISHED, AnalysisRun.id != run.id)
            .values(status=RunStatus.SUPERSEDED)
        )
        run.status = RunStatus.PUBLISHED
        run.finished_at = now
        run.published_at = now
        run.published_by = run.triggered_by
        return run.status
