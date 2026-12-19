import os
from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from app.core.config import get_settings
from app.core.database import engine as app_engine

settings = get_settings()

_has_separate_platform_db = bool(settings.platform_database_url)
_platform_url = settings.platform_database_url or settings.database_url
_is_sqlite = _platform_url.startswith("sqlite")

if _has_separate_platform_db:
    _kwargs: dict = {"pool_pre_ping": True}
    if _is_sqlite:
        _kwargs["connect_args"] = {"check_same_thread": False}
    elif os.getenv("VERCEL"):
        _kwargs.update({"pool_size": 2, "max_overflow": 2, "pool_recycle": 300})
    platform_engine = create_engine(_platform_url, **_kwargs)
else:
    platform_engine = app_engine

# If separate DB or SQLite, map "platform" schema -> default schema;
# if sharing the same Postgres DB, keep tables cleanly isolated inside schema "platform".
if _has_separate_platform_db or _is_sqlite:
    platform_engine = platform_engine.execution_options(schema_translate_map={"platform": None})

PlatformSessionLocal = sessionmaker(bind=platform_engine, autoflush=False, autocommit=False)


class PlatformBase(DeclarativeBase):
    __allow_unmapped__ = True


def init_platform_schema(bind_engine=None) -> None:
    target = bind_engine or platform_engine
    if target.dialect.name == "postgresql" and not _has_separate_platform_db:
        with target.begin() as conn:
            conn.execute(text("CREATE SCHEMA IF NOT EXISTS platform"))
    PlatformBase.metadata.create_all(bind=target)


def get_platform_db():
    db = PlatformSessionLocal()
    try:
        yield db
    finally:
        db.close()
