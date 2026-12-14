"""Verificación de origen de las notificaciones de Meta."""
import hashlib
import hmac
import re

from app.core.config import settings


def validar_firma(cuerpo: bytes, firma: str) -> bool:
    """No acepta solicitudes sin secreto ni firmas con formato incorrecto."""
    secreto = settings.META_APP_SECRET
    if not secreto or not secreto.strip():
        return False
    if not isinstance(firma, str) or not re.fullmatch(r"sha256=[0-9a-fA-F]{64}", firma):
        return False
    esperada = "sha256=" + hmac.new(
        secreto.encode("utf-8"), cuerpo, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(firma.lower(), esperada)
