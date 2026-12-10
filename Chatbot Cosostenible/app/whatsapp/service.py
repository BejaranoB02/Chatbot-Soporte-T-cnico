import logging

import httpx

from app.core.config import settings

log = logging.getLogger("whatsapp")


async def send_text(
    phone_number_id: str,
    destino: str,
    texto: str,
) -> dict:
    """Envía una respuesta por el número que recibió el mensaje."""
    url = (
        f"https://graph.facebook.com/"
        f"{settings.GRAPH_API_VERSION}/{phone_number_id}/messages"
    )

    payload = {
        "messaging_product": "whatsapp",
        "to": destino,
        "type": "text",
        "text": {"body": texto},
    }

    headers = {
        "Authorization": f"Bearer {settings.WHATSAPP_TOKEN}",
    }

    async with httpx.AsyncClient(timeout=15) as client:
        respuesta = await client.post(
            url,
            json=payload,
            headers=headers,
        )

    if respuesta.status_code >= 400:
        log.error(
            "Error enviando a %s: %s",
            destino,
            respuesta.text,
        )

    return respuesta.json()