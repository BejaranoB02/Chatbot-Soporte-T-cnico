from typing import Literal

from pydantic import BaseModel, Field


class ConsultaChat(BaseModel):
    mensaje: str = Field(min_length=1, max_length=4000)
    contexto: str = Field(default="", max_length=20000)


class RespuestaChat(BaseModel):
    respuesta: str
    modo: Literal["simulado", "openai"]
    requiere_escalamiento: bool