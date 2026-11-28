"""Demo Mode endpoints: a scripted scenario over the real pipeline."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app.api.deps import get_current_user, require_role
from app.db.models import User
from app.services import demo as demo_service

router = APIRouter(prefix="/demo", tags=["demo"])

RESET_CONFIRMATION = "RESET DEMO DATA"


class DemoResetIn(BaseModel):
    confirm: str


@router.post("/start")
async def start(
    request: Request,
    user: User = Depends(require_role("admin", "analyst")),
) -> dict:
    try:
        await demo_service.start(request.app, user.id)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return demo_service.status(request.app)


@router.post("/stop")
async def stop(
    request: Request,
    _: User = Depends(require_role("admin", "analyst")),
) -> dict:
    await demo_service.stop(request.app)
    return demo_service.status(request.app)


@router.get("/status")
def status(
    request: Request,
    _: User = Depends(get_current_user),
) -> dict:
    return demo_service.status(request.app)


@router.delete("/data")
def reset_data(
    request: Request,
    payload: DemoResetIn,
    _: User = Depends(require_role("admin")),
) -> dict:
    if payload.confirm.strip() != RESET_CONFIRMATION:
        raise HTTPException(
            status_code=422,
            detail=f'type "{RESET_CONFIRMATION}" to confirm the reset',
        )
    try:
        deleted = demo_service.reset(request.app)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "deleted": deleted,
        "scope": [
            "logs ingested by Demo Mode (source='demo')",
            "their predictions and incident links",
            "correlated incidents left with no logs",
            f"alerts and notifications from the '{demo_service.DEMO_RULE_NAME}' rule",
            "the demo alert rule itself",
        ],
        "untouched": [
            "logs from the simulator, uploads, web import or manual classify",
            "user accounts, chat sessions, model artifacts and settings",
        ],
    }
