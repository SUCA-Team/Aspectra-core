"""Password hashing (argon2id) and access tokens (JWT, HS256) bound to an auth session."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import anyio
import jwt
from pwdlib import PasswordHash

from app.core.config import get_settings

_ALGORITHM = "HS256"
_hasher = PasswordHash.recommended()  # argon2id
# Verified against when the email is unknown, so both login failures take similar time.
_DUMMY_HASH = _hasher.hash("timing-equalizer")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    if password_hash is None:
        _hasher.verify(password, _DUMMY_HASH)
        return False
    return _hasher.verify(password, password_hash)


# argon2id is deliberately slow (~50-100 ms of CPU). Called directly inside a request handler it
# stops the event loop, so every other request waits (found by the NF-02 load test at 200
# users: logins up to 9 s, P99 of other endpoints 1.2-2 s). The argon2 library releases the GIL
# while hashing, so worker threads really run in parallel.


async def hash_password_async(password: str) -> str:
    return await anyio.to_thread.run_sync(hash_password, password)


async def verify_password_async(password: str, password_hash: str | None) -> bool:
    return await anyio.to_thread.run_sync(verify_password, password, password_hash)


@dataclass(frozen=True)
class TokenClaims:
    user_id: int
    session_id: uuid.UUID


def session_expiry(now: datetime | None = None) -> datetime:
    now = now or datetime.now(UTC)
    return now + timedelta(minutes=get_settings().access_token_ttl_minutes)


def create_access_token(user_id: int, session_id: uuid.UUID, expires_at: datetime) -> str:
    payload = {
        "sub": str(user_id),
        "sid": str(session_id),
        "iat": int(datetime.now(UTC).timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    return jwt.encode(payload, get_settings().jwt_secret, algorithm=_ALGORITHM)


def decode_access_token(token: str) -> TokenClaims | None:
    """None when the token is malformed, tampered with or expired."""
    try:
        payload = jwt.decode(
            token,
            get_settings().jwt_secret,
            algorithms=[_ALGORITHM],
            options={"require": ["sub", "sid", "exp"]},
        )
        return TokenClaims(user_id=int(payload["sub"]), session_id=uuid.UUID(payload["sid"]))
    except (jwt.InvalidTokenError, ValueError):
        return None
