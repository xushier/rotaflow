from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


connect_args = {}
if settings.database_url.startswith("sqlite"):
    connect_args = {"check_same_thread": False}

engine = create_engine(
    settings.database_url, connect_args=connect_args, pool_pre_ping=True
)

if settings.database_url.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def _sqlite_pragma(dbapi_connection, _):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    from . import models  # noqa: F401

    Base.metadata.create_all(engine)
    _upgrade_schema()


def _upgrade_schema() -> None:
    """轻量迁移：为已存在的库补上新增列。"""
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    tables = set(inspector.get_table_names())

    def add_column(table: str, column: str, ddl: str) -> None:
        if table not in tables:
            return
        columns = {item["name"] for item in inspector.get_columns(table)}
        if column in columns:
            return
        with engine.begin() as conn:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {ddl}"))

    add_column(
        "rotation_members",
        "skip_credits",
        "skip_credits INTEGER NOT NULL DEFAULT 0",
    )
    add_column(
        "people",
        "decline_streak",
        "decline_streak INTEGER NOT NULL DEFAULT 0",
    )
    add_column(
        "schedule_rules",
        "holiday_duty",
        "holiday_duty BOOLEAN NOT NULL DEFAULT 1",
    )
    add_column(
        "notify_policies",
        "lead_days",
        "lead_days INTEGER NOT NULL DEFAULT 1",
    )
    if "notify_policies" in tables:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE notify_policies SET lead_days = CAST(substr(stage, 2) AS INTEGER) "
                    "WHERE stage LIKE 'd%' AND substr(stage, 2) GLOB '[0-9]*'"
                )
            )
