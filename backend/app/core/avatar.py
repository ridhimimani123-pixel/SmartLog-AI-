"""Deterministic avatar colour for a user, derived from their email."""
from __future__ import annotations

import hashlib

_PALETTE = ("#22d3ee", "#818cf8", "#34d399", "#fbbf24", "#f472b6", "#fb923c", "#a78bfa", "#60a5fa")


def avatar_color(email: str) -> str:
    digest = hashlib.sha256((email or "").strip().lower().encode("utf-8")).digest()
    return _PALETTE[digest[0] % len(_PALETTE)]
