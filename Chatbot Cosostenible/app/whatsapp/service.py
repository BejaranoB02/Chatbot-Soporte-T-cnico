"""Cliente de envío. Distingue rechazos, reintentos y entregas inciertas."""
import re

import httpx

from app.core.config import settings


class ErrorEnvioWhatsApp(RuntimeError):
    pass


class ErrorEnvioTemporal(ErrorEnvioWhatsApp):
    """El envío se puede volver a intentar con espera."""


class ErrorEnvioPermanente(ErrorEnvioWhatsApp):
    """Se requiere corregir configuración o la solicitud."""


class ErrorEnvioIncierto(ErrorEnvioWhatsApp):
    """Meta pudo haber recibido el mensaje; no reenviar automáticamente."""


async def send_text(phone_number_id: str, destino: str, texto: str) -> dict:
    if not settings.WHATSAPP_TOKEN or not settings.WHATSAPP_TOKEN.strip():
        raise ErrorEnvioPermanente("Falta configurar el token de WhatsApp.")
    if not re.fullmatch(r"[0-9]{1,64}", str(phone_number_id)):
        raise ErrorEnvioPermanente("Identificador del número no válido.")
    if not re.fullmatch(r"[0-9]{1,64}", str(destino)):
        raise ErrorEnvioPermanente("Destinatario no válido.")
    if not isinstance(texto, str) or not texto.strip() or len(texto) > 4000:
        raise ErrorEnvioPermanente("La respuesta debe contener entre 1 y 4000 caracteres.")
    return await send_payload(phone_number_id, destino, {"type":"text","text":{"body":texto}})


async def send_payload(phone_number_id: str, destino: str, message: dict) -> dict:
    if not settings.WHATSAPP_TOKEN or not re.fullmatch(r"[0-9]{1,64}",str(phone_number_id)) or not re.fullmatch(r"[0-9]{1,64}",str(destino)):
        raise ErrorEnvioPermanente("Configuración o destinatario inválido.")
    version = settings.GRAPH_API_VERSION
    if not re.fullmatch(r"v[0-9]+\.[0-9]+", version):
        raise ErrorEnvioPermanente("La versión de Graph API no tiene un formato válido.")
    url = f"https://graph.facebook.com/{version}/{phone_number_id}/messages"
    payload = {"messaging_product":"whatsapp","to":destino,**message}
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(20.0, connect=5.0), follow_redirects=False
        ) as client:
            response = await client.post(
                url, json=payload,
                headers={"Authorization": f"Bearer {settings.WHATSAPP_TOKEN}"},
            )
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as error:
        raise ErrorEnvioTemporal("No se pudo establecer la conexión con Meta.") from error
    except (httpx.TimeoutException, httpx.TransportError) as error:
        raise ErrorEnvioIncierto(
            "La conexión se interrumpió y no se pudo confirmar la entrega."
        ) from error

    if response.status_code == 429 or response.status_code >= 500:
        raise ErrorEnvioTemporal(f"Meta respondió HTTP {response.status_code}.")
    if response.status_code >= 400:
        raise ErrorEnvioPermanente(f"Meta rechazó la solicitud (HTTP {response.status_code}).")
    if response.status_code < 200 or response.status_code >= 300:
        raise ErrorEnvioIncierto("Meta devolvió una respuesta HTTP inesperada.")
    try:
        data = response.json()
        message_id = data["messages"][0]["id"]
        if not isinstance(message_id, str) or not message_id.strip() or len(message_id) > 160:
            raise ValueError("ID vacío")
    except (ValueError, KeyError, IndexError, TypeError) as error:
        raise ErrorEnvioIncierto(
            "Meta no devolvió un identificador con el que confirmar el envío."
        ) from error
    return data
