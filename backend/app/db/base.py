"""SQLAlchemy 2.0 base, engine factory and SQLite pragmas."""

from __future__ import annotations

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


def create_engine_for(database_url: str) -> Engine:
    connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    engine = create_engine(database_url, connect_args=connect_args, pool_pre_ping=True, future=True)

    if database_url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _record):  # pragma: no cover - driver hook
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

    return engine


def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False, autoflush=False, class_=Session)


def apply_schema_updates(engine: Engine) -> None:
    """Bring existing databases in line with current column definitions.

    ``create_all`` never alters an existing table, so older databases keep the
    historical notification status and the old ``NOT NULL`` level column. Both
    fixes are idempotent and skipped when the table does not exist yet (a fresh
    database is created from the current models).
    """
    tables = set(inspect(engine).get_table_names())
    if "notifications" in tables:
        with engine.begin() as connection:
            # Rewrite legacy/unknown statuses to the current default.
            connection.execute(
                text(
                    "UPDATE notifications SET status = 'pending' "
                    "WHERE status NOT LIKE 'failed:%' "
                    "AND status NOT IN ('pending', 'sent', 'failed', 'delivered')"
                )
            )
    _allow_null_log_level(engine, tables)
    _add_prediction_cluster_label(engine, tables)
    _ensure_notification_schema(engine, tables)


def _ensure_notification_schema(engine: Engine, tables: set[str]) -> None:
    """Make ``notifications.alert_id`` nullable and add ``subject`` column."""
    if "notifications" not in tables:
        return
    columns = {column["name"]: column for column in inspect(engine).get_columns("notifications")}
    if "subject" not in columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE notifications ADD COLUMN subject TEXT"))
        columns = {column["name"]: column for column in inspect(engine).get_columns("notifications")}
    alert_col = columns.get("alert_id")
    if alert_col is None or alert_col.get("nullable", True):
        return
    # Rebuild the table to drop the NOT NULL constraint on alert_id (SQLite).
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE notifications_new ("
                "id INTEGER PRIMARY KEY, "
                "alert_id INTEGER, "
                "channel VARCHAR(12) NOT NULL, "
                "recipient VARCHAR(255) NOT NULL, "
                "status VARCHAR(32) NOT NULL DEFAULT 'pending', "
                "payload TEXT NOT NULL DEFAULT '{}', "
                "subject TEXT, "
                "sent_at DATETIME NOT NULL, "
                "FOREIGN KEY(alert_id) REFERENCES alerts(id) ON DELETE CASCADE"
                ")"
            )
        )
        connection.execute(
            text(
                "INSERT INTO notifications_new "
                "(id, alert_id, channel, recipient, status, payload, subject, sent_at) "
                "SELECT id, alert_id, channel, recipient, status, payload, subject, sent_at "
                "FROM notifications"
            )
        )
        connection.execute(text("DROP TABLE notifications"))
        connection.execute(text("ALTER TABLE notifications_new RENAME TO notifications"))
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_notifications_alert_id ON notifications(alert_id)")
        )


def _add_prediction_cluster_label(engine: Engine, tables: set[str]) -> None:
    """Add ``predictions.cluster_label`` to databases created before stage 3."""
    if "predictions" not in tables:
        return
    columns = {column["name"] for column in inspect(engine).get_columns("predictions")}
    if "cluster_label" in columns:
        return
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE predictions ADD COLUMN cluster_label INTEGER"))


def _allow_null_log_level(engine: Engine, tables: set[str]) -> None:
    """Make ``logs.level`` nullable on databases created before levels were optional.

    SQLite cannot drop a ``NOT NULL`` constraint in place. Rebuilding a populated
    table with its foreign keys and indexes is riskier than it is worth for a
    development database, so only an empty table is recreated; a populated legacy
    database keeps working because every historical row has a level.
    """
    if "logs" not in tables:
        return
    columns = {column["name"]: column for column in inspect(engine).get_columns("logs")}
    level = columns.get("level")
    if level is None or level.get("nullable", True):
        return
    with engine.begin() as connection:
        rows = connection.execute(text("SELECT COUNT(*) FROM logs")).scalar_one()
        if rows:
            return
        connection.execute(text("DROP TABLE logs"))
    from app.db.models import Log

    Log.__table__.create(engine)
