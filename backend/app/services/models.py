"""ModelAdminService (report 5.3.4): model versions for UC20 and the first approval point of
QT-04 (UC22). State rules (Hình 5.24):

    candidate -> active    approve: the old active model is retired, a full rerun starts
    candidate -> retired   reject (3a)
    retired   -> candidate restore (UC20 step 3), only when there is no candidate
    active    -> retired   when another version is approved, or rolled back (below)

Rollback (decision 02/12/2026): when the full rerun of a newly approved model is rejected at
UC23 or ends failed, the model of the published run becomes active again and the new model is
retired, so new analyses use the same model as the public figures.

The model_versions CHECK requires approved_at for every non-candidate status, so approved_at /
approved_by record the latest decision, including a rejection; the audit log keeps the history.
"""

from datetime import UTC, datetime

from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.core.predictor import activate_model
from app.models import AnalysisRun, AspectPrior, ModelVersion, ReviewAspectFeedback, User
from app.models.enums import ModelStatus, RunStatus
from app.repositories.audit import AuditLogRepository
from app.schemas.models import AspectPriorOut, ModelOut, ModelsOverview
from app.services.runs import RunService


def invalid_transition(message: str) -> AppError:
    return AppError(409, "INVALID_TRANSITION", message)


class ModelAdminService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.s = settings
        self.audit = AuditLogRepository(db)

    # ---- reading (UC20) -----------------------------------------------------------------------

    async def _out(self, models: list[ModelVersion]) -> list[ModelOut]:
        ids = {m.approved_by for m in models if m.approved_by is not None}
        names = (
            dict(
                (
                    await self.db.execute(select(User.id, User.full_name).where(User.id.in_(ids)))
                ).all()
            )
            if ids
            else {}
        )
        return [
            ModelOut(
                id=m.id,
                name=m.name,
                encoder=m.encoder,
                status=m.status,
                created_at=m.created_at,
                temperature=m.temperature,
                tau=m.tau,
                others_threshold=m.others_threshold,
                f1_aspect=m.f1_aspect,
                f1_sentiment=m.f1_sentiment,
                metrics=m.metrics or {},
                approved_at=m.approved_at,
                approved_by=names.get(m.approved_by),
            )
            for m in models
        ]

    async def overview(self) -> ModelsOverview:
        rank = case(
            (ModelVersion.status == ModelStatus.ACTIVE, 0),
            (ModelVersion.status == ModelStatus.CANDIDATE, 1),
            else_=2,
        )
        models = list(
            await self.db.scalars(
                select(ModelVersion).order_by(
                    rank, ModelVersion.created_at.desc(), ModelVersion.id.desc()
                )
            )
        )
        active = next((m for m in models if m.status == ModelStatus.ACTIVE), None)
        corrected = select(func.count(func.distinct(ReviewAspectFeedback.review_id))).where(
            ReviewAspectFeedback.polarity.is_distinct_from(ReviewAspectFeedback.model_polarity)
        )
        if active is not None:
            corrected = corrected.where(ReviewAspectFeedback.created_at >= active.created_at)
        priors = await self.db.scalars(select(AspectPrior).order_by(AspectPrior.aspect_code))
        return ModelsOverview(
            items=await self._out(models),
            aspect_priors=[
                AspectPriorOut(
                    aspect_code=p.aspect_code,
                    p_global=p.p_global,
                    p_global_neg=p.p_global_neg,
                    c_value=p.c_value,
                )
                for p in priors
            ],
            corrected_reviews=await self.db.scalar(corrected) or 0,
            corrected_target=self.s.retrain_review_target,
            days_since_training=(datetime.now(UTC) - active.created_at).days if active else None,
            retrain_after_days=self.s.retrain_after_days,
        )

    async def get(self, model_id: int) -> ModelOut:
        return (await self._out([await self._model(model_id)]))[0]

    async def _model(self, model_id: int, lock: bool = False) -> ModelVersion:
        model = await self.db.get(
            ModelVersion, model_id, with_for_update=lock, populate_existing=True
        )
        if model is None:
            raise AppError(404, "NOT_FOUND", "Không tìm thấy phiên bản mô hình.")
        return model

    async def _candidate(self, model_id: int) -> ModelVersion:
        model = await self._model(model_id, lock=True)
        if model.status != ModelStatus.CANDIDATE:
            raise invalid_transition("Phiên bản này không phải mô hình ứng viên.")
        return model

    # ---- UC22: first approval point -----------------------------------------------------------

    async def approve(
        self, actor: User, model_id: int, note: str | None
    ) -> tuple[list[ModelOut], AnalysisRun]:
        candidate = await self._candidate(model_id)
        runs = RunService(self.db, self.s)
        if await runs.exists(RunStatus.PENDING_PUBLISH):
            raise AppError(
                409,
                "PUBLISH_PENDING",
                "Đang có lượt chạy lại toàn bộ chờ duyệt công bố; hãy duyệt hoặc từ chối trước.",
            )
        old = await self.db.scalar(
            select(ModelVersion).where(ModelVersion.status == ModelStatus.ACTIVE).with_for_update()
        )
        now = datetime.now(UTC)
        if old is not None:
            old.status = ModelStatus.RETIRED
            await self.db.flush()  # one active model at a time (unique index)
        candidate.status = ModelStatus.ACTIVE
        candidate.approved_at = now
        candidate.approved_by = actor.id
        await self.db.flush()
        await self.audit.add(
            actor.id,
            "model.approve",
            "model_version",
            candidate.id,
            {"note": note, "previous": old.id if old else None},
        )
        # Commits everything, or raises 409 RUN_IN_PROGRESS and nothing is kept (step 4).
        run = await runs.create_run("all", actor.id, model_version_id=candidate.id)
        activate_model(candidate.artifact_path)  # new analyses use the approved model (step 4)
        changed = [candidate] if old is None else [candidate, old]
        return await self._out(changed), run

    async def reject(self, actor: User, model_id: int, note: str | None) -> list[ModelOut]:
        candidate = await self._candidate(model_id)
        candidate.status = ModelStatus.RETIRED
        candidate.approved_at = datetime.now(UTC)  # decision time (CHECK on model_versions)
        candidate.approved_by = actor.id
        await self.audit.add(
            actor.id, "model.reject", "model_version", candidate.id, {"note": note}
        )
        await self.db.commit()
        return await self._out([candidate])

    # ---- UC20 step 3: restore -----------------------------------------------------------------

    async def restore(self, actor: User, model_id: int, note: str | None) -> list[ModelOut]:
        model = await self._model(model_id, lock=True)
        if model.status != ModelStatus.RETIRED:
            raise invalid_transition("Chỉ khôi phục được phiên bản đã ngừng dùng.")
        if await self.db.scalar(
            select(ModelVersion.id).where(ModelVersion.status == ModelStatus.CANDIDATE)
        ):
            raise invalid_transition("Đã có một mô hình ứng viên; hãy duyệt hoặc từ chối trước.")
        model.status = ModelStatus.CANDIDATE  # goes through both approval points again
        await self.audit.add(actor.id, "model.restore", "model_version", model.id, {"note": note})
        try:
            await self.db.commit()
        except IntegrityError:  # another candidate was created at the same moment
            await self.db.rollback()
            raise invalid_transition(
                "Đã có một mô hình ứng viên; hãy duyệt hoặc từ chối trước."
            ) from None
        return await self._out([model])
