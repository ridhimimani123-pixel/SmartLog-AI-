"""Idempotent database seeding.

Seeds the three demo accounts, the four systems, default settings, the default
alert rules and an *active* model-run row built from the real
``artifacts/metrics.json`` so the Model Performance page has honest numbers from
the first request.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.constants import (
    CATEGORY_SEVERITY_FLOOR,
    CONFIDENCE_WEIGHTS,
    NOVELTY_SENSITIVITY_LEVELS,
    OOD_ABSTAIN_PROBABILITY,
    OOD_ABSTAIN_RISK,
    ABSTAIN_PROBABILITY,
)
from app.core.security import hash_password
from app.db.models import ModelClassMetric, ModelRun, Setting, System, User
from app.db.models import AlertRule

DEMO_USERS = (
    ("admin@smartlog.ai", "Admin@123", "Ada Admin", "admin"),
    ("analyst@smartlog.ai", "Analyst@123", "Noah Analyst", "analyst"),
    ("viewer@smartlog.ai", "Viewer@123", "Vera Viewer", "viewer"),
)

SYSTEMS = (
    ("crm", "CRM", "#22d3ee"),
    ("hrms", "HRMS", "#a78bfa"),
    ("billing", "Billing", "#f97316"),
    ("cloud", "Cloud", "#6366f1"),
)


def avatar_color(email: str) -> str:
    palette = ("#22d3ee", "#6366f1", "#a78bfa", "#f97316", "#34d399", "#f472b6")
    digest = hashlib.sha256(email.encode()).digest()[0]
    return palette[digest % len(palette)]


def _seed_users(db: Session) -> None:
    existing = {email for (email,) in db.execute(select(User.email)).all()}
    for email, password, full_name, role in DEMO_USERS:
        if email in existing:
            continue
        db.add(
            User(
                email=email,
                hashed_password=hash_password(password),
                full_name=full_name,
                role=role,
                avatar_color=avatar_color(email),
            )
        )
    db.flush()


def _seed_systems(db: Session) -> None:
    existing = {key for (key,) in db.execute(select(System.key)).all()}
    for key, name, color in SYSTEMS:
        if key not in existing:
            db.add(System(key=key, name=name, color=color))
    db.flush()


def _seed_settings(db: Session, settings: Settings, artifacts: Path) -> None:
    defaults = {
        "confidence_bands": {"high": 85, "medium": 60},
        "confidence_weights": CONFIDENCE_WEIGHTS,
        "ood_threshold": OOD_ABSTAIN_RISK,
        "abstain_probability": ABSTAIN_PROBABILITY,
        "ood_abstain_probability": OOD_ABSTAIN_PROBABILITY,
        "novelty_sensitivity": list(NOVELTY_SENSITIVITY_LEVELS),
        "category_floors": CATEGORY_SEVERITY_FLOOR,
        "theme_default": "dark",
        "llm_provider": settings.llm_provider,
        "simulator_params": {
            "interval_seconds": settings.simulator_interval_seconds,
            "burst_every": settings.simulator_burst_every,
        },
    }
    calibration = artifacts / "calibration.json"
    if calibration.exists():
        payload = json.loads(calibration.read_text(encoding="utf-8"))
        defaults["dbscan_params"] = payload.get("dbscan", {})
        defaults["ood_calibration"] = payload.get("ood", {})

    existing = {key for (key,) in db.execute(select(Setting.key)).all()}
    for key, value in defaults.items():
        if key not in existing:
            db.add(Setting(key=key, value=json.dumps(value)))
    db.flush()


def _seed_rules(db: Session) -> None:
    if db.execute(select(func.count(AlertRule.id))).scalar_one() > 0:
        return
    rules = (
        AlertRule(
            name="Critical payment failures",
            description="More than 3 critical payment issues within 2 minutes.",
            condition=json.dumps(
                {"category": "payment_issue", "severity_min": "Critical", "count": 3, "window_seconds": 120}
            ),
            channels=json.dumps(["email", "slack", "pagerduty"]),
        ),
        AlertRule(
            name="Brute-force login burst",
            description="5 login failures from the same window in 2 minutes.",
            condition=json.dumps(
                {"category": "login_failure", "count": 5, "window_seconds": 120}
            ),
            channels=json.dumps(["email", "slack"]),
        ),
        AlertRule(
            name="Log volume spike",
            description="Rolling z-score spike in ingest volume (system rule).",
            condition=json.dumps({"category": None, "count": 10, "window_seconds": 300, "spike": True}),
            channels=json.dumps(["email"]),
        ),
    )
    db.add_all(rules)
    db.flush()


def _seed_model_run(db: Session, artifacts: Path) -> None:
    if db.execute(select(func.count(ModelRun.id))).scalar_one() > 0:
        return
    metrics_path = artifacts / "metrics.json"
    if not metrics_path.exists():
        return
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    test = metrics["test"]
    per_class = test.get("per_class", [])
    total_support = sum(row["support"] for row in per_class) or 1
    weighted_f1 = sum(row["f1"] * row["support"] for row in per_class) / total_support
    revision = "v2-final"
    run = ModelRun(
        version=revision,
        n_train=int(metrics.get("dataset", {}).get("train_pool") or 0),
        n_test=int(test.get("n") or 0),
        n_feedback_rows=0,
        accuracy=float(test["accuracy"]),
        macro_f1=float(test["macro_f1"]),
        weighted_f1=float(weighted_f1),
        ece=float(test["ece"]["calibrated"]),
        brier=float(test["brier"]["calibrated"]),
        top3_accuracy=float(test["top3_accuracy"]),
        calibration_method=str(metrics["model"].get("calibration_method", "sigmoid")),
        artifact_dir="artifacts",
        is_active=True,
        notes=(
            "Seeded from artifacts/metrics.json (v2 OOD revision). "
            f"Answered ECE {test['ece']['confidence']:.4f}, coverage {test['coverage']:.3f}."
        ),
    )
    db.add(run)
    db.flush()
    for row in per_class:
        db.add(
            ModelClassMetric(
                model_run_id=run.id,
                category=row["category"],
                precision=row["precision"],
                recall=row["recall"],
                f1=row["f1"],
                support=row["support"],
            )
        )
    db.flush()


def seed_database(db: Session, settings: Settings) -> None:
    artifacts = settings.artifacts_path
    _seed_users(db)
    _seed_systems(db)
    _seed_settings(db, settings, artifacts)
    _seed_rules(db)
    _seed_model_run(db, artifacts)
    db.commit()
