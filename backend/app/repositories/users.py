import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuthSession, User
from app.models.enums import UserRole


class UserRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get(self, user_id: int) -> User | None:
        return await self.db.get(User, user_id)

    async def get_by_email(self, email: str) -> User | None:
        return await self.db.scalar(select(User).where(User.email == email))

    async def add(self, user: User) -> User:
        self.db.add(user)
        await self.db.flush()
        return user

    async def list(
        self,
        role: UserRole | None,
        sort_by: str | None,
        descending: bool,
        offset: int,
        limit: int,
    ) -> tuple[list[tuple[User, datetime | None]], int]:
        """Rows: (user, last login). Default order: creation order. Empty values last (BE-12)."""
        last_login = _last_login()
        query = select(User, last_login.c.at).outerjoin(last_login, last_login.c.user_id == User.id)
        if role is not None:
            query = query.where(User.role == role)
        total = await self.db.scalar(select(func.count()).select_from(query.subquery()))
        if sort_by is None:
            order_by = [User.id]
        else:
            key = {
                "full_name": User.full_name,
                "role": User.role,  # declaration order of user_role
                "is_locked": ~User.is_active,
                "last_login_at": last_login.c.at,
            }[sort_by]
            order_by = [
                (key.desc() if descending else key.asc()).nulls_last(),
                User.id.desc() if descending else User.id,
            ]
        rows = await self.db.execute(query.order_by(*order_by).offset(offset).limit(limit))
        return [(u, at) for u, at in rows], total or 0

    async def last_login(self, user_id: int) -> datetime | None:
        return await self.db.scalar(
            select(func.max(AuthSession.created_at)).where(AuthSession.user_id == user_id)
        )


def _last_login():
    """A session is created at each login, so the newest session is the last login."""
    return (
        select(AuthSession.user_id, func.max(AuthSession.created_at).label("at"))
        .group_by(AuthSession.user_id)
        .subquery()
    )


class SessionRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def add(self, user_id: int, expires_at: datetime) -> AuthSession:
        session = AuthSession(id=uuid.uuid4(), user_id=user_id, expires_at=expires_at)
        self.db.add(session)
        await self.db.flush()
        return session

    async def get_with_user(self, session_id: uuid.UUID) -> tuple[AuthSession, User] | None:
        row = (
            await self.db.execute(
                select(AuthSession, User)
                .join(User, User.id == AuthSession.user_id)
                .where(AuthSession.id == session_id)
            )
        ).first()
        return None if row is None else (row[0], row[1])

    async def revoke(self, session_id: uuid.UUID) -> None:
        await self.db.execute(
            update(AuthSession)
            .where(AuthSession.id == session_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )

    async def revoke_all_for_user(self, user_id: int) -> int:
        result = await self.db.execute(
            update(AuthSession)
            .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )
        return result.rowcount or 0
