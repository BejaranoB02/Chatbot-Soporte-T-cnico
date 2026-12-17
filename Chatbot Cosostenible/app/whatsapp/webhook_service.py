"""Cola durable de WhatsApp. Ejecutar un único worker por aplicación."""
import asyncio
import json
import logging
import re
import uuid
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.db.database import SessionLocal, utcnow
from app.db.models import WebhookEvent
from app.whatsapp.processor import procesar_mensaje
from app.whatsapp.service import (
    ErrorEnvioIncierto, ErrorEnvioPermanente, ErrorEnvioTemporal, send_text, send_payload,
)

log = logging.getLogger("whatsapp")
STALE_AFTER_SECONDS = 600


class PayloadWhatsAppInvalido(ValueError):
    pass


def _lista(valor, nombre):
    if not isinstance(valor, list):
        raise PayloadWhatsAppInvalido(f"El campo {nombre} debe ser una lista.")
    return valor


def _objeto(valor, nombre):
    if not isinstance(valor, dict):
        raise PayloadWhatsAppInvalido(f"El campo {nombre} debe ser un objeto.")
    return valor


def _numero(valor, nombre):
    if not isinstance(valor, str) or not re.fullmatch(r"[0-9]{1,64}", valor):
        raise PayloadWhatsAppInvalido(f"El campo {nombre} no es válido.")
    return valor


def _extraer_eventos(data: dict) -> list[dict]:
    _objeto(data, "notificación")
    if data.get("object") not in (None, "whatsapp_business_account"):
        raise PayloadWhatsAppInvalido("Objeto de notificación no compatible.")
    eventos = []
    for entry in _lista(data.get("entry", []), "entry"):
        _objeto(entry, "entry")
        for change in _lista(entry.get("changes", []), "changes"):
            _objeto(change, "change")
            value = _objeto(change.get("value", {}), "value")
            for estado in _lista(value.get("statuses", []), "statuses"):
                _objeto(estado, "status")
                if isinstance(estado.get("status"), str) and estado["status"] in {"sent", "delivered", "read", "failed"}:
                    log.info("Notificación de estado de WhatsApp: %s", estado["status"])
                    if settings.SUPPORT_INTEGRATION and isinstance(estado.get('id'),str):
                        from app.whatsapp.support_bridge import apply_meta_status
                        apply_meta_status(estado['id'],estado['status'])
            mensajes = _lista(value.get("messages", []), "messages")
            if not mensajes:
                continue
            metadata = _objeto(value.get("metadata", {}), "metadata")
            phone_id = _numero(metadata.get("phone_number_id"), "phone_number_id")
            if settings.SUPPORT_INTEGRATION and phone_id != settings.WHATSAPP_PHONE_NUMBER_ID:
                raise PayloadWhatsAppInvalido("Número empresarial distinto al configurado.")
            for mensaje in mensajes:
                _objeto(mensaje, "message")
                event_id = mensaje.get("id")
                if not isinstance(event_id, str) or not event_id.strip() or len(event_id) > 160:
                    raise PayloadWhatsAppInvalido("El identificador del mensaje no es válido.")
                cliente = _numero(mensaje.get("from"), "from")
                if len(f"{phone_id}:{cliente}") > 128:
                    raise PayloadWhatsAppInvalido("El identificador combinado del cliente es demasiado largo.")
                tipo = mensaje.get("type")
                if not isinstance(tipo, str) or not tipo.strip() or len(tipo) > 30:
                    raise PayloadWhatsAppInvalido("El tipo del mensaje no es válido.")
                texto = ""
                if tipo == "text":
                    texto = _objeto(mensaje.get("text"), "text").get("body")
                    if not isinstance(texto, str):
                        raise PayloadWhatsAppInvalido("El texto del mensaje no es válido.")
                    if len(texto) > 4000:
                        tipo = "text_too_long"
                        texto = texto[:20000]
                    elif not texto.strip():
                        tipo = "text_empty"
                if tipo=='interactive' and settings.SUPPORT_INTEGRATION:
                    interactive=mensaje.get('interactive')
                    if isinstance(interactive,dict) and interactive.get('type')=='nfm_reply':
                        raw=interactive.get('nfm_reply',{}).get('response_json') if isinstance(interactive.get('nfm_reply'),dict) else None
                        if isinstance(raw,str) and len(raw)<=16000:
                            tipo='survey_reply'; texto=raw
                eventos.append({
                    "id": event_id, "kind": "inbound", "phone_number_id": phone_id,
                    "client_id": cliente, "text": texto, "payload_type": tipo,
                    "status": "pending", "attempts": 0, "available_at": utcnow(),
                })
                if len(eventos) > 100:
                    raise PayloadWhatsAppInvalido("La notificación contiene demasiados mensajes.")
    return eventos


async def procesar_webhook(data: dict) -> int:
    """Confirma únicamente después del commit; nunca llama a IA o a Meta aquí."""
    eventos = _extraer_eventos(data)
    cantidad = 0
    with SessionLocal() as db:
        with db.begin():
            for datos in eventos:
                try:
                    with db.begin_nested():
                        db.add(WebhookEvent(**datos))
                        db.flush()
                    cantidad += 1
                except IntegrityError:
                    if db.get(WebhookEvent, datos["id"]) is None:
                        raise
    return cantidad


def enqueue_operator_reply(
    phone_number_id: str, cliente: str, texto: str, conversation_id: str, *, db=None,
) -> str:
    """Permite usar la transacción del panel para guardar mensaje y cola juntos."""
    _numero(phone_number_id, "phone_number_id")
    _numero(cliente, "cliente")
    if not isinstance(texto, str) or not texto.strip() or len(texto) > 4000:
        raise ValueError("La respuesta debe contener entre 1 y 4000 caracteres.")
    event_id = "operator:" + uuid.uuid4().hex
    evento = WebhookEvent(
        id=event_id, kind="operator", phone_number_id=phone_number_id,
        client_id=cliente, text=texto.strip(), payload_type="text",
        conversation_id=conversation_id, status="pending", attempts=0,
        available_at=utcnow(), reply_text=texto.strip(),
    )
    if db is not None:
        db.add(evento)
        db.flush()
    else:
        with SessionLocal() as session:
            session.add(evento)
            session.commit()
    return event_id


def recuperar_eventos_abandonados() -> int:
    """Un envío interrumpido puede haberse entregado: requiere revisión humana."""
    now = utcnow()
    cutoff = now - timedelta(seconds=STALE_AFTER_SECONDS)
    with SessionLocal() as db:
        procesando = db.execute(
            update(WebhookEvent)
            .where(WebhookEvent.status == "processing", WebhookEvent.locked_at < cutoff,
                   WebhookEvent.attempts < settings.MAX_QUEUE_ATTEMPTS)
            .values(status="retry", available_at=now, locked_at=None, updated_at=now,
                    error="Se recuperó una preparación interrumpida; se conserva su respuesta.")
        ).rowcount
        agotados = db.execute(
            update(WebhookEvent)
            .where(WebhookEvent.status == "processing", WebhookEvent.locked_at < cutoff,
                   WebhookEvent.attempts >= settings.MAX_QUEUE_ATTEMPTS)
            .values(status="failed", locked_at=None, updated_at=now,
                    error="Se agotaron los intentos de preparación tras una interrupción.")
        ).rowcount
        enviando = db.execute(
            update(WebhookEvent)
            .where(WebhookEvent.status == "sending", WebhookEvent.locked_at < cutoff)
            .values(status="uncertain", locked_at=None, updated_at=now,
                    error="El proceso se interrumpió durante el envío. Verifica la entrega antes de reenviar.")
        ).rowcount
        db.commit()
    return procesando + enviando + agotados


def _registrar_error(event_id: str, texto: str, *, reintentar=False, incierto=False):
    with SessionLocal() as db:
        evento = db.get(WebhookEvent, event_id)
        if evento is None:
            return
        now = utcnow()
        if incierto:
            evento.status = "uncertain"
        elif reintentar and evento.attempts < settings.MAX_QUEUE_ATTEMPTS:
            evento.status = "retry"
            evento.available_at = now + timedelta(seconds=min(300, 5 * 2 ** (evento.attempts - 1)))
        else:
            evento.status = "failed"
        evento.error = texto[:1000]
        evento.locked_at = None
        evento.updated_at = now
        db.commit()


async def process_pending_once() -> bool:
    """Reclama un evento por comparación y cambio de estado en la base de datos."""
    if settings.SUPPORT_INTEGRATION:
        from app.whatsapp import support_bridge
        support_bridge.pump_outbox()
    now = utcnow()
    with SessionLocal() as db:
        # Strict FIFO: a waiting retry at the head blocks later messages.
        event_id = db.scalar(
            select(WebhookEvent.id)
            .where(WebhookEvent.status.in_(("pending", "retry", "processing", "sending")),
                   )
            .order_by(WebhookEvent.created_at, WebhookEvent.id).limit(1)
        )
        if event_id is None:
            return False
        head=db.get(WebhookEvent,event_id)
        if head.status not in ("pending","retry") or head.available_at > now:
            return False
        reclamo = db.execute(
            update(WebhookEvent)
            .where(WebhookEvent.id == event_id,
                   WebhookEvent.status.in_(("pending", "retry")),
                   WebhookEvent.available_at <= now)
            .values(status="processing", attempts=WebhookEvent.attempts + 1,
                    locked_at=now, updated_at=now)
        )
        db.commit()
        if reclamo.rowcount != 1:
            return False
        evento = db.get(WebhookEvent, event_id)
        datos = {k: getattr(evento, k) for k in (
            "id", "kind", "phone_number_id", "client_id", "text", "payload_type",
            "conversation_id", "reply_text", "result_json",
        )}

    if settings.SUPPORT_INTEGRATION and datos['payload_type']=='survey_reply':
        ok=support_bridge.process_survey(datos['client_id'],datos['text'])
        with SessionLocal() as db:
            e=db.get(WebhookEvent,event_id); e.status='done' if ok else 'failed'; e.error=None if ok else 'Respuesta de encuesta inválida'; e.locked_at=None; db.commit()
        return True
    if datos["reply_text"] is None:
        try:
            if settings.SUPPORT_INTEGRATION and datos['kind']=='inbound':
                datos['conversation_id'] = support_bridge.sync_owner(datos['phone_number_id'], datos['client_id'])
            resultado = await procesar_mensaje(
                datos["phone_number_id"], datos["client_id"], datos["text"],
                external_id=datos["id"], payload_type=datos["payload_type"],
                conversacion_id=datos["conversation_id"],
            )
            resultado = resultado.model_dump(mode="json") if hasattr(resultado, "model_dump") else resultado
            if not isinstance(resultado, dict):
                raise ValueError("Resultado de conversación no válido")
            if settings.SUPPORT_INTEGRATION and datos["kind"]=="inbound":
                support_bridge.project(datos["phone_number_id"],datos["client_id"],datos["id"],resultado)
            enviar = resultado.get("enviar_respuesta", True)
            respuesta = resultado.get("respuesta", "")
            if enviar and (not isinstance(respuesta, str) or not respuesta.strip() or len(respuesta) > 4000):
                raise ValueError("Respuesta no válida para WhatsApp")
            with SessionLocal() as db:
                evento = db.get(WebhookEvent, event_id)
                evento.reply_text = respuesta
                evento.result_json = json.dumps(resultado, ensure_ascii=False)
                evento.conversation_id = resultado.get("conversacion_id") or evento.conversation_id
                evento.updated_at = utcnow()
                if not enviar:
                    evento.status = "done"
                    evento.locked_at = None
                db.commit()
            if not enviar:
                return True
            datos["reply_text"] = respuesta
        except Exception as error:
            log.warning("No se pudo preparar una respuesta: %s", type(error).__name__)
            _registrar_error(event_id, "No se pudo preparar la respuesta. Revisa la configuración.", reintentar=True)
            return True

    if settings.SUPPORT_INTEGRATION and datos['kind']=='inbound':
        with SessionLocal() as db:
            e=db.get(WebhookEvent,event_id)
            result=json.loads(e.result_json or '{}')
        if not support_bridge.bot_reply_allowed(datos['client_id'],result):
            with SessionLocal() as db:
                e=db.get(WebhookEvent,event_id); e.status='done'; e.locked_at=None; db.commit()
            support_bridge.update_delivery(event_id)
            return True
    if settings.SUPPORT_INTEGRATION and datos['kind'] in ('operator','survey') and not support_bridge.window_open(datos['phone_number_id'],datos['client_id']):
        _registrar_error(event_id,'Ventana de atención de 24 horas cerrada.')
        support_bridge.update_delivery(event_id)
        return True
    with SessionLocal() as db:
        db.execute(update(WebhookEvent).where(WebhookEvent.id == event_id).values(
            status="sending", locked_at=utcnow(), updated_at=utcnow(),
        ))
        db.commit()
    try:
        if datos['kind']=='survey':
            enviado=await send_payload(datos['phone_number_id'],datos['client_id'],{'type':'interactive','interactive':{'type':'flow','body':{'text':'Gracias por contactar a Soporte de CoSostenible. ¿Cómo fue tu atención?'},'action':{'name':'flow','parameters':{'flow_message_version':'3','flow_id':settings.WHATSAPP_FLOW_ID,'flow_token':datos['reply_text'],'flow_cta':'Calificar atención','flow_action':'navigate','flow_action_payload':{'screen':settings.WHATSAPP_FLOW_SCREEN}}}}})
        else:
            enviado = await send_text(datos["phone_number_id"], datos["client_id"], datos["reply_text"])
        outbound_id = enviado["messages"][0]["id"]
    except ErrorEnvioTemporal as error:
        _registrar_error(event_id, str(error), reintentar=True)
    except ErrorEnvioPermanente as error:
        _registrar_error(event_id, str(error))
    except ErrorEnvioIncierto as error:
        _registrar_error(event_id, str(error), incierto=True)
    except Exception as error:
        log.warning("No se pudo confirmar un envío: %s", type(error).__name__)
        _registrar_error(event_id, "No se pudo confirmar la entrega. Revisa antes de reenviar.", incierto=True)
    else:
        with SessionLocal() as db:
            evento = db.get(WebhookEvent, event_id)
            evento.status = "done"
            evento.outbound_id = outbound_id
            evento.error = None
            evento.locked_at = None
            evento.updated_at = utcnow()
            db.commit()
    if settings.SUPPORT_INTEGRATION:
        support_bridge.update_delivery(event_id)
    return True


async def run_worker(stop_event: asyncio.Event):
    """Worker sencillo del MVP; el almacenamiento permite recuperar reinicios."""
    proxima_recuperacion = 0.0
    loop = asyncio.get_running_loop()
    while not stop_event.is_set():
        try:
            if loop.time() >= proxima_recuperacion:
                recuperar_eventos_abandonados()
                proxima_recuperacion = loop.time() + 60.0
            procesado = await process_pending_once()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.error("Worker no disponible temporalmente: %s", type(error).__name__)
            procesado = False
        if not procesado:
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                pass
