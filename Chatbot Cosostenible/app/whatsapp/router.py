"""
Módulo WhatsApp Cloud API  –  Freiner Martínez
------------------------------------------------
Router de FastAPI con:
  GET  /webhook  -> verificación que hace Meta al registrar el webhook
  POST /webhook  -> recepción de mensajes y estados de los números
  send_text()    -> envío de mensajes por el MISMO número que recibió

Brian solo tiene que incluirlo en su app:
    from app.whatsapp.router import router as whatsapp_router
    app.include_router(whatsapp_router)
"""
import hashlib
import hmac
import logging
import os

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

log = logging.getLogger("whatsapp")
router = APIRouter(tags=["whatsapp"])

# Todo sale del archivo .env (NUNCA se sube a GitHub)
WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN", "")
VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "")
APP_SECRET = os.getenv("META_APP_SECRET", "")          # opcional, para validar firma
GRAPH_VERSION = os.getenv("GRAPH_API_VERSION", "v25.0")  # copiar la versión que muestra el panel de Meta

# Anti-duplicados simple (Meta puede reenviar el mismo mensaje).
# Cuando Brian tenga la tabla de mensajes, esto se reemplaza por una consulta a la BD.
_vistos: set[str] = set()


# ---------- 1. Verificación del webhook (Meta llama esto una sola vez) ----------
@router.get("/webhook")
def verificar_webhook(
    hub_mode: str = Query(None, alias="hub.mode"),
    hub_verify_token: str = Query(None, alias="hub.verify_token"),
    hub_challenge: str = Query(None, alias="hub.challenge"),
):
    if hub_mode == "subscribe" and hub_verify_token == VERIFY_TOKEN:
        return PlainTextResponse(hub_challenge)  # Meta exige devolver el challenge tal cual
    raise HTTPException(status_code=403, detail="Verify token incorrecto")


# ---------- 2. Recepción de mensajes ----------
@router.post("/webhook")
async def recibir_webhook(request: Request):
    cuerpo = await request.body()

    if APP_SECRET:  # comprobar que la petición viene realmente de Meta
        firma = request.headers.get("X-Hub-Signature-256", "")
        esperada = "sha256=" + hmac.new(APP_SECRET.encode(), cuerpo, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(firma, esperada):
            raise HTTPException(status_code=403, detail="Firma inválida")

    data = await request.json()
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            # ¿Cuál de los 4 números empresariales recibió el mensaje?
            phone_number_id = value.get("metadata", {}).get("phone_number_id")

            # Estados de mensajes enviados: sent / delivered / read / failed
            for st in value.get("statuses", []):
                log.info("Estado %s -> %s (número %s)", st.get("id"), st.get("status"), phone_number_id)

            for msg in value.get("messages", []):
                if msg["id"] in _vistos:
                    continue
                _vistos.add(msg["id"])

                cliente = msg["from"]  # número del cliente, ej. 573001234567
                texto = msg.get("text", {}).get("body", "") if msg.get("type") == "text" else ""
                log.info("Mensaje de %s al número %s: %s", cliente, phone_number_id, texto)

                # ----> Aquí se conecta con Brian (guardar en BD / contexto)
                #       y con Juan (respuesta de OpenAI). Por ahora, eco:
                respuesta = await procesar_mensaje(phone_number_id, cliente, texto)
                await send_text(phone_number_id, cliente, respuesta)

    return {"status": "ok"}  # responder 200 rápido o Meta reintenta


async def procesar_mensaje(phone_number_id: str, cliente: str, texto: str) -> str:
    """Punto de enganche: Brian/Juan reemplazan esto por la lógica real."""
    return f"Recibido: {texto}" if texto else "Por ahora solo entiendo mensajes de texto."


# ---------- 3. Envío de mensajes ----------
async def send_text(phone_number_id: str, destino: str, texto: str) -> dict:
    url = f"https://graph.facebook.com/{GRAPH_VERSION}/{phone_number_id}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": destino,
        "type": "text",
        "text": {"body": texto},
    }
    headers = {"Authorization": f"Bearer {WHATSAPP_TOKEN}"}
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.post(url, json=payload, headers=headers)
    if r.status_code >= 400:
        log.error("Error enviando a %s: %s", destino, r.text)
    return r.json()
