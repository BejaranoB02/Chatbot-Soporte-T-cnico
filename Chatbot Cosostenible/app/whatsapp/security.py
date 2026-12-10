import hashlib
import hmac

from app.core.config import settings


def validar_firma(cuerpo: bytes, firma: str) -> bool:
    """Comprueba la firma enviada por Meta."""
    if not settings.META_APP_SECRET:
        return True

    esperada = "sha256=" + hmac.new(
        settings.META_APP_SECRET.encode(),
        cuerpo,
        hashlib.sha256,
    ).hexdigest()

    return hmac.compare_digest(firma, esperada)