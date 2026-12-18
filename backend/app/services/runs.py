"""RunService: creating runs (UC21, UC22), schedule (UC21), diff/publish/reject (UC23),
monitoring series (UC20). The only place that creates runs or changes their status, apart from
BatchRunner finishing a run (Hình 5.24 state machine).
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.batch.reference_data import SMOOTHING_C
from app.batch.runner import effective_results_query
from app.core.config import Settings
from app.core.errors import AppError
from app.models import (
    AnalysisRun,
    AspectSentiment,
    AuditLog,
    BatchSchedule,
    ModelVersion,
    Product,
    ProductAspectSummary,
    Review,
    RunMetric,
    User,
)
from app.models.enums import ModelStatus, MonitorMetric, RunStatus
from app.repositories.audit import AuditLogRepository
from app.services.model_rollback import roll_back_model

# Advisory lock key serialising run creation (pg_advisory_xact_lock), "ASPRUN".
RUN_CREATE_LOCK = 0x415350_52554E
Scope = Literal["new", "all"]


def run_in_progress() -> AppError:
    return AppError(409, "RUN_IN_PROGRESS", "Đang có một lượt phân tích chạy, vui lòng chờ.")


def next_occurrence(after: datetime, run_time: time, tz: ZoneInfo) -> datetime:
    """First moment strictly after `after` whose local time is run_time."""
    local = after.astimezone(tz)
    candidate = datetime.combine(local.date(), run_time, tzinfo=tz)
    if candidate <= local:
        candidate = datetime.combine(local.date() + timedelta(days=1), run_time, tzinfo=tz)
    return candidate.astimezone(UTC)


@dataclass(frozen=True)
class DiffCell:
    product_id: int
    product_name: str
    aspect_code: str
    old_score: float | None
    new_score: float
    old_rank: int | None
    new_rank: int
    old_enough: bool
    new_enough: bool


class RunService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.s = settings
        self.audit = AuditLogRepository(db)

    # ---- creating runs ---------------------------------------------------------------------

    async def create_run(
        self,
        scope: Scope,
        triggered_by: int | None,
        *,
        scheduled: bool = False,
        model_version_id: int | None = None,
    ) -> AnalysisRun | None:
        """One run at a time. Returns None only for a scheduled run skipped because a full rerun
        is waiting for UC23 (rule 3b); every other conflict raises 409."""
        await self.db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": RUN_CREATE_LOCK})
        if await self.exists(RunStatus.RUNNING):
            raise run_in_progress()
        if scope == "new" and await self.exists(RunStatus.PENDING_PUBLISH):
            if scheduled:
                await self.audit.add(
                    None,
                    "batch.schedule_skipped",
                    "batch_schedule",
                    1,
                    {"reason": "pending_publish run awaiting UC23"},
                )
                await self.db.commit()
                return None
            raise AppError(
                409,
                "PUBLISH_PENDING",
                "Đang có lượt chạy lại toàn bộ chờ duyệt công bố; hãy duyệt hoặc từ chối trước.",
            )
        if model_version_id is None:
            model = await self.db.scalar(
                select(ModelVersion).where(ModelVersion.status == ModelStatus.ACTIVE)
            )
            if model is None:
                raise AppError(409, "NO_ACTIVE_MODEL", "Chưa có mô hình đang hoạt động.")
            model_version_id = model.id
        run = AnalysisRun(
            model_version_id=model_version_id,
            full_rerun=scope == "all",
            triggered_by=triggered_by,
            status=RunStatus.RUNNING,
        )
        self.db.add(run)
        await self.db.flush()
        if scheduled:  # nobody acted now: triggered_by only says who set the schedule
            await self.audit.add(
                None, "run.start", "analysis_run", run.id, {"scope": scope, "scheduled": True}
            )
        elif triggered_by is not None:
            await self.audit.add(
                triggered_by, "run.start", "analysis_run", run.id, {"scope": scope}
            )
        await self.db.commit()
        return run

    async def exists(self, status: RunStatus) -> bool:
        return bool(
            await self.db.scalar(
                select(AnalysisRun.id).where(AnalysisRun.status == status).limit(1)
            )
        )

    async def list_runs(self, offset: int, limit: int) -> tuple[list[AnalysisRun], int]:
        total = await self.db.scalar(select(func.count()).select_from(AnalysisRun))
        rows = await self.db.scalars(
            select(AnalysisRun).order_by(AnalysisRun.id.desc()).offset(offset).limit(limit)
        )
        return list(rows), total or 0

    async def describe(self, runs: list[AnalysisRun]) -> dict[int, tuple[str, bool]]:
        """run id -> (model name, created by the schedule). The schedule flag is read from the
        run.start audit row: a scheduled run and a manual one may have the same triggered_by."""
        ids = [r.id for r in runs]
        names = dict(
            (
                await self.db.execute(
                    select(ModelVersion.id, ModelVersion.name).where(
                        ModelVersion.id.in_([r.model_version_id for r in runs])
                    )
                )
            ).all()
        )
        scheduled = set(
            await self.db.scalars(
                select(AuditLog.target_id).where(
                    AuditLog.target_type == "analysis_run",
                    AuditLog.target_id.in_(ids),
                    AuditLog.action == "run.start",
                    AuditLog.detail["scheduled"].as_boolean(),
                )
            )
        )
        return {r.id: (names[r.model_version_id], r.id in scheduled) for r in runs}

    async def get_run(self, run_id: int) -> AnalysisRun:
        run = await self.db.get(AnalysisRun, run_id, populate_existing=True)
        if run is None:
            raise AppError(404, "NOT_FOUND", "Không tìm thấy lượt chạy.")
        return run

    # ---- schedule (UC21) -------------------------------------------------------------------

    async def get_schedule(self) -> BatchSchedule:
        schedule = await self.db.get(BatchSchedule, 1, populate_existing=True)
        if schedule is None:
            schedule = BatchSchedule(id=1)
            self.db.add(schedule)
            await self.db.flush()
            await self.db.refresh(schedule)
            await self.db.commit()
        return schedule

    async def set_schedule(
        self, actor: User, enabled: bool, interval_days: int, run_time: time
    ) -> BatchSchedule:
        schedule = await self.get_schedule()
        before = {
            "enabled": schedule.enabled,
            "interval_days": schedule.interval_days,
            "run_time": schedule.run_time.isoformat(timespec="minutes"),
        }
        schedule.enabled = enabled
        schedule.interval_days = interval_days
        schedule.run_time = run_time
        schedule.set_by = actor.id
        schedule.updated_at = datetime.now(UTC)
        schedule.next_run_at = (
            next_occurrence(datetime.now(UTC), run_time, ZoneInfo(self.s.batch_timezone))
            if enabled
            else None
        )
        after = {
            "enabled": enabled,
            "interval_days": interval_days,
            "run_time": run_time.isoformat(timespec="minutes"),
        }
        await self.audit.add(
            actor.id, "batch.schedule_update", "batch_schedule", 1, {"from": before, "to": after}
        )
        await self.db.commit()
        return schedule

    async def run_due_schedule(self, now: datetime | None = None) -> AnalysisRun | None:
        """Called by the worker tick. Creates a scheduled run when due. While another run is
        running, the occurrence waits (next_run_at unchanged); after a skip (3b) it advances."""
        now = now or datetime.now(UTC)
        schedule = await self.db.get(BatchSchedule, 1, populate_existing=True)
        if schedule is None or not schedule.enabled or schedule.next_run_at is None:
            return None
        if schedule.next_run_at > now:
            return None
        if await self.exists(RunStatus.RUNNING):
            return None
        set_by, interval, due = schedule.set_by, schedule.interval_days, schedule.next_run_at
        run = await self.create_run("new", set_by, scheduled=True)
        schedule = await self.db.get(BatchSchedule, 1, populate_existing=True)
        nxt = due
        while nxt <= now:
            nxt += timedelta(days=interval)
        schedule.next_run_at = nxt
        await self.db.commit()
        return run

    # ---- diff, publish, reject (UC23) ------------------------------------------------------

    async def _published(self) -> AnalysisRun | None:
        return await self.db.scalar(
            select(AnalysisRun).where(AnalysisRun.status == RunStatus.PUBLISHED)
        )

    async def _cells(self, run_id: int) -> dict[tuple[int, str], tuple[float, int]]:
        rows = (
            await self.db.execute(
                select(
                    ProductAspectSummary.product_id,
                    ProductAspectSummary.aspect_code,
                    ProductAspectSummary.smoothed_score,
                    ProductAspectSummary.n_total,
                ).where(ProductAspectSummary.run_id == run_id)
            )
        ).all()
        return {(p, a): (score, n) for p, a, score, n in rows}

    async def _labels(self, run: AnalysisRun) -> dict[int, dict[str, str]]:
        eff = effective_results_query(run).subquery()
        rows = (
            await self.db.execute(
                select(eff.c.review_id, AspectSentiment.aspect_code, AspectSentiment.polarity).join(
                    AspectSentiment, AspectSentiment.result_id == eff.c.result_id
                )
            )
        ).all()
        out: dict[int, dict[str, str]] = {}
        for rid, aspect, pol in rows:
            out.setdefault(rid, {})[aspect] = pol.value
        return out

    async def diff(self, run_id: int, sample_size: int = 20) -> dict:
        """Diff report (UC23 step 2) of `run_id` against the published run."""
        run = await self.get_run(run_id)
        published = await self._published()
        c = SMOOTHING_C
        new = await self._cells(run.id)
        old = await self._cells(published.id) if published and published.id != run.id else {}
        names = dict((await self.db.execute(select(Product.id, Product.name))).all())

        def ranks(cells: dict) -> dict[tuple[int, str], int]:
            out: dict[tuple[int, str], int] = {}
            for aspect in {a for _, a in cells}:
                ordered = sorted(
                    ((p, s) for (p, a), (s, _) in cells.items() if a == aspect),
                    key=lambda x: (-x[1], x[0]),
                )
                out.update({(p, aspect): i + 1 for i, (p, _) in enumerate(ordered)})
            return out

        new_rank, old_rank = ranks(new), ranks(old)
        rank_changes = [
            abs(new_rank[k] - old_rank[k])
            for k in new
            if k in old_rank and new_rank[k] != old_rank[k]
        ]
        top_changes = []
        for aspect in sorted({a for _, a in new}):
            top_new = next((p for (p, a), r in new_rank.items() if a == aspect and r == 1), None)
            top_old = next((p for (p, a), r in old_rank.items() if a == aspect and r == 1), None)
            if old and top_new != top_old:
                top_changes.append(
                    {
                        "aspect_code": aspect,
                        "old_top": names.get(top_old),
                        "new_top": names.get(top_new),
                    }
                )
        entered, left = [], []
        for key, (_, n) in new.items():
            was = old.get(key, (None, 0))[1] >= c if old else False
            now = n >= c
            if now and not was and old:
                entered.append({"product": names[key[0]], "aspect_code": key[1]})
            if was and not now:
                left.append({"product": names[key[0]], "aspect_code": key[1]})

        flips = await self._flips(run, published, sample_size)
        return {
            "run_id": run.id,
            "compared_with_run_id": published.id if published and published.id != run.id else None,
            "products_rank_changed": len(rank_changes),
            "max_rank_change": max(rank_changes, default=0),
            "mean_rank_change": (sum(rank_changes) / len(rank_changes)) if rank_changes else 0.0,
            "top_changes": top_changes,
            "entered_enough_data": entered,
            "left_enough_data": left,
            **flips,
            "flip_threshold": self.s.diff_flip_threshold,
        }

    async def _flips(
        self, run: AnalysisRun, published: AnalysisRun | None, sample_size: int
    ) -> dict:
        if published is None or published.id == run.id:
            return {
                "reviews_compared": 0,
                "reviews_flipped": 0,
                "flip_rate": 0.0,
                "flip_samples": [],
            }
        new, old = await self._labels(run), await self._labels(published)
        compared = flipped = 0
        samples: list[dict] = []
        for rid in sorted(set(new) & set(old)):
            changed = [
                (a, old[rid][a], new[rid][a])
                for a in new[rid]
                if a in old[rid] and new[rid][a] != old[rid][a]
            ]
            compared += 1
            if changed:
                flipped += 1
                if len(samples) < sample_size:
                    samples.append({"review_id": rid, "changes": changed})
        if samples:
            contents = dict(
                (
                    await self.db.execute(
                        select(Review.id, Review.content).where(
                            Review.id.in_([s["review_id"] for s in samples])
                        )
                    )
                ).all()
            )
            samples = [
                {
                    "review_id": s["review_id"],
                    "content": contents[s["review_id"]],
                    "changes": [{"aspect_code": a, "old": o, "new": n} for a, o, n in s["changes"]],
                }
                for s in samples
            ]
        rate = flipped / compared if compared else 0.0
        return {
            "reviews_compared": compared,
            "reviews_flipped": flipped,
            "flip_rate": rate,
            "flip_samples": samples,
        }

    async def _pending(self, run_id: int) -> AnalysisRun:
        run = await self.get_run(run_id)
        if run.status != RunStatus.PENDING_PUBLISH:
            raise AppError(
                409, "INVALID_TRANSITION", "Lượt chạy này không ở trạng thái chờ công bố."
            )
        return run

    async def publish(self, actor: User, run_id: int, sample_checked: bool, note: str | None):
        run = await self._pending(run_id)
        flips = await self._flips(run, await self._published(), 0)
        if flips["flip_rate"] > self.s.diff_flip_threshold and not sample_checked:
            raise AppError(
                409,
                "SAMPLE_CHECK_REQUIRED",
                "Tỉ lệ đảo cực vượt ngưỡng; cần kiểm mẫu và xác nhận trước khi công bố.",
            )
        now = datetime.now(UTC)
        await self.db.execute(
            update(AnalysisRun)
            .where(AnalysisRun.status == RunStatus.PUBLISHED)
            .values(status=RunStatus.SUPERSEDED)
        )
        run.status = RunStatus.PUBLISHED
        run.published_at = now
        run.published_by = actor.id
        await self.audit.add(
            actor.id,
            "run.publish",
            "analysis_run",
            run.id,
            {"sample_checked": sample_checked, "note": note, "flip_rate": flips["flip_rate"]},
        )
        await self.db.commit()
        return run

    async def reject(self, actor: User, run_id: int, note: str | None) -> AnalysisRun:
        run = await self._pending(run_id)
        run.status = RunStatus.REJECTED
        await self.audit.add(actor.id, "run.reject", "analysis_run", run.id, {"note": note})
        await roll_back_model(self.db, run, actor.id, "run_rejected")  # UC23 4a
        await self.db.commit()
        return run

    # ---- monitoring (UC20) -----------------------------------------------------------------

    async def monitoring(
        self,
        model_id: int,
        metric: MonitorMetric | None,
        date_from: date | None,
        date_to: date | None,
    ) -> list[dict]:
        if await self.db.get(ModelVersion, model_id) is None:
            raise AppError(404, "NOT_FOUND", "Không tìm thấy phiên bản mô hình.")
        query = (
            select(RunMetric, AnalysisRun.started_at)
            .join(AnalysisRun, AnalysisRun.id == RunMetric.run_id)
            .where(AnalysisRun.model_version_id == model_id)
            .order_by(AnalysisRun.started_at, RunMetric.metric_code)
        )
        if metric is not None:
            query = query.where(RunMetric.metric_code == metric)
        if date_from is not None:
            query = query.where(func.date(AnalysisRun.started_at) >= date_from)
        if date_to is not None:
            query = query.where(func.date(AnalysisRun.started_at) <= date_to)
        return [
            {
                "run_id": m.run_id,
                "run_started_at": started,
                "metric_code": m.metric_code,
                "value": m.value,
                "baseline": m.baseline,
                "threshold": m.threshold,
                "sample_size": m.sample_size,
                "flagged": m.flagged,
            }
            for m, started in (await self.db.execute(query)).all()
        ]
