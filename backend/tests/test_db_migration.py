from __future__ import annotations

from pathlib import Path

from sqlalchemy import select


def test_schema_update_rewrites_legacy_notification_status(tmp_path: Path) -> None:
    from app.db.base import Base, apply_schema_updates, create_engine_for, session_factory
    from app.db.models import Alert, AlertRule, Notification

    engine = create_engine_for(f"sqlite:///{tmp_path / 'legacy.db'}")
    Base.metadata.create_all(engine)
    sessions = session_factory(engine)
    session = sessions()
    try:
        rule = AlertRule(name="legacy rule", condition="{}", channels='["email"]')
        session.add(rule)
        session.flush()
        alert = Alert(
            rule_id=rule.id,
            message="legacy alert",
            severity="High",
            matched_count=1,
            status="open",
        )
        session.add(alert)
        session.flush()
        notification = Notification(
            alert_id=alert.id,
            channel="email",
            recipient="legacy-recipient",
            status="pending",
            payload="{}",
        )
        session.add(notification)
        session.commit()
        # Simulate a row written before the default changed.
        notification.status = "simulated"
        session.commit()
    finally:
        session.close()

    apply_schema_updates(engine)

    session = sessions()
    try:
        statuses = list(session.execute(select(Notification.status)).scalars())
    finally:
        session.close()
        engine.dispose()
    assert statuses == ["pending"]
