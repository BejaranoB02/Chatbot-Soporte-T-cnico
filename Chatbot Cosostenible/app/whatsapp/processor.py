"""Conecta los mensajes de WhatsApp con el servicio común de conversación."""
from datetime import timedelta
from sqlalchemy import select

from app.core.config import settings
from app.db.database import SessionLocal, utcnow
from app.db.models import Conversation, Message, ChatContext, ClientProfile, TechnicalIntake, WebhookEvent
from app.schemas import ConsultaChat


def _respuesta_sin_texto(phone_number_id, cliente, texto, external_id, payload_type):
    """Registra el evento sin interpretar archivos y respeta la atención humana."""
    client_id = f"{phone_number_id}:{cliente}"
    with SessionLocal() as db:
        previo = db.scalar(select(Message).where(Message.external_id == external_id)) if external_id else None
        conversacion = db.get(Conversation, previo.conversation_id) if previo else db.scalar(
            select(Conversation)
            .where(Conversation.channel == "whatsapp", Conversation.client_id == client_id)
            .order_by(Conversation.updated_at.desc()).limit(1)
        )
        if conversacion is None:
            conversacion = Conversation(client_id=client_id, channel="whatsapp", state="bot")
            db.add(conversacion)
            db.flush()
        if previo is None:
            event=db.get(WebhookEvent,external_id) if external_id else None
            received=event.created_at if event else utcnow()
            context=db.get(ChatContext,conversacion.id)
            if context is None:
                last=db.scalar(select(Message).where(Message.conversation_id==conversacion.id,Message.role=='user').order_by(Message.id.desc()).limit(1))
                context=ChatContext(conversation_id=conversacion.id,start_after_id=0,last_inbound_at=last.created_at if last else None); db.add(context)
            if conversacion.state!='human' and context.last_inbound_at and received-context.last_inbound_at>=timedelta(hours=settings.CHAT_RESET_HOURS):
                context.start_after_id=db.scalar(select(Message.id).where(Message.conversation_id==conversacion.id).order_by(Message.id.desc()).limit(1)) or 0
                for model in (ClientProfile,TechnicalIntake):
                    row=db.get(model,conversacion.id)
                    if row is not None: db.delete(row)
            context.last_inbound_at=max(received,context.last_inbound_at or received)
            contenido = texto if payload_type == "text_too_long" else f"[{payload_type}] Mensaje sin texto utilizable; archivo no procesado."
            db.add(Message(conversation_id=conversacion.id, role="user", content=contenido,
                           sources="[]", external_id=external_id))
        enviar = conversacion.state != "human"
        respuesta = ""
        if enviar:
            if payload_type == "text_too_long":
                respuesta = "Tu mensaje es muy largo. Resúmelo en menos de 4000 caracteres e incluye marca, modelo y el problema del equipo."
            else:
                respuesta = "Por ahora puedo revisar mensajes de texto. Escríbeme la marca, el modelo y el error o comportamiento del equipo; este archivo no se ha analizado."
            reply_id = f"reply:{external_id}" if external_id else None
            anterior = db.scalar(select(Message).where(Message.external_id == reply_id)) if reply_id else None
            if anterior is not None:
                respuesta = anterior.content
            else:
                db.add(Message(conversation_id=conversacion.id, role="assistant", content=respuesta,
                               sources="[]", external_id=reply_id))
        conversacion.updated_at = utcnow()
        conversation_id = conversacion.id
        db.commit()
        return {
            "respuesta": respuesta, "modo": "simulado", "requiere_escalamiento": not enviar,
            "conversacion_id": conversation_id, "caso_id": None, "fuentes": [],
            "enviar_respuesta": enviar,
        }


async def procesar_mensaje(
    phone_number_id: str, cliente: str, texto: str, *, external_id: str | None = None,
    payload_type: str = "text", conversacion_id: str | None = None,
):
    if payload_type != "text" or not texto.strip():
        return _respuesta_sin_texto(phone_number_id, cliente, texto, external_id, payload_type)
    # Importación tardía para que router, cola y servicio no formen un ciclo.
    from app.conversation_service import responder_conversacion

    consulta = ConsultaChat(mensaje=texto, conversacion_id=conversacion_id)
    return await responder_conversacion(
        consulta, canal="whatsapp", cliente_id=f"{phone_number_id}:{cliente}",
        external_id=external_id, mode=settings.CHAT_MODE,
    )
