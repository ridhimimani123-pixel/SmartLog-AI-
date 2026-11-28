from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from starlette.concurrency import run_in_threadpool

from app.api.deps import get_current_user, require_role
from app.db.models import User
from app.schemas import BurstIn, SimulatorStartIn
from app.services import simulator as simulator_service

router = APIRouter(prefix="/simulator", tags=["simulator"])


@router.post("/start")
async def start(
    request: Request,
    payload: SimulatorStartIn | None = None,
    user: User = Depends(require_role("admin", "analyst")),
) -> dict:
    interval = payload.interval_seconds if payload else None
    state = await simulator_service.start(request.app, interval)
    return simulator_service.status(request.app)


@router.post("/stop")
async def stop(
    request: Request,
    user: User = Depends(require_role("admin", "analyst")),
) -> dict:
    await simulator_service.stop(request.app)
    return simulator_service.status(request.app)


@router.get("/status")
def status(
    request: Request,
    _: User = Depends(get_current_user),
) -> dict:
    return simulator_service.status(request.app)


@router.post("/burst")
async def burst(
    request: Request,
    payload: BurstIn,
    user: User = Depends(require_role("admin", "analyst")),
) -> dict:
    return await run_in_threadpool(
        simulator_service.burst, request.app, payload.scenario, payload.count
    )
