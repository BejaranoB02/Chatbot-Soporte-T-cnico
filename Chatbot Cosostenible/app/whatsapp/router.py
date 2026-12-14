"""Entrada del webhook: autenticar, validar y guardar antes de confirmar."""
import hmac
import json

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from app.core.config import settings
from app.whatsapp.security import validar_firma
from app.whatsapp.webhook_service import PayloadWhatsAppInvalido, procesar_webhook

router = APIRouter(tags=["WhatsApp"])
MAX_WEBHOOK_BYTES = 1024 * 1024


@router.get("/webhook")
def verificar_webhook(
    hub_mode: str | None = Query(None, alias="hub.mode"),
    hub_verify_token: str | None = Query(None, alias="hub.verify_token"),
    hub_challenge: str | None = Query(None, alias="hub.challenge"),
):
    token = settings.WHATSAPP_VERIFY_TOKEN
    if not token or not token.strip():
        raise HTTPException(503, "El token de verificación de WhatsApp no está configurado.")
    if (hub_mode == "subscribe" and isinstance(hub_verify_token, str)
            and hmac.compare_digest(hub_verify_token.encode(), token.encode())
            and hub_challenge is not None):
        return PlainTextResponse(hub_challenge)
    raise HTTPException(403, "Verificación del webhook incorrecta.")


@router.post("/webhook")
async def recibir_webhook(request: Request):
    if not settings.META_APP_SECRET or not settings.META_APP_SECRET.strip():
        raise HTTPException(503, "El secreto de Meta no está configurado.")
    if not settings.WHATSAPP_TOKEN or not settings.WHATSAPP_TOKEN.strip():
        raise HTTPException(503, "El token de envío de WhatsApp no está configurado.")
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            size = int(content_length)
            if size < 0:
                raise ValueError("Longitud negativa")
        except ValueError as error:
            raise HTTPException(400, "Content-Length no válido.") from error
        if size > MAX_WEBHOOK_BYTES:
            raise HTTPException(413, "La notificación es demasiado grande.")
    cuerpo = bytearray()
    async for fragmento in request.stream():
        cuerpo.extend(fragmento)
        if len(cuerpo) > MAX_WEBHOOK_BYTES:
            raise HTTPException(413, "La notificación es demasiado grande.")
    raw = bytes(cuerpo)
    if not validar_firma(raw, request.headers.get("X-Hub-Signature-256", "")):
        raise HTTPException(403, "Firma inválida.")
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError, RecursionError) as error:
        raise HTTPException(400, "La notificación no contiene JSON válido.") from error
    try:
        encolados = await procesar_webhook(data)
    except PayloadWhatsAppInvalido as error:
        raise HTTPException(400, str(error)) from error
    return {"status": "ok", "encolados": encolados}
