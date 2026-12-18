"""Background batch worker inside the API process (decision 30/11/2026, phương án A).

- Only the process holding the session-level advisory lock BATCH_WORKER_LOCK runs the schedule
  and executes runs (run uvicorn with one worker; extra processes simply stay idle).
- On start, runs left in `running` by a crash are marked failed (UC21 2a), so they never block
  new runs.
- Every tick: create the scheduled run when due (RunService.run_due_schedule), then execute any
  run in `running` that is not executing yet (e.g. created by POST /admin/runs or UC22).
"""

import asyncio
import contextlib
import logging
from datetime import UTC, datetime

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.batch.runner import BatchRunner
from app.core.config import Settings
from app.core.errors import AppError
from app.models import AnalysisRun
from app.models.enums import RunStatus
from app.services.model_rollback import roll_back_model
from app.services.runs import RunService

log = logging.getLogger(__name__)

BATCH_WORKER_LOCK = 0x415350_574B52  # "ASPWKR"


class BatchWorker:
    def __init__(self, engine: AsyncEngine, sessionmaker, runner: BatchRunner, settings: Settings):
        self.engine = engine
        self.sessionmaker = sessionmaker
        self.runner = runner
        self.s = settings
        self._lock_conn: AsyncConnection | None = None
        self._loop: asyncio.Task | None = None
        self._tasks: dict[int, asyncio.Task] = {}

    @property
    def active(self) -> bool:
        return self._loop is not None

    async def start(self) -> bool:
        conn = await self.engine.connect()
        got = await conn.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": BATCH_WORKER_LOCK})
        await conn.commit()
        if not got:
            await conn.close()
            log.info("batch worker: another process holds the lock; staying idle")
            return False
        self._lock_conn = conn
        await self.recover()
        self._loop = asyncio.create_task(self._run_forever(), name="batch-worker")
        log.info("batch worker started")
        return True

    async def stop(self) -> None:
        for task in [self._loop, *self._tasks.values()]:
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        self._loop = None
        if self._lock_conn is not None:
            with contextlib.suppress(Exception):
                await self._lock_conn.execute(
                    text("SELECT pg_advisory_unlock(:k)"), {"k": BATCH_WORKER_LOCK}
                )
                await self._lock_conn.close()
            self._lock_conn = None

    async def recover(self) -> int:
        async with self.sessionmaker() as db:
            failed = list(
                await db.scalars(
                    update(AnalysisRun)
                    .where(AnalysisRun.status == RunStatus.RUNNING)
                    .values(status=RunStatus.FAILED, finished_at=datetime.now(UTC))
                    .returning(AnalysisRun)
                )
            )
            for run in failed:  # a new model's full rerun: the previous model comes back
                await roll_back_model(db, run, None, "run_failed")
            await db.commit()
        if failed:
            log.warning("batch worker: marked %s interrupted run(s) failed", len(failed))
        return len(failed)

    def submit(self, run_id: int) -> None:
        if run_id in self._tasks and not self._tasks[run_id].done():
            return
        self._tasks[run_id] = asyncio.create_task(self.runner.run(run_id), name=f"run-{run_id}")

    def progress(self, run_id: int):
        return self.runner.progress.get(run_id)

    async def tick(self) -> None:
        async with self.sessionmaker() as db:
            try:
                await RunService(db, self.s).run_due_schedule()
            except AppError as exc:  # e.g. RUN_IN_PROGRESS race: try again next tick
                log.info("batch worker: scheduled run not created (%s)", exc.code)
            running = (
                await db.scalars(
                    select(AnalysisRun.id).where(AnalysisRun.status == RunStatus.RUNNING)
                )
            ).all()
        for run_id in running:
            self.submit(run_id)
        self._tasks = {k: t for k, t in self._tasks.items() if not t.done()}

    async def _run_forever(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("batch worker tick failed")
            await asyncio.sleep(self.s.batch_tick_seconds)
