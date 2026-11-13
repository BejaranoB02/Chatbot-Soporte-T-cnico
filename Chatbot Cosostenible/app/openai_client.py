from openai import AsyncOpenAI

from app.core.config import settings


class ErrorConfiguracionOpenAI(RuntimeError):
    pass


def crear_cliente_openai() -> AsyncOpenAI:
    if not settings.OPENAI_API_KEY.strip():
        raise ErrorConfiguracionOpenAI(
            "Falta configurar OPENAI_API_KEY en el archivo .env."
        )

    if not settings.OPENAI_MODEL.strip():
        raise ErrorConfiguracionOpenAI(
            "Falta configurar OPENAI_MODEL en el archivo .env."
        )

    return AsyncOpenAI(
        api_key=settings.OPENAI_API_KEY,
        timeout=30.0,
        max_retries=0,
    )