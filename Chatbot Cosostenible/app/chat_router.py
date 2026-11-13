from fastapi import APIRouter

from app.chat_service import responder_simulado
from app.schemas import ConsultaChat, RespuestaChat

router = APIRouter(prefix="/chat", tags=["Chat"])


@router.post("/simulado", response_model=RespuestaChat)
def consultar_simulado(consulta: ConsultaChat) -> RespuestaChat:
    return responder_simulado(consulta)