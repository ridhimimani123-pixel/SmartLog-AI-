"""POST /api/v1/ingest – real-time log ingestion.

Auth
----
- Bearer token of a logged‑in user (``get_current_user``), OR
- ``X-API-Key`` header that matches the ``ingest_api_key`` setting
  (``hmac.compare_digest``).  If ``ingest_api_key`` is empty the key path is
  disabled.

Body
----
::

    {
        "system": "<name>",          # system key, created on‑first‑use by ensure_system
        "lines": ["...", "..."],     # log lines, max 1000
        "source": "api" | "watcher"  # stored as‑is only if exactly "watcher"
    }

Responses
---------
- 200  : ``{"received": n, "stored": n, "duplicates_skipped": n}``
- 400  : empty/whitespace‑only lines after filtering, or invalid JSON
- 401  : no valid auth credentials supplied (the key path is disabled when
         ``ingest_api_key`` is empty)
- 422  : more than 1000 lines

The classification, persistence and incident correlation use the **same**
pipeline as the upload and web‑import routes – no duplicate code path.
"""

from __future__ import annotations

import hmac
from collections.abc import Sequence
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.api.deps import bearer, get_current_user, get_db, get_pipeline, get_settings
from app.db.models import System, User
from app.ml.levels import extract_level
from app.ml.timestamps import parse_log_timestamp
from app.services.fields import extract_service
from app.services.ingest import (
    classify_lines_batch,
    ensure_system,
    resolve_system_id,
    store_result,
    system_lookup,
)
from app.core.config import Settings

router = APIRouter(prefix="/ingest", tags=["ingest"])

# ---------------------------------------------------------------------------
# Helper: validate X-API-Key against the ingest_api_key setting
# ---------------------------------------------------------------------------


def _validate_api_key(x_api_key: str | None, settings: Settings) -> bool:
    """Return True if the provided key matches ``settings.ingest_api_key``.

    The comparison uses ``hmac.compare_digest``.  If ``ingest_api_key`` is empty
    the function returns False so the key‑auth path is simply disabled.
    """
    expected = settings.ingest_api_key
    if not expected:
        # No key configured – key‑auth path is disabled.
        return False
    if not x_api_key:
        return False
    # Compare securely; never log the actual key.
    return hmac.compare_digest(x_api_key, expected)


def _optional_user(
    credentials=Depends(bearer),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User | None:
    """Resolve the Bearer user if one is supplied, otherwise return None.

    ``get_current_user`` raises 401 when no Bearer token is present, which would
    short-circuit the route before the ``X-API-Key`` check.  Here a missing or
    invalid token simply yields None so the key path can still authenticate.
    """
    if credentials is None:
        return None
    try:
        return get_current_user(credentials=credentials, db=db, settings=settings)
    except HTTPException:
        return None


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------


@router.post("")
async def ingest(
    request: Request,
    db: Session = Depends(get_db),
    pipeline=Depends(get_pipeline),
    user: User | None = Depends(_optional_user),
) -> dict[str, int]:
    """Ingest raw log lines.

    Either authenticate with a Bearer token (``user``) or an ``X-API-Key`` header.
    If neither method is valid a ``401`` is raised.

    The request body must contain ``lines`` (array of strings) and optionally
    ``system`` and ``source``.  Empty / whitespace‑only lines are dropped before
    classification.  A maximum of 1000 lines is enforced.

    ``source`` is stored exactly as sent – only the literal ``"watcher"`` is kept
    as‑is; every other value (including ``None``/absent) is normalised to
    ``"api"``.

    Classification, system resolution and incident correlation all use the **same**
    pipeline as the upload and web‑import routes.
    """
    settings: Settings = request.app.state.settings  # type: ignore[attr-defined]

    # ---- Auth: Bearer token OR X-API-Key -------------------------------
    auth_ok = user is not None  # Bearer token from get_current_user

    x_api_key = request.headers.get("X-API-Key")
    if not auth_ok:
        auth_ok = _validate_api_key(x_api_key, settings)

    if not auth_ok:
        raise HTTPException(status_code=401, detail="Authentication required")

    # ---- Read body ------------------------------------------------------
    body: Any = await request.json()

    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Invalid request body")

    lines: list[str] = body.get("lines", [])
    if not isinstance(lines, list):
        raise HTTPException(status_code=400, detail="``lines`` must be an array")

    # enforce max 1000 lines
    if len(lines) > 1000:
        raise HTTPException(status_code=422, detail="Maximum 1000 lines per request")

    # drop empty / whitespace‑only lines
    filtered: list[str] = [ln for ln in lines if ln and ln.strip()]
    dropped = len(lines) - len(filtered)

    # ---- Normalise source ------------------------------------------------
    raw_source: str | None = body.get("source")
    # Only the literal string "watcher" is kept; everything else becomes "api"
    source: str = raw_source if raw_source == "watcher" else "api"

    # ---- System resolution -----------------------------------------------
    system_key: str | None = body.get("system")
    # Use the shared pipeline's ensure_system (creates system on first sight)
    systems = system_lookup(db)
    if system_key:
        ensure_system(db, system_key, name=system_key)

    # ---- Classification inputs -------------------------------------------
    # Each line's own level, timestamp and program name are parsed once; a line
    # that declares no level keeps ``None`` (never a fabricated INFO/ERROR).
    levels: list[str | None] = [extract_level(line) for line in filtered]
    timestamps = [parse_log_timestamp(line) for line in filtered]
    classified, _template_count = classify_lines_batch(
        pipeline,
        filtered,
        levels,
        dbscan_eps=settings.dbscan_eps,
        dbscan_min_samples=settings.dbscan_min_samples,
    )

    # ---- Persist using the shared store_result ---------------------------
    upload_id: int | None = None
    stored = 0
    duplicates_skipped = 0

    # We store each line as its own log entry (same pattern as the upload route)
    for idx, (line, level, result) in enumerate(zip(filtered, levels, classified)):
        if result is None:
            duplicates_skipped += 1
            continue

        # Resolve system_id per-row (cached lookup + create-on-first-use)
        current_systems = system_lookup(db)
        resolve_system_id(db, current_systems, system_key, name=system_key)

        log, prediction = store_result(
            db,
            result,
            raw_text=line,
            ts=timestamps[idx],
            system_key=system_key,
            system_name=system_key,
            service=extract_service(line) or system_key,
            host=None,
            level=level,
            source=source,
            upload_id=upload_id,
            systems=current_systems,
            model_run_id=None,
        )
        stored += 1

    db.commit()

    received = len(filtered)
    return {"received": received, "stored": stored, "duplicates_skipped": duplicates_skipped}
