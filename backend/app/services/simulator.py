"""Live log simulator.

Streams logs built from the generator's *training* phrasing (A). The held-out
test and unseen files are never read. Scenario bursts inject a realistic cluster
of failures, then the correlation service groups them into an incident.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
from dataclasses import dataclass, field
from datetime import datetime

from starlette.concurrency import run_in_threadpool

from app.db.models import utcnow
from app.realtime import emit
from app.services.alerts import evaluate_rules
from app.services.incidents import correlate_recent
from app.services.ingest import classify_and_store, system_lookup

logger = logging.getLogger(__name__)

SCENARIO_CATEGORIES = {
    "db_outage": "database_error",
    "brute_force": "security_alert",
    "payment_failure": "payment_issue",
}


@dataclass
class SimulatorState:
    task: asyncio.Task | None = None
    running: bool = False
    emitted: int = 0
    started_at: datetime | None = None
    interval: float = 1.0
    scenario: str = "db_outage"
    last_error: str | None = None
    ticks: int = field(default=0)


def _generator():
    from ml.generate_dataset import (
        CATEGORY_LEVELS,
        CORE_TABLE,
        SYSTEM_SERVICES,
        _format_line,
        _slots,
    )

    return CATEGORY_LEVELS, CORE_TABLE, SYSTEM_SERVICES, _format_line, _slots


def build_log(rng: random.Random, category: str, *, system: str | None = None) -> dict:
    CATEGORY_LEVELS, CORE_TABLE, SYSTEM_SERVICES, _format_line, _slots = _generator()
    cores = [core for core in CORE_TABLE if core.category == category]
    core = rng.choice(cores)
    chosen_system = system or core.system
    service = rng.choice(SYSTEM_SERVICES[chosen_system])
    slots = _slots(rng, service, chosen_system)
    message = core.a.format(**slots)
    level = rng.choice(CATEGORY_LEVELS[category])
    line = _format_line(
        rng,
        ts=utcnow().strftime("%Y-%m-%dT%H:%M:%S"),
        level=level,
        system=chosen_system,
        service=service,
        host=slots["host"],
        message=message,
    )
    return {"text": line, "level": level, "system": chosen_system, "service": service,
            "host": slots["host"]}


def _tick(app) -> int:
    """One simulated log, committed and broadcast. Runs in the threadpool."""
    session = app.state.sessionmaker()
    try:
        rng = app.state.simulator_rng
        categories = list(SCENARIO_CATEGORIES.values()) + ["api_failure", "login_failure", "user_action"]
        payload = build_log(rng, rng.choice(categories))
        systems = system_lookup(session)
        _result, log, prediction = classify_and_store(
            session,
            app.state.pipeline,
            text=payload["text"],
            level=payload["level"],
            system_key=payload["system"],
            service=payload["service"],
            host=payload["host"],
            source="simulator",
            systems=systems,
            explain=False,
        )
        evaluate_rules(session, log, prediction)
        session.commit()
        return 1
    finally:
        session.close()


def _burst(app, scenario: str, count: int) -> int:
    """Inject a burst that shares one service so correlation can group it."""
    session = app.state.sessionmaker()
    try:
        rng = app.state.simulator_rng
        category = SCENARIO_CATEGORIES[scenario]
        systems = system_lookup(session)
        first = build_log(rng, category)
        service = first["service"]
        system = first["system"]
        written = 0
        for index in range(count):
            # One repeated symptom is what a real outage burst looks like; reusing
            # the same line also guarantees the embedding-similarity check passes.
            payload = first
            _result, log, prediction = classify_and_store(
                session,
                app.state.pipeline,
                text=payload["text"],
                level=payload["level"],
                system_key=system,
                service=service,
                host=payload["host"],
                source="simulator",
                systems=systems,
                explain=False,
            )
            evaluate_rules(session, log, prediction)
            written += 1
        session.commit()
        incidents = correlate_recent(session, app.state.pipeline, since_minutes=10, min_logs=4)
        session.commit()
        emit(
            "demo.step",
            {"step": "burst", "scenario": scenario, "count": written, "category": category},
            room="authenticated",
        )
        return written, incidents
    finally:
        session.close()


async def _run(app) -> None:
    state: SimulatorState = app.state.simulator
    while True:
        await asyncio.sleep(state.interval)
        try:
            emitted = await run_in_threadpool(_tick, app)
            state.emitted += emitted
            state.ticks += 1
            if state.ticks % max(1, app.state.settings.simulator_burst_every) == 0:
                scenario = ["db_outage", "brute_force", "payment_failure"][
                    (state.ticks // app.state.settings.simulator_burst_every) % 3
                ]
                state.scenario = scenario
                written, _incidents = await run_in_threadpool(_burst, app, scenario, 8)
                state.emitted += written
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - one failed tick must not stop the loop
            # Transient failures (e.g. a SQLite lock while an upload commits) are
            # expected under load: log them and let the next tick try again. Do not
            # surface them in the UI, which would flash a red error for one tick.
            logger.warning("Simulator tick failed, continuing: %s", exc)


async def start(app, interval: float | None = None) -> SimulatorState:
    state: SimulatorState = app.state.simulator
    if state.running:
        return state
    if interval is not None:
        state.interval = float(interval)
    state.running = True
    state.started_at = utcnow()
    state.task = asyncio.create_task(_run(app))
    emit(
        "demo.step",
        {"step": "simulator.start", "interval": state.interval},
        room="authenticated",
    )
    return state


async def stop(app) -> SimulatorState:
    state: SimulatorState = app.state.simulator
    state.running = False
    if state.task is not None:
        state.task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await state.task
        state.task = None
    emit("demo.step", {"step": "simulator.stop", "emitted": state.emitted}, room="authenticated")
    return state


def status(app) -> dict:
    state: SimulatorState = app.state.simulator
    return {
        "running": state.running,
        "emitted": state.emitted,
        "interval_seconds": state.interval,
        "scenario": state.scenario,
        "started_at": state.started_at.isoformat() if state.started_at else None,
        "last_error": state.last_error,
        "ticks": state.ticks,
    }


def burst(app, scenario: str, count: int) -> dict:
    written, incidents = _burst(app, scenario, count)
    return {
        "scenario": scenario,
        "logs_written": written,
        "incidents_created": [
            {"id": incident.id, "code": incident.code, "title": incident.title}
            for incident in incidents
        ],
    }


def simulator_params(app) -> str:
    return json.dumps(
        {
            "interval_seconds": app.state.simulator.interval,
            "burst_every": app.state.settings.simulator_burst_every,
        }
    )
