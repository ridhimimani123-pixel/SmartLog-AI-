"""Password hashing (bcrypt) and JWT access/refresh tokens (HS256)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt

from app.core.config import Settings

__all__ = [
    "hash_password",
    "verify_password",
    "create_access_token",
    "create_refresh_token",
    "decode_token",
    "TokenError",
]


class TokenError(Exception):
    """Raised when a token is missing, expired or of the wrong type."""


def _password_bytes(password: str) -> bytes:
    # bcrypt only considers the first 72 bytes; truncate explicitly so long
    # passwords never raise instead of silently behaving differently.
    return password.encode("utf-8")[:72]


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_password_bytes(password), bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(_password_bytes(password), hashed.encode("ascii"))
    except (ValueError, TypeError):
        return False


def _encode(subject: str, role: str, token_type: str, settings: Settings, expires: timedelta) -> str:
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": str(subject),
        "role": role,
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int((now + expires).timestamp()),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def create_access_token(subject: str, role: str, settings: Settings) -> str:
    return _encode(
        subject, role, "access", settings, timedelta(minutes=settings.access_token_minutes)
    )


def create_refresh_token(subject: str, role: str, settings: Settings) -> str:
    return _encode(subject, role, "refresh", settings, timedelta(days=settings.refresh_token_days))


def decode_token(token: str, settings: Settings, *, expected_type: str | None = None) -> dict[str, Any]:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.jwt_algorithm])
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("token expired") from exc
    except jwt.PyJWTError as exc:
        raise TokenError("invalid token") from exc
    if expected_type is not None and payload.get("type") != expected_type:
        raise TokenError(f"expected a {expected_type} token")
    if not payload.get("sub"):
        raise TokenError("token has no subject")
    return payload
