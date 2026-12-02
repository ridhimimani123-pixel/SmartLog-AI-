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
                    "WHERE status NOT IN ('pending', 'sent', 'failed', 'delivered')"
                )
            )
    _allow_null_log_level(engine, tables)
    _add_prediction_cluster_label(engine, tables)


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
