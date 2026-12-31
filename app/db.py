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
    if "rotation_members" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("rotation_members")}
    if "skip_credits" not in columns:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "ALTER TABLE rotation_members "
                    "ADD COLUMN skip_credits INTEGER NOT NULL DEFAULT 0"
                )
            )
