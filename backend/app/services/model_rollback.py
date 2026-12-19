"""Rollback of the active model after a failed or rejected full rerun (decision 02/12/2026).
Kept apart from ModelAdminService so that RunService and the batch runner can use it without
an import cycle."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.predictor import activate_model
from app.models import AnalysisRun, ModelVersion
from app.models.enums import ModelStatus, RunStatus
from app.repositories.audit import AuditLogRepository


async def roll_back_model(
    db: AsyncSession, run: AnalysisRun, actor_id: int | None, reason: str
) -> bool:
    """After a full rerun is rejected or fails: give the active role back to the model of the
    published run. Does nothing for runs of the model already in use. Caller commits."""
    if not run.full_rerun:
        return False
    published = await db.scalar(
        select(AnalysisRun).where(AnalysisRun.status == RunStatus.PUBLISHED)
    )
    if published is None or published.model_version_id == run.model_version_id:
        return False
    new = await db.get(ModelVersion, run.model_version_id, with_for_update=True)
    old = await db.get(ModelVersion, published.model_version_id, with_for_update=True)
    if new is None or old is None or new.status != ModelStatus.ACTIVE:
        return False
    new.status = ModelStatus.RETIRED
    await db.flush()  # one active model at a time (unique index)
    old.status = ModelStatus.ACTIVE
    await db.flush()
    activate_model(old.artifact_path)  # /analyze goes back to the previous model
    await AuditLogRepository(db).add(
        actor_id,
        "model.rollback",
        "model_version",
        old.id,
        {"retired": new.id, "run_id": run.id, "reason": reason},
    )
    return True
