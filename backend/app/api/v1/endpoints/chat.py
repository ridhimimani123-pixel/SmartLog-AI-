from __future__ import annotations

import json
import time

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, get_settings
from app.core.config import Settings
from app.db.models import ChatMessage, ChatSession, Incident, User
from app.schemas import ChatIn
from app.services.chat import rule_based_answer
from app.services.llm import NOT_CONFIGURED_MESSAGE, get_provider, log_llm_call

router = APIRouter(prefix="/chat", tags=["chat"])

MAX_INCIDENT_CONTEXT = 20


@router.get("/config")
def chat_config(
    settings: Settings = Depends(get_settings),
    _: User = Depends(get_current_user),
) -> dict:
    provider = get_provider(settings)
    return {
        "configured": provider is not None,
        "provider": provider.name if provider is not None else None,
        "message": None if provider is not None else NOT_CONFIGURED_MESSAGE,
    }


def _incident_context(db: Session, question: str) -> list[dict]:
    query = select(Incident)
    if "open" in question.lower():
        # A question about open incidents must see open incidents only, worst first.
        query = query.where(Incident.status == "open").order_by(
            case(
                (Incident.severity == "Critical", 3),
                (Incident.severity == "High", 2),
                (Incident.severity == "Medium", 1),
                else_=0,
            ).desc(),
            Incident.created_at.desc(),
        )
    else:
        query = query.order_by(Incident.created_at.desc())
    rows = db.execute(query.limit(MAX_INCIDENT_CONTEXT)).scalars()
    return [
        {
            "id": incident.id,
            "code": incident.code,
            "title": incident.title,
            "status": incident.status,
            "severity": incident.severity,
            "category": incident.category,
            "services": json.loads(incident.services or "[]"),
            "log_count": incident.log_count,
            "root_cause": incident.root_cause,
        }
        for incident in rows
    ]


@router.post("")
def chat(
    payload: ChatIn,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    user: User = Depends(get_current_user),
) -> dict:
    provider = get_provider(settings)

    if payload.session_id is not None:
        session = db.get(ChatSession, payload.session_id)
        if session is None or session.user_id != user.id:
            raise HTTPException(status_code=404, detail="chat session not found")
    else:
        session = ChatSession(user_id=user.id, title=payload.message[:80])
        db.add(session)
        db.flush()

    db.add(ChatMessage(session_id=session.id, role="user", content=payload.message, citations="[]"))
    db.flush()

    started = time.perf_counter()
    if provider is None:
        answer = rule_based_answer(db, payload.message)
    else:
        total_available = None
        if "open" in payload.message.lower():
            total_available = int(
                db.execute(
                    select(func.count(Incident.id)).where(Incident.status == "open")
                ).scalar_one()
            )
        try:
            answer = provider.chat_answer(
                payload.message, _incident_context(db, payload.message), total_available=total_available
            )
        except Exception as exc:  # noqa: BLE001 - report provider failures as errors, never canned text
            db.rollback()
            raise HTTPException(status_code=502, detail=f"LLM provider failed: {exc}") from exc
    answer.latency_ms = (time.perf_counter() - started) * 1000

    message = ChatMessage(
        session_id=session.id,
        role="assistant",
        content=answer.text,
        citations=json.dumps(answer.citations),
        latency_ms=answer.latency_ms,
    )
    db.add(message)
    log_llm_call(db, task="chat", answer=answer, prompt_preview=payload.message)
    db.commit()
    db.refresh(message)

    return {
        "session_id": session.id,
        "message_id": message.id,
        "answer": answer.text,
        "citations": answer.citations,
        "provider": answer.provider,
        "label": answer.provider,
        "latency_ms": round(answer.latency_ms, 3),
    }


@router.get("/sessions")
def list_sessions(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    rows = db.execute(
        select(ChatSession).where(ChatSession.user_id == user.id).order_by(ChatSession.id.desc())
    ).scalars()
    return {
        "items": [
            {"id": row.id, "title": row.title, "created_at": row.created_at.isoformat()}
            for row in rows
        ]
    }


@router.get("/sessions/{session_id}")
def get_session(
    session_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    session = db.get(ChatSession, session_id)
    if session is None or session.user_id != user.id:
        raise HTTPException(status_code=404, detail="chat session not found")
    messages = db.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.id)
    ).scalars()
    return {
        "id": session.id,
        "title": session.title,
        "messages": [
            {
                "id": message.id,
                "role": message.role,
                "content": message.content,
                "citations": json.loads(message.citations or "[]"),
                "latency_ms": message.latency_ms,
                "created_at": message.created_at.isoformat(),
            }
            for message in messages
        ],
    }


@router.delete("/sessions/{session_id}", status_code=204)
def delete_session(
    session_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    session = db.get(ChatSession, session_id)
    if session is None or session.user_id != user.id:
        raise HTTPException(status_code=404, detail="chat session not found")
    db.delete(session)
    db.commit()
    return Response(status_code=204)
