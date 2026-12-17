"""Configuración central; el modo local funciona sin servicios externos."""

import os
from pathlib import Path

from dotenv import load_dotenv


ROOT_DIR = Path(__file__).resolve().parents[2]
ENV_PATH = ROOT_DIR / ".env"
load_dotenv(ENV_PATH, override=False)


def _value(name: str, default: str = "", aliases: tuple[str, ...] = ()) -> str:
    # Un nombre canónico presente, incluso vacío, tiene prioridad. Vaciar una
    # credencial no debe reactivar por sorpresa otra variable antigua.
    if name in os.environ:
        return os.environ[name].strip()
    for alias in aliases:
        if alias in os.environ:
            return os.environ[alias].strip()
    return default


def _positive_int(name: str, default: int) -> int:
    raw = _value(name, str(default)) or str(default)
    try:
        result = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} debe ser un número entero positivo.") from exc
    if result < 1:
        raise ValueError(f"{name} debe ser un número entero positivo.")
    return result


def _choice(name: str, default: str, allowed: set[str]) -> str:
    value = (_value(name, default) or default).lower()
    if value not in allowed:
        raise ValueError(f"{name} debe ser uno de: {', '.join(sorted(allowed))}.")
    return value


def _database_url() -> str:
    url = _value("DATABASE_URL")
    if not url:
        return f"sqlite:///{(ROOT_DIR / 'data' / 'chatbot.db').as_posix()}"
    # El paquete declara psycopg2-binary; no depende del driver por defecto
    # que seleccione una versión concreta de SQLAlchemy.
    if url.startswith("postgres://"):
        return "postgresql+psycopg2://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


def _knowledge_dir() -> Path:
    configured = Path(_value("KNOWLEDGE_DIR", "knowledge/documentos") or "knowledge/documentos")
    return configured if configured.is_absolute() else (ROOT_DIR / configured).resolve()


class Settings:
    APP_NAME = _value("APP_NAME", "Chatbot Soporte Técnico CoSostenible")
    APP_VERSION = "0.2.0"
    APP_ENV = _choice("APP_ENV", "local", {"local", "production"})
    CHAT_MODE = _choice("CHAT_MODE", "simulado", {"simulado", "openai"})
    DATABASE_URL = _database_url()

    OPENAI_API_KEY = _value("OPENAI_API_KEY")
    OPENAI_MODEL = _value("OPENAI_MODEL")
    SUPPORT_INTEGRATION = _value("SUPPORT_INTEGRATION", "0") == "1"
    CHAT_RESET_HOURS = _positive_int("CHAT_RESET_HOURS", 12)
    MAX_HISTORY_MESSAGES = _positive_int("MAX_HISTORY_MESSAGES", 12)
    MAX_OUTPUT_TOKENS = _positive_int("MAX_OUTPUT_TOKENS", 700)
    KNOWLEDGE_DIR = _knowledge_dir()

    WHATSAPP_TOKEN = _value("WHATSAPP_TOKEN", aliases=("WHATSAPP_ACCESS_TOKEN",))
    WHATSAPP_VERIFY_TOKEN = _value("WHATSAPP_VERIFY_TOKEN", aliases=("VERIFY_TOKEN",))
    META_APP_SECRET = _value("META_APP_SECRET", aliases=("WHATSAPP_APP_SECRET",))
    GRAPH_API_VERSION = _value(
        "GRAPH_API_VERSION", "v25.0", aliases=("WHATSAPP_API_VERSION", "GRAPH_VERSION")
    ) or "v25.0"
    WHATSAPP_PHONE_NUMBER_ID = _value("WHATSAPP_PHONE_NUMBER_ID")
    WHATSAPP_BUSINESS_ACCOUNT_ID = _value("WHATSAPP_BUSINESS_ACCOUNT_ID")

    ADMIN_API_TOKEN = _value("ADMIN_API_TOKEN")
    CHAT_API_TOKEN = _value("CHAT_API_TOKEN")
    RATE_LIMIT_PER_MINUTE = _positive_int("RATE_LIMIT_PER_MINUTE", 20)
    WHATSAPP_FLOW_ID = _value("WHATSAPP_FLOW_ID")
    WHATSAPP_FLOW_SCREEN = _value("WHATSAPP_FLOW_SCREEN", "SURVEY")
    MAX_QUEUE_ATTEMPTS = _positive_int("MAX_QUEUE_ATTEMPTS", 3)


settings = Settings()
