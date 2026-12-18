from typing import Any

from sqlalchemy import String, case, cast, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models import AuditLog, ModelVersion, Order, Product, User


class AuditLogRepository:
    """audit_logs is append-only (database trigger); this repository only inserts."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def add(
        self,
        actor_id: int | None,
        action: str,
        target_type: str,
        target_id: int,
        detail: dict[str, Any] | None = None,
    ) -> None:
        self.db.add(
            AuditLog(
                actor_id=actor_id,
                action=action,
                target_type=target_type,
                target_id=target_id,
                detail=detail,
            )
        )
        await self.db.flush()


SYSTEM_ACTOR = "Hệ thống"  # scheduled batch runs have no actor


def _target_label():
    """Display name of the target, by type; also the `target` sort key."""
    target_user = aliased(User)
    label = case(
        (AuditLog.target_type == "user", target_user.full_name),
        (AuditLog.target_type == "product", Product.name),
        (AuditLog.target_type == "order", Order.code),
        (AuditLog.target_type == "model_version", ModelVersion.name),
        (AuditLog.target_type == "analysis_run", "Lượt #" + cast(AuditLog.target_id, String)),
        (AuditLog.target_type == "batch_schedule", literal("Lịch chạy batch")),
        else_=AuditLog.target_type + " #" + cast(AuditLog.target_id, String),
    )
    joins = [
        (target_user, (AuditLog.target_type == "user") & (target_user.id == AuditLog.target_id)),
        (Product, (AuditLog.target_type == "product") & (Product.id == AuditLog.target_id)),
        (Order, (AuditLog.target_type == "order") & (Order.id == AuditLog.target_id)),
        (
            ModelVersion,
            (AuditLog.target_type == "model_version") & (ModelVersion.id == AuditLog.target_id),
        ),
    ]
    return func.coalesce(
        label, AuditLog.target_type + " #" + cast(AuditLog.target_id, String)
    ), joins


async def audit_page(
    db: AsyncSession, sort_by: str | None, descending: bool, offset: int, limit: int
) -> tuple[list[tuple[AuditLog, str, str]], int]:
    """Newest first by default. Rows: (log, actor name, target name)."""
    actor = aliased(User)
    actor_name = func.coalesce(actor.full_name, SYSTEM_ACTOR)
    target, joins = _target_label()
    query = select(AuditLog, actor_name, target).outerjoin(actor, actor.id == AuditLog.actor_id)
    for model, on in joins:
        query = query.outerjoin(model, on)
    if sort_by is None:
        order_by = [AuditLog.created_at.desc(), AuditLog.id.desc()]
    else:
        key = {
            "created_at": AuditLog.created_at,
            "actor": actor_name,
            "action": AuditLog.action,
            "target": target,
        }[sort_by]
        order_by = [
            key.desc() if descending else key,
            AuditLog.id.desc() if descending else AuditLog.id,
        ]
    total = await db.scalar(select(func.count()).select_from(AuditLog))
    rows = (await db.execute(query.order_by(*order_by).offset(offset).limit(limit))).all()
    return [(log, a, t) for log, a, t in rows], total or 0
