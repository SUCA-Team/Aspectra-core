"""UC07, UC08: register, login, logout, and resolving the caller from a token."""

import uuid
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password_async,
    session_expiry,
    verify_password_async,
)
from app.models import AuthSession, User
from app.models.enums import UserRole
from app.repositories.users import SessionRepository, UserRepository
from app.schemas.auth import LoginResponse, RegisterRequest


def email_exists() -> AppError:
    message = "Email này đã được dùng cho một tài khoản khác."
    return AppError(409, "EMAIL_EXISTS", message, fields={"email": message})


def _invalid_credentials() -> AppError:
    # UC08 5a: one message for wrong email and wrong password (TC-26).
    return AppError(401, "INVALID_CREDENTIALS", "Email hoặc mật khẩu không đúng.")


def _unauthorized() -> AppError:
    return AppError(
        401,
        "UNAUTHORIZED",
        "Phiên đăng nhập không hợp lệ hoặc đã hết hạn, vui lòng đăng nhập lại.",
        headers={"WWW-Authenticate": "Bearer"},
    )


class AuthService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.users = UserRepository(db)
        self.sessions = SessionRepository(db)

    async def register(self, data: RegisterRequest) -> User:
        """Self-registration always creates a buyer; staff accounts come from UC19."""
        if await self.users.get_by_email(data.email):
            raise email_exists()
        try:
            user = await self.users.add(
                User(
                    email=data.email,
                    password_hash=await hash_password_async(data.password),
                    full_name=data.full_name,
                    role=UserRole.BUYER,
                )
            )
        except IntegrityError as exc:  # concurrent registration with the same email
            await self.db.rollback()
            raise email_exists() from exc
        await self.db.commit()
        return user

    async def login(self, email: str, password: str) -> LoginResponse:
        user = await self.users.get_by_email(email)
        # Always run the hash check, even for an unknown email, so timing does not leak it.
        password_ok = await verify_password_async(password, user.password_hash if user else None)
        if user is None or not password_ok:
            raise _invalid_credentials()
        if not user.is_active:  # only revealed after the password is correct
            raise AppError(
                401, "ACCOUNT_LOCKED", "Tài khoản đã bị khóa, vui lòng liên hệ quản trị."
            )
        expires_at = session_expiry()
        session = await self.sessions.add(user.id, expires_at)
        await self.db.commit()
        return LoginResponse(
            access_token=create_access_token(user.id, session.id, expires_at),
            expires_in=get_settings().access_token_ttl_minutes * 60,
            role=user.role,
        )

    async def authenticate(self, token: str | None) -> tuple[User, AuthSession]:
        """Valid token + live session + active account, else 401 (TC-27, TC-28, TC-55)."""
        claims = decode_access_token(token) if token else None
        if claims is None:
            raise _unauthorized()
        found = await self.sessions.get_with_user(claims.session_id)
        if found is None:
            raise _unauthorized()
        session, user = found
        if (
            session.user_id != claims.user_id
            or session.revoked_at is not None
            or session.expires_at <= datetime.now(UTC)
            or not user.is_active
        ):
            raise _unauthorized()
        return user, session

    async def logout(self, session_id: uuid.UUID) -> None:
        await self.sessions.revoke(session_id)
        await self.db.commit()
