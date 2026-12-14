from fastapi import APIRouter, Depends, HTTPException, Query

from app.conversation_service import obtener_historial, responder_conversacion
from app.core.config import settings
from app.schemas import ConsultaChat, RespuestaChat
from app.security import require_chat_access

router = APIRouter(prefix="/chat", tags=["Chat"], dependencies=[Depends(require_chat_access)])


@router.post("/mensaje", response_model=RespuestaChat)
async def consultar(consulta: ConsultaChat):
    return await responder_conversacion(consulta)


@router.post("/simulado", response_model=RespuestaChat)
async def consultar_simulado(consulta: ConsultaChat):
    return await responder_conversacion(consulta, mode="simulado")


@router.post("/openai", response_model=RespuestaChat)
async def consultar_openai(consulta: ConsultaChat):
    if not settings.OPENAI_API_KEY.strip() or not settings.OPENAI_MODEL.strip():
        raise HTTPException(503, "Configura OPENAI_API_KEY y OPENAI_MODEL en .env para usar esta ruta.")
    return await responder_conversacion(consulta, mode="openai")


@router.get("/conversaciones/{conversacion_id}")
def historial(conversacion_id: str, cliente_id: str = Query(min_length=1, max_length=128)):
    return obtener_historial(conversacion_id, cliente_id)
