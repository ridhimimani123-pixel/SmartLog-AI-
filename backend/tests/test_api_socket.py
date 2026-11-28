from __future__ import annotations

import asyncio

import pytest
import socketio

from app import realtime
from app.core.security import TokenError


def test_handshake_accepts_valid_token(client, tokens) -> None:
    session = asyncio.run(realtime.authenticate_handshake({"token": tokens["analyst"]}))
    assert session["role"] == "analyst"
    assert session["user_id"] > 0
    assert "authenticated" in session["rooms"]
    assert "role:analyst" in session["rooms"]


def test_handshake_rejects_missing_and_invalid_tokens(client) -> None:
    with pytest.raises(TokenError):
        asyncio.run(realtime.authenticate_handshake(None))
    with pytest.raises(TokenError):
        asyncio.run(realtime.authenticate_handshake({"token": "not-a-jwt"}))


def test_connect_handler_refuses_unauthenticated(client) -> None:
    with pytest.raises(socketio.exceptions.ConnectionRefusedError):
        asyncio.run(realtime.connect("sid-test", {}, None))
