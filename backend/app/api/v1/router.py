from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.endpoints import (
    admin,
    analytics,
    anomalies,
    auth,
    chat,
    demo,
    incidents,
    logs,
    models,
    rules,
    simulator,
    uploads,
    web,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(auth.users_router)
api_router.include_router(logs.router)
api_router.include_router(uploads.router)
api_router.include_router(web.router)
api_router.include_router(incidents.router)
api_router.include_router(incidents.feedback_router)
api_router.include_router(analytics.router)
api_router.include_router(models.router)
api_router.include_router(anomalies.router)
api_router.include_router(rules.router)
api_router.include_router(rules.alerts_router)
api_router.include_router(rules.notifications_router)
api_router.include_router(chat.router)
api_router.include_router(admin.router)
api_router.include_router(simulator.router)
api_router.include_router(demo.router)
