"""API de soporte protegida por el token administrativo.

Las respuestas de WhatsApp se guardan en la cola durable: un resultado
``en_cola`` no significa que Meta haya aceptado o entregado el mensaje.
"""

import json
import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, update

from app.core.config import settings
from app.db.database import SessionLocal, utcnow
from app.db.models import Conversation, Message, SupportCase, WebhookEvent, ClientProfile
from app.registro import datos_soporte, datos_tecnicos
from app.security import require_admin


router = APIRouter(
    prefix="/soporte/api",
    tags=["Soporte humano"],
    dependencies=[Depends(require_admin)],
)


class RespuestaOperador(BaseModel):
    mensaje: str = Field(min_length=1, max_length=3500)

    @field_validator("mensaje", mode="before")
    @classmethod
    def limpiar_mensaje(cls, value):
        return value.strip() if isinstance(value, str) else value


class ReintentoEvento(BaseModel):
    confirmacion: bool = False


def _fecha(value: datetime | None) -> str | None:
    if value is None:
        return None
    # Los modelos guardan UTC sin tzinfo; la API informa la zona explícitamente.
    return value.isoformat() + ("Z" if value.tzinfo is None else "")


def _fuentes(raw) -> list[dict]:
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return []
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _error_seguro(error: str | None) -> str | None:
    """Evita reenviar posibles credenciales de errores de terceros al panel."""
    if not error:
        return None
    value = str(error)
    value = re.sub(r"(?i)bearer\s+\S+", "Bearer [oculto]", value)
    value = re.sub(r"\bsk-[A-Za-z0-9_-]+", "[clave oculta]", value)
    value = re.sub(r"\bEAA[A-Za-z0-9]{15,}", "[token oculto]", value)
    value = re.sub(
        r"(?i)(access_token|api[_-]?key|authorization|password|app_secret|token)"
        r"([\"']?\s*[:=]\s*[\"']?)([^\s,;&\"']+)",
        r"\1\2[oculto]",
        value,
    )
    value = re.sub(r"(https?://)[^\s/@]+:[^\s/@]+@", r"\1[oculto]@", value)
    return value[:600]


def _caso(case: SupportCase, conversation: Conversation | None, perfil=None, tecnicos=None) -> dict:
    return {
        **datos_soporte(perfil, tecnicos),
        "id": case.id,
        "conversacion_id": case.conversation_id,
        "estado": case.state,
        "motivo": case.reason,
        "resumen": case.summary,
        "asignado_a": case.assigned_to,
        "canal": conversation.channel if conversation else None,
        "cliente_id": conversation.client_id if conversation else None,
        "creado": _fecha(case.created_at),
        "actualizado": _fecha(case.updated_at),
    }


def _evento(event: WebhookEvent) -> dict:
    return {
        "id": event.id,
        "tipo": event.kind,
        "estado": event.status,
        "conversacion_id": event.conversation_id,
        "intentos": event.attempts,
        "error": _error_seguro(event.error),
        "creado": _fecha(event.created_at),
        "actualizado": _fecha(event.updated_at),
    }


@router.get("/casos")
def listar_casos(
    estado: str = Query(default="activos", pattern="^(activos|open|in_progress|closed|todos)$"),
    limite: int = Query(default=100, ge=1, le=200),
):
    with SessionLocal() as db:
        query = select(SupportCase).order_by(SupportCase.updated_at.desc())
        if estado == "activos":
            query = query.where(SupportCase.state.in_(["open", "in_progress"]))
        elif estado != "todos":
            query = query.where(SupportCase.state == estado)
        cases = db.scalars(query.limit(limite)).all()
        return {
            "casos": [_caso(case, db.get(Conversation, case.conversation_id), db.get(ClientProfile, case.conversation_id), datos_tecnicos(db, case.conversation_id)) for case in cases],
            "limite": limite,
        }


@router.get("/casos/{case_id}")
def detalle_caso(case_id: int):
    with SessionLocal() as db:
        case = db.get(SupportCase, case_id)
        if case is None:
            raise HTTPException(404, "El caso no existe.")
        conversation = db.get(Conversation, case.conversation_id)
        messages = db.scalars(
            select(Message)
            .where(Message.conversation_id == case.conversation_id)
            .order_by(Message.created_at, Message.id)
        ).all()
        serialized = []
        for message in messages:
            item = {
                "id": message.id,
                "rol": message.role,
                "contenido": message.content,
                "fuentes": _fuentes(message.sources),
                "fecha": _fecha(message.created_at),
            }
            if message.role == "operator" and message.external_id:
                event = db.get(WebhookEvent, message.external_id)
                if event is not None:
                    item["estado_envio"] = event.status
            serialized.append(item)
        return {
            "caso": _caso(case, conversation, db.get(ClientProfile, case.conversation_id), datos_tecnicos(db, case.conversation_id)),
            "conversacion": {
                "id": conversation.id,
                "estado": conversation.state,
                "canal": conversation.channel,
            } if conversation else None,
            "mensajes": serialized,
        }


@router.post("/casos/{case_id}/responder")
def responder_caso(case_id: int, body: RespuestaOperador):
    with SessionLocal() as db:
        case = db.get(SupportCase, case_id)
        if case is None:
            raise HTTPException(404, "El caso no existe.")
        if case.state == "closed":
            raise HTTPException(409, "Este caso está cerrado.")
        conversation = db.get(Conversation, case.conversation_id)
        if conversation is None:
            raise HTTPException(409, "La conversación del caso no está disponible.")

        event_id = None
        if conversation.channel == "whatsapp":
            if settings.SUPPORT_INTEGRATION:
                raise HTTPException(409, "Atiende WhatsApp desde la nueva plataforma /soporte/.")
            phone_id, separator, client_id = conversation.client_id.partition(":")
            if not separator or not phone_id.isdigit() or not client_id.isdigit():
                raise HTTPException(409, "La conversación no tiene un destinatario de WhatsApp válido.")
            # Importación local: el panel web puede usarse aun sin credenciales Meta.
            from app.whatsapp.webhook_service import enqueue_operator_reply

            try:
                event_id = enqueue_operator_reply(
                    phone_id, client_id, body.mensaje, conversation.id, db=db
                )
            except ValueError as error:
                raise HTTPException(409, "No se pudo preparar el destinatario o el mensaje de WhatsApp.") from error
        elif conversation.channel != "web":
            raise HTTPException(409, "El canal de esta conversación no admite respuesta desde el panel.")

        message = Message(
            conversation_id=conversation.id,
            role="operator",
            content=body.mensaje,
            sources="[]",
            external_id=event_id,
        )
        db.add(message)
        case.state = "in_progress"
        case.updated_at = utcnow()
        conversation.state = "human"
        conversation.updated_at = utcnow()
        db.commit()
        return {
            "estado": "en_cola" if event_id else "disponible_en_chat",
            "mensaje_id": message.id,
            "evento_id": event_id,
            "caso_id": case.id,
            "detalle": (
                "La respuesta quedó en cola. Su envío y entrega aún no están confirmados."
                if event_id else "La respuesta está disponible en el historial del chat web."
            ),
        }


@router.post("/casos/{case_id}/cerrar")
def cerrar_caso(case_id: int):
    with SessionLocal() as db:
        case = db.get(SupportCase, case_id)
        if case is None:
            raise HTTPException(404, "El caso no existe.")
        conversation = db.get(Conversation, case.conversation_id)
        if settings.SUPPORT_INTEGRATION and conversation and conversation.channel == "whatsapp":
            raise HTTPException(409, "Cierra WhatsApp desde la nueva plataforma /soporte/.")
        case.state = "closed"
        case.updated_at = utcnow()
        if conversation:
            other = db.scalar(
                select(SupportCase.id).where(
                    SupportCase.conversation_id == conversation.id,
                    SupportCase.id != case.id,
                    SupportCase.state.in_(["open", "in_progress"]),
                ).limit(1)
            )
            conversation.state = "human" if other is not None else "bot"
            conversation.updated_at = utcnow()
        db.commit()
        return {
            "caso_id": case.id,
            "estado": "closed",
            "estado_conversacion": conversation.state if conversation else None,
        }


@router.get("/eventos")
def listar_eventos(
    estado: str = Query(default="errores", pattern="^(errores|failed|uncertain)$"),
    limite: int = Query(default=100, ge=1, le=200),
):
    with SessionLocal() as db:
        states = ["failed", "uncertain"] if estado == "errores" else [estado]
        events = db.scalars(
            select(WebhookEvent)
            .where(WebhookEvent.status.in_(states))
            .order_by(WebhookEvent.updated_at.desc())
            .limit(limite)
        ).all()
        return {"eventos": [_evento(event) for event in events], "limite": limite}


@router.post("/eventos/{event_id}/reintentar")
def reintentar_evento(event_id: str, body: ReintentoEvento):
    with SessionLocal() as db:
        event = db.get(WebhookEvent, event_id)
        if event is None:
            raise HTTPException(404, "El evento no existe.")
        if event.status not in {"failed", "uncertain"}:
            raise HTTPException(409, "Solo se pueden reintentar eventos fallidos o con envío incierto.")
        if event.status == "uncertain" and not body.confirmacion:
            raise HTTPException(
                409,
                "El envío anterior es incierto: podría haberse entregado. Confirma el riesgo de duplicado para reintentar.",
            )
        previous_status = event.status
        changed = db.execute(
            update(WebhookEvent)
            .where(WebhookEvent.id == event_id, WebhookEvent.status == previous_status)
            .values(
                status="pending",
                attempts=0,
                available_at=utcnow(),
                locked_at=None,
                error=None,
                updated_at=utcnow(),
            )
            .execution_options(synchronize_session=False)
        )
        if changed.rowcount != 1:
            db.rollback()
            raise HTTPException(409, "El estado del evento cambió. Actualiza la bandeja antes de reintentar.")
        # Se conserva reply_text/result_json para reutilizar el resultado existente.
        db.commit()
        return {"evento_id": event.id, "estado": "pending", "detalle": "Evento devuelto a la cola."}
