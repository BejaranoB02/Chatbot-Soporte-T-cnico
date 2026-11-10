import logging

from app.whatsapp.processor import procesar_mensaje
from app.whatsapp.service import send_text

log = logging.getLogger("whatsapp")

# Registro temporal de duplicados. Después se conectará a la BD.
_vistos: set[str] = set()


async def procesar_webhook(data: dict) -> None:
    """Lee las notificaciones de Meta y responde a los mensajes."""
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            phone_number_id = value.get("metadata", {}).get(
                "phone_number_id"
            )

            for estado in value.get("statuses", []):
                log.info(
                    "Estado %s -> %s (número %s)",
                    estado.get("id"),
                    estado.get("status"),
                    phone_number_id,
                )

            for mensaje in value.get("messages", []):
                if mensaje["id"] in _vistos:
                    continue

                _vistos.add(mensaje["id"])
                cliente = mensaje["from"]

                texto = (
                    mensaje.get("text", {}).get("body", "")
                    if mensaje.get("type") == "text"
                    else ""
                )

                log.info(
                    "Mensaje de %s al número %s: %s",
                    cliente,
                    phone_number_id,
                    texto,
                )

                respuesta = await procesar_mensaje(
                    phone_number_id,
                    cliente,
                    texto,
                )

                await send_text(
                    phone_number_id,
                    cliente,
                    respuesta,
                )