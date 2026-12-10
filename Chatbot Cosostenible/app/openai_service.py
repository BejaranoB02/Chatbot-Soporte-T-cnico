import json

from pydantic import BaseModel

from app.core.chat_instructions import INSTRUCCIONES_CHATBOT
from app.core.config import settings
from app.openai_client import crear_cliente_openai
from app.schemas import ConsultaChat, RespuestaChat


class ResultadoOpenAI(BaseModel):
    respuesta: str
    requiere_escalamiento: bool


class ErrorRespuestaOpenAI(RuntimeError):
    pass


async def responder_openai(consulta: ConsultaChat) -> RespuestaChat:
    entrada = json.dumps(
        {
            "mensaje": consulta.mensaje,
            "contexto": consulta.contexto,
        },
        ensure_ascii=False,
    )

    async with crear_cliente_openai() as cliente:
        resultado = await cliente.responses.parse(
            model=settings.OPENAI_MODEL,
            instructions=INSTRUCCIONES_CHATBOT,
            input=entrada,
            text_format=ResultadoOpenAI,
            store=False,
        )

    if resultado.status != "completed":
        raise ErrorRespuestaOpenAI(
            "OpenAI no completó la respuesta."
        )

    contenido = resultado.output_parsed

    if contenido is None or not contenido.respuesta.strip():
        raise ErrorRespuestaOpenAI(
            "OpenAI no entregó una respuesta válida."
        )

    return RespuestaChat(
        respuesta=contenido.respuesta.strip(),
        modo="openai",
        requiere_escalamiento=contenido.requiere_escalamiento,
    )