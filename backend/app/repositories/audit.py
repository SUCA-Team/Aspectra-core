from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog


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
