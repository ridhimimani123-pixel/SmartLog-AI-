"""LLM providers for incident summaries and chat.

No provider is enabled by default. With ``LLM_PROVIDER=none`` (the default) the
API reports that the LLM is not configured; incident summaries fall back to a
plain template built from the stored incident facts. Set
``LLM_PROVIDER=openai_compatible`` plus ``LLM_API_KEY`` to enable a real model.
Provider failures are reported as errors instead of being replaced with canned
text.

Stage-4 classification labels are *not* produced here: the serving pipeline keeps
its own ``NullLLMProvider`` so no label can ever be fabricated in Phase 3.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models import LLMCall

__all__ = [
    "LLMAnswer",
    "NOT_CONFIGURED_MESSAGE",
    "OpenAICompatibleProvider",
    "Provider",
    "TEMPLATE_LABEL",
    "get_provider",
    "log_llm_call",
    "template_summary",
]

TEMPLATE_LABEL = "Template summary (LLM not configured)"
NOT_CONFIGURED_MESSAGE = "LLM not configured. Set LLM_PROVIDER and an API key to enable it."
TEMPLATE_PROVIDER = "template"


@dataclass
class LLMAnswer:
    text: str
    citations: list[dict[str, Any]] = field(default_factory=list)
    provider: str = ""
    model: str = ""
    latency_ms: float = 0.0
    root_cause: str | None = None
    remediation: list[str] = field(default_factory=list)


class Provider(Protocol):
    name: str

    def summarize_incident(self, incident: dict[str, Any], sample_logs: list[str]) -> LLMAnswer: ...

    def chat_answer(
        self, question: str, incidents: list[dict[str, Any]], total_available: int | None = None
    ) -> LLMAnswer: ...


def template_summary(incident: dict[str, Any], sample_logs: list[str]) -> LLMAnswer:
    """Summarise an incident from its stored facts, without inventing a cause."""
    started = time.perf_counter()
    category = str(incident.get("category") or "unknown_anomaly")
    services = incident.get("services") or []
    count = int(incident.get("log_count") or 0)
    window = incident.get("window_minutes")
    severity = incident.get("severity")
    text = f"{count} correlated log{'s' if count != 1 else ''} classified as {category.replace('_', ' ')}"
    if services:
        text += f" across {', '.join(str(service) for service in services)}"
    if window:
        text += f" within a {window}-minute window"
    if severity:
        text += f"; highest severity {severity}"
    text += "."
    if sample_logs:
        text += f' Representative line: "{sample_logs[0][:180]}".'
    return LLMAnswer(
        text=text,
        root_cause=text,
        remediation=[],
        provider=TEMPLATE_PROVIDER,
        model=TEMPLATE_PROVIDER,
        latency_ms=(time.perf_counter() - started) * 1000,
    )


class OpenAICompatibleProvider:
    """Real OpenAI-compatible provider; failures propagate to the caller."""

    name = "openai_compatible"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.model = settings.llm_model

    def _chat(self, system: str, user: str) -> str:
        if not self.settings.llm_api_key:
            raise RuntimeError("LLM_API_KEY is not configured")
        response = httpx.post(
            f"{self.settings.llm_base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {self.settings.llm_api_key}"},
            json={
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": 0.2,
            },
            timeout=20.0,
        )
        response.raise_for_status()
        payload = response.json()
        return str(payload["choices"][0]["message"]["content"]).strip()

    def summarize_incident(self, incident: dict[str, Any], sample_logs: list[str]) -> LLMAnswer:
        started = time.perf_counter()
        system = (
            "You are an SRE assistant. Summarise the incident using only the supplied "
            "facts. Return JSON with keys root_cause (string) and remediation (array of strings)."
        )
        user = json.dumps({"incident": incident, "sample_logs": sample_logs[:5]})
        raw = self._chat(system, user)
        parsed = json.loads(raw)
        return LLMAnswer(
            text=str(parsed.get("root_cause", raw)),
            root_cause=str(parsed.get("root_cause", "")),
            remediation=[str(item) for item in parsed.get("remediation", [])],
            provider=self.name,
            model=self.model,
            latency_ms=(time.perf_counter() - started) * 1000,
        )

    def chat_answer(
        self, question: str, incidents: list[dict[str, Any]], total_available: int | None = None
    ) -> LLMAnswer:
        started = time.perf_counter()
        system = (
            "Answer only from the incident list provided. Mention incident codes. "
            "If the data does not contain the answer, say so."
        )
        text = self._chat(system, json.dumps({"question": question, "incidents": incidents}))
        citations = [
            {"incident_id": incident["id"], "code": incident["code"], "snippet": incident["title"]}
            for incident in incidents[:5]
        ]
        return LLMAnswer(
            text=text,
            citations=citations,
            provider=self.name,
            model=self.model,
            latency_ms=(time.perf_counter() - started) * 1000,
        )


def get_provider(settings: Settings) -> Provider | None:
    """Return a configured provider, or ``None`` when no LLM is configured."""
    provider = (settings.llm_provider or "none").strip().lower()
    if provider in ("", "none", "disabled"):
        return None
    if provider == "openai_compatible" and settings.llm_api_key:
        return OpenAICompatibleProvider(settings)
    return None


def log_llm_call(
    db: Session,
    *,
    task: str,
    answer: LLMAnswer,
    prompt_preview: str,
    incident_id: int | None = None,
    log_id: int | None = None,
) -> None:
    db.add(
        LLMCall(
            task=task,
            provider=answer.provider,
            model=answer.model,
            prompt_preview=prompt_preview[:500],
            latency_ms=answer.latency_ms,
            ok=answer.provider not in ("", TEMPLATE_PROVIDER),
            incident_id=incident_id,
            log_id=log_id,
        )
    )
