"""LLM providers for incident summaries and chat.

The mock provider is deterministic, clearly labelled, and answers only from the
incident data it is given. An OpenAI-compatible provider can be enabled with
``LLM_PROVIDER=openai_compatible`` plus ``LLM_API_KEY``; if it fails we fall back
to the mock and record the failed call, so the demo never breaks.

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

__all__ = ["LLMAnswer", "MockProvider", "OpenAICompatibleProvider", "get_provider"]


@dataclass
class LLMAnswer:
    text: str
    citations: list[dict[str, Any]] = field(default_factory=list)
    provider: str = "mock"
    model: str = "mock"
    latency_ms: float = 0.0
    root_cause: str | None = None
    remediation: list[str] = field(default_factory=list)


class Provider(Protocol):
    name: str

    def summarize_incident(self, incident: dict[str, Any], sample_logs: list[str]) -> LLMAnswer: ...

    def chat_answer(
        self, question: str, incidents: list[dict[str, Any]], total_available: int | None = None
    ) -> LLMAnswer: ...


_CATEGORY_CAUSES: dict[str, tuple[str, list[str]]] = {
    "database_error": (
        "Sustained database contention: connection-pool exhaustion and lock waits "
        "starved the application of usable connections.",
        [
            "Raise the connection pool size and add a wait timeout alert.",
            "Kill long-running blocking queries and add the missing index.",
            "Fail the read traffic over to the replica while the primary recovers.",
        ],
    ),
    "api_failure": (
        "An upstream dependency returned 5xx responses and the retry budget was "
        "exhausted, so dependent requests failed fast.",
        [
            "Check the upstream status page and circuit-breaker state.",
            "Reduce retry amplification and enable the cached fallback.",
            "Page the owning team if the 5xx rate stays above 5 % for 10 minutes.",
        ],
    ),
    "login_failure": (
        "Authentication failures clustered around a single credential source, "
        "consistent with expired sessions or a credential-stuffing attempt.",
        [
            "Inspect failed-login source IPs and lock the offending accounts.",
            "Verify the identity provider clock and token TTLs.",
            "Force a session refresh for the affected tenant.",
        ],
    ),
    "payment_issue": (
        "The payment provider rejected or timed out on a batch of charges while "
        "authorisation stayed healthy, so captures were left pending.",
        [
            "Reconcile pending captures against the provider settlement report.",
            "Replay idempotent capture requests with the original idempotency key.",
            "Contact the acquirer if declines exceed the normal baseline.",
        ],
    ),
    "security_alert": (
        "A burst of requests matched a known attack signature against the public "
        "endpoint, suggesting automated probing.",
        [
            "Block the offending source ranges at the edge.",
            "Rotate credentials that may have been exposed.",
            "Review audit logs for successful authentication from the same source.",
        ],
    ),
    "resource_usage": (
        "A node exhausted its memory or disk budget, triggering the kernel to "
        "reclaim resources and restart workers.",
        [
            "Evict or scale the offending workload to a larger node.",
            "Add a memory limit with a graceful restart policy.",
            "Clean up rotated logs and extend the volume.",
        ],
    ),
    "workflow_error": (
        "A workflow transition was rejected because a prerequisite step never "
        "completed, leaving items stuck in the queue.",
        [
            "Replay the failed prerequisite step for the affected items.",
            "Add an alert on queue age for this workflow.",
            "Verify the approval timeout configuration.",
        ],
    ),
    "user_action": (
        "Normal user activity with no failure signature; the cluster reflects a "
        "reporting or export spike rather than an incident.",
        [
            "No remediation required; confirm with the business owner.",
            "Check whether a scheduled report ran at the same time.",
        ],
    ),
    "unknown_anomaly": (
        "The pipeline abstained: these logs do not resemble any known failure "
        "family, so the cause is not established.",
        [
            "Review the raw logs manually and label the cluster.",
            "Compare with the deployment timeline for the same window.",
            "Add a rule or template once the failure mode is understood.",
        ],
    ),
}


class MockProvider:
    """Deterministic, data-grounded narratives. No network, no invented numbers."""

    name = "mock"
    model = "smartlog-mock-v1"

    def summarize_incident(self, incident: dict[str, Any], sample_logs: list[str]) -> LLMAnswer:
        started = time.perf_counter()
        category = str(incident.get("category", "unknown_anomaly"))
        cause, remediation = _CATEGORY_CAUSES.get(category, _CATEGORY_CAUSES["unknown_anomaly"])
        services = incident.get("services") or []
        count = incident.get("log_count", 0)
        window = incident.get("window_minutes")
        text = (
            f"{cause} The burst contains {count} correlated logs"
            + (f" across {', '.join(services)}" if services else "")
            + (f" within a {window}-minute window" if window else "")
            + "."
        )
        if sample_logs:
            text += f" Representative line: \"{sample_logs[0][:180]}\"."
        return LLMAnswer(
            text=text,
            root_cause=cause,
            remediation=remediation,
            provider=self.name,
            model=self.model,
            latency_ms=(time.perf_counter() - started) * 1000,
            citations=[],
        )

    def chat_answer(
        self, question: str, incidents: list[dict[str, Any]], total_available: int | None = None
    ) -> LLMAnswer:
        started = time.perf_counter()
        lowered = question.lower()
        matched = [
            incident
            for incident in incidents
            if any(
                token in lowered
                for token in (
                    str(incident.get("category", "")).replace("_", " "),
                    *(str(service).lower() for service in incident.get("services", [])),
                    str(incident.get("code", "")).lower(),
                )
            )
        ]
        pool = matched or incidents
        if not pool:
            text = (
                "No incidents match that question in the database, so I have nothing to cite. "
                "Start the simulator or upload logs, then ask again."
            )
        else:
            shown = pool[:5]
            lines = [
                f"- {incident['code']}: {incident['title']} "
                f"({incident['severity']}, {incident['status']}, {incident['log_count']} logs)"
                for incident in shown
            ]
            # Only claim the database-wide count when the pool is the whole set;
            # a keyword-narrowed pool is reported by its own size.
            if pool is incidents and total_available:
                total = max(total_available, len(pool))
            else:
                total = len(pool)
            text = (
                f"Showing {len(shown)} of {total} matching incident(s) currently in the database:\n"
                + "\n".join(lines)
                + "\n\nThis answer is generated by the offline mock provider and cites only "
                "incidents stored in SmartLog AI."
            )
        citations = [
            {
                "incident_id": incident["id"],
                "code": incident["code"],
                "snippet": incident["title"],
            }
            for incident in pool[:5]
        ]
        return LLMAnswer(
            text=text,
            citations=citations,
            provider=self.name,
            model=self.model,
            latency_ms=(time.perf_counter() - started) * 1000,
        )


class OpenAICompatibleProvider:
    """Optional provider; falls back to the mock on any error."""

    name = "openai_compatible"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.model = settings.llm_model
        self._fallback = MockProvider()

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
        try:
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
        except Exception:  # noqa: BLE001 - provider failures must not break the API
            answer = self._fallback.summarize_incident(incident, sample_logs)
            answer.provider = f"{self.name}->mock"
            return answer

    def chat_answer(
        self, question: str, incidents: list[dict[str, Any]], total_available: int | None = None
    ) -> LLMAnswer:
        started = time.perf_counter()
        system = (
            "Answer only from the incident list provided. Mention incident codes. "
            "If the data does not contain the answer, say so."
        )
        try:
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
        except Exception:  # noqa: BLE001
            answer = self._fallback.chat_answer(question, incidents)
            answer.provider = f"{self.name}->mock"
            return answer


def get_provider(settings: Settings) -> Provider:
    if settings.llm_provider == "openai_compatible" and settings.llm_api_key:
        return OpenAICompatibleProvider(settings)
    return MockProvider()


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
            ok="->mock" not in answer.provider,
            incident_id=incident_id,
            log_id=log_id,
        )
    )
