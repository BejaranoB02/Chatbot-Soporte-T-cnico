"""Compatibilidad: el chat simulado usa el mismo flujo que los demas canales."""
from app.conversation_service import responder_conversacion
from app.schemas import ConsultaChat, RespuestaChat


async def responder_simulado(consulta: ConsultaChat) -> RespuestaChat:
    return await responder_conversacion(consulta, mode="simulado")
