"""Idempotent database seeding.

Creates default settings, the default alert rules and an *active* model-run row
built from the real ``artifacts/metrics.json`` so the Model Performance page has
honest numbers from the first request.

No account is seeded by default. When ``ADMIN_EMAIL`` and ``ADMIN_PASSWORD`` are
both set and the database has no users yet, exactly one admin is created from
them; otherwise nothing is created and the first account is made by registering.
Systems are not seeded either: they are created on ingest from the real source.
"""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.avatar import avatar_color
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
from app.db.models import ModelClassMetric, ModelRun, Setting, User
from app.db.models import AlertRule


def bootstrap_admin(db: Session, settings: Settings) -> None:
    """Create one admin from ADMIN_EMAIL / ADMIN_PASSWORD when there are no users."""
    email = (settings.admin_email or "").strip().lower()
    password = settings.admin_password or ""
    if not email or not password:
        return
    if db.execute(select(func.count(User.id))).scalar_one() > 0:
        return
    db.add(
        User(
            email=email,
            hashed_password=hash_password(password),
            full_name="Administrator",
            role="admin",
            avatar_color=avatar_color(email),
        )
    )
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
            description=(
                "DISABLED: 'payment_issue' with severity 'Critical' never occurs in "
                "real classified logs (only 2 payment_issue rows, both High). "
                "Flagged so it cannot silently never fire; re-enable with a real "
                "category/severity if needed."
            ),
            condition=json.dumps(
                {"category": "payment_issue", "severity_min": "Critical", "count": 3, "window_seconds": 120}
            ),
            channels=json.dumps(["email", "slack", "pagerduty"]),
            enabled=False,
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
    bootstrap_admin(db, settings)
    _seed_settings(db, settings, artifacts)
    _seed_rules(db)
    _seed_model_run(db, artifacts)
    db.commit()
