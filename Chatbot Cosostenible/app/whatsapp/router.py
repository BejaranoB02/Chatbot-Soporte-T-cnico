from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from app.core.config import settings
from app.whatsapp.processor import procesar_mensaje
from app.whatsapp.security import validar_firma
from app.whatsapp.service import send_text
from app.whatsapp.webhook_service import procesar_webhook

router = APIRouter(tags=["whatsapp"])


@router.get("/webhook")
def verificar_webhook(
    hub_mode: str | None = Query(None, alias="hub.mode"),
    hub_verify_token: str | None = Query(
        None, alias="hub.verify_token"
    ),
    hub_challenge: str | None = Query(
        None, alias="hub.challenge"
    ),
):
    if (
        hub_mode == "subscribe"
        and hub_verify_token == settings.WHATSAPP_VERIFY_TOKEN
        and hub_challenge is not None
    ):
        return PlainTextResponse(hub_challenge)

    raise HTTPException(
        status_code=403,
        detail="Verify token incorrecto",
    )


@router.post("/webhook")
async def recibir_webhook(request: Request):
    cuerpo = await request.body()
    firma = request.headers.get("X-Hub-Signature-256", "")

    if not validar_firma(cuerpo, firma):
        raise HTTPException(
            status_code=403,
            detail="Firma inválida",
        )

    data = await request.json()
    await procesar_webhook(data)

    return {"status": "ok"}