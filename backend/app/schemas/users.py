from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models.enums import UserRole
from app.schemas.auth import Email, FullName


class UserOut(BaseModel):
    id: int
    email: str
    full_name: str
    role: UserRole
    is_locked: bool
    created_at: datetime
    last_login_at: datetime | None  # newest login session; None: never logged in


UserColumn = Literal["full_name", "role", "is_locked", "last_login_at"]


class UserUpdate(BaseModel):
    """PATCH /admin/users/{id} (Phụ lục C). Only the fields sent are changed."""

    full_name: FullName | None = None
    email: Email | None = None
    role: UserRole | None = None
    is_locked: bool | None = None


class UserCreate(BaseModel):
    """POST /admin/users (UC19 step 2): the admin sets the initial password and hands it over
    (no email service; decision 30/11/2026). Buyers self-register, so role cannot be buyer."""

    full_name: FullName
    email: Email
    role: UserRole
    password: str = Field(min_length=8, max_length=128)


# ---- GET /admin/audit-logs (UC19, MH-21) ------------------------------------------------------

AuditLogColumn = Literal["created_at", "actor", "action", "target"]


class AuditLogOut(BaseModel):
    id: int
    actor_id: int | None
    actor: str  # full name; "Hệ thống" for scheduled batch runs
    action: str  # e.g. user.create, user.update, run.start, run.publish, run.reject
    target_type: str
    target_id: int
    target: str  # display name: account name, "Lượt #12", "Lịch chạy batch"...
    detail: dict[str, Any] | None
    created_at: datetime
