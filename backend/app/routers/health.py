"""Operational health check for Docker/CI. Not part of the report's API (hidden from OpenAPI)."""

from fastapi import APIRouter
from sqlalchemy import text

from app.core.db import DbSession
from app.core.errors import AppError

router = APIRouter(include_in_schema=False)


@router.get("/health")
async def health(db: DbSession) -> dict[str, str]:
    try:
        await db.execute(text("SELECT 1"))
    except Exception as exc:
        raise AppError(503, "DB_UNAVAILABLE", "Cơ sở dữ liệu chưa sẵn sàng.") from exc
    return {"status": "ok", "db": "ok"}
