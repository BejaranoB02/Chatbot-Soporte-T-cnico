"""Motor y sesiones. Importar este módulo no abre una conexión a la BD."""

from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings


def utcnow() -> datetime:
    """Fecha UTC sin zona: convención única para SQLite y PostgreSQL."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


_engine_options = {"pool_pre_ping": True}
if settings.DATABASE_URL.startswith("sqlite"):
    _engine_options["connect_args"] = {"check_same_thread": False, "timeout": 5.0}
    if settings.DATABASE_URL in {"sqlite://", "sqlite:///:memory:"}:
        _engine_options["poolclass"] = StaticPool

engine = create_engine(settings.DATABASE_URL, **_engine_options)

if engine.dialect.name == "sqlite":
    @event.listens_for(engine, "connect")
    def _configure_sqlite(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
        finally:
            cursor.close()


SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
    bind=engine,
)
Base = declarative_base()


def init_db() -> None:
    """Crea las tablas del MVP en una BD nueva; conserva los datos existentes.

    Los cambios posteriores de esquema requieren una migración explícita:
    create_all no modifica columnas de tablas que ya existen.
    """
    from app.db import models  # noqa: F401 — registra las tablas en Base.

    if engine.dialect.name == "sqlite" and engine.url.database not in {None, "", ":memory:"}:
        Path(engine.url.database).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
