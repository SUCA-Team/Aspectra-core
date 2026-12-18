"""UC19: list and create staff accounts, change role, lock/unlock.

Every change is written to audit_logs.
"""

from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.security import hash_password_async
from app.models import User
from app.models.enums import UserRole
from app.repositories.audit import AuditLogRepository
from app.repositories.users import SessionRepository, UserRepository
from app.schemas.users import UserCreate, UserUpdate
from app.services.auth import email_exists


class UserAdminService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.users = UserRepository(db)
        self.sessions = SessionRepository(db)
        self.audit = AuditLogRepository(db)

    async def list(
        self,
        role: UserRole | None,
        sort_by: str | None,
        descending: bool,
        offset: int,
        limit: int,
    ) -> tuple[list[tuple[User, datetime | None]], int]:
        return await self.users.list(role, sort_by, descending, offset, limit)

    async def last_login(self, user_id: int) -> datetime | None:
        return await self.users.last_login(user_id)

    async def create(self, actor: User, data: UserCreate) -> User:
        if data.role == UserRole.BUYER:
            raise AppError(
                422,
                "ROLE_NOT_ALLOWED",
                "Người mua tự đăng ký; quản trị chỉ tạo tài khoản nhân viên.",
            )
        if await self.users.get_by_email(data.email):
            raise email_exists()
        try:
            user = await self.users.add(
                User(
                    email=data.email,
                    password_hash=await hash_password_async(data.password),
                    full_name=data.full_name,
                    role=data.role,
                )
            )
            await self.audit.add(
                actor.id, "user.create", "user", user.id, {"role": data.role.value}
            )
        except IntegrityError as exc:  # email taken concurrently
            await self.db.rollback()
            raise email_exists() from exc
        await self.db.commit()
        return user

    async def update(self, actor: User, user_id: int, data: UserUpdate) -> User:
        user = await self.users.get(user_id)
        if user is None:
            raise AppError(404, "NOT_FOUND", "Không tìm thấy tài khoản.")

        changes: dict[str, dict] = {}
        new_active = None if data.is_locked is None else not data.is_locked

        # UC19 3a: an admin cannot lock themselves or change their own role.
        if user.id == actor.id and (
            (data.role is not None and data.role != user.role) or new_active is False
        ):
            raise AppError(
                422, "SELF_CHANGE", "Không thể tự khóa hoặc tự đổi vai trò của chính mình."
            )

        if data.email is not None and data.email != user.email:
            if await self.users.get_by_email(data.email):
                raise email_exists()
            changes["email"] = {"from": user.email, "to": data.email}
            user.email = data.email
        if data.full_name is not None and data.full_name != user.full_name:
            changes["full_name"] = {"from": user.full_name, "to": data.full_name}
            user.full_name = data.full_name
        if data.role is not None and data.role != user.role:
            changes["role"] = {"from": user.role.value, "to": data.role.value}
            user.role = data.role
        if new_active is not None and new_active != user.is_active:
            changes["is_locked"] = {"from": not user.is_active, "to": not new_active}
            user.is_active = new_active

        if changes:
            detail: dict = {"changes": changes}
            if user.is_active is False and "is_locked" in changes:
                # UC19 step 4: locking ends every open session at once (TC-55).
                detail["revoked_sessions"] = await self.sessions.revoke_all_for_user(user.id)
            try:
                await self.audit.add(actor.id, "user.update", "user", user.id, detail)
            except IntegrityError as exc:  # email taken concurrently
                await self.db.rollback()
                raise email_exists() from exc
            await self.db.commit()
        return user
