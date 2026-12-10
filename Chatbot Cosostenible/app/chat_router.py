from fastapi import APIRouter, HTTPException
from openai import APIError
from pydantic import ValidationError

from app.chat_service import responder_simulado
from app.openai_client import ErrorConfiguracionOpenAI
from app.openai_service import ErrorRespuestaOpenAI, responder_openai
from app.schemas import ConsultaChat, RespuestaChat

router = APIRouter(prefix="/chat", tags=["Chat"])


@router.post("/simulado", response_model=RespuestaChat)
def consultar_simulado(consulta: ConsultaChat) -> RespuestaChat:
    return responder_simulado(consulta)


@router.post("/openai", response_model=RespuestaChat)
async def consultar_openai(consulta: ConsultaChat) -> RespuestaChat:
    try:
        return await responder_openai(consulta)
    except ErrorConfiguracionOpenAI as error:
        raise HTTPException(
            status_code=503,
            detail=str(error),
        ) from error
    except (ErrorRespuestaOpenAI, ValidationError) as error:
        raise HTTPException(
            status_code=502,
            detail="No se recibió una respuesta válida de OpenAI.",
        ) from error
    except APIError as error:
        raise HTTPException(
            status_code=502,
            detail="No fue posible completar la consulta a OpenAI.",
        ) from error