"""Socket.IO realtime layer.

``AsyncServer(async_mode="asgi")`` is wrapped by :class:`socketio.ASGIApp` in
``app.main``. The JWT travels in the handshake ``auth`` payload; a failed
handshake is refused. Events emitted from sync endpoints (which run in the
threadpool) are scheduled onto the server's event loop.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import socketio

from app.core.config import Settings
from app.core.security import TokenError, decode_token

log = logging.getLogger("smartlog.realtime")

sio = socketio.AsyncServer(
    async_mode="asgi",
    cors_allowed_origins="*",
    logger=False,
    engineio_logger=False,
)

_loop: asyncio.AbstractEventLoop | None = None
_settings: Settings | None = None


def configure(settings: Settings) -> None:
    global _settings
    _settings = settings


def bind_loop(loop: asyncio.AbstractEventLoop) -> None:
    global _loop
    _loop = loop


async def authenticate_handshake(auth: dict[str, Any] | None) -> dict[str, Any]:
    """Validate the handshake token; return the socket session payload."""
    if _settings is None:
        raise TokenError("realtime layer is not configured")
    token = None
    if isinstance(auth, dict):
        token = auth.get("token") or auth.get("access_token")
        if token is None and isinstance(auth.get("Authorization"), str):
            token = auth["Authorization"].removeprefix("Bearer ").strip()
    if not token:
        raise TokenError("missing token")
    payload = decode_token(token, _settings, expected_type="access")
    role = str(payload.get("role", "viewer"))
    return {
        "user_id": int(payload["sub"]),
        "role": role,
        "rooms": ["authenticated", f"role:{role}"],
    }


@sio.event
async def connect(sid: str, environ: dict, auth: dict | None = None) -> None:
    try:
        session = await authenticate_handshake(auth)
    except TokenError as exc:
        log.info("socket handshake refused: %s", exc)
        raise socketio.exceptions.ConnectionRefusedError("unauthorized") from exc
    await sio.save_session(sid, session)
    for room in session["rooms"]:
        await sio.enter_room(sid, room)
    log.info("socket connected", extra={"user_id": session["user_id"], "event": "socket.connect"})


@sio.event
async def disconnect(sid: str) -> None:
    log.info("socket disconnected", extra={"event": "socket.disconnect"})


def emit(event: str, data: dict[str, Any], room: str | None = None) -> None:
    """Thread-safe emit; no-op when the realtime layer is not running."""
    loop = _loop
    if loop is None or loop.is_closed():
        return
    try:
        asyncio.run_coroutine_threadsafe(sio.emit(event, data, room=room), loop)
    except RuntimeError:  # pragma: no cover - loop shutting down
        log.debug("emit skipped during shutdown: %s", event)


async def emit_async(event: str, data: dict[str, Any], room: str | None = None) -> None:
    await sio.emit(event, data, room=room)
