from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ConsultaChat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mensaje: str = Field(min_length=1, max_length=4000)
    contexto: str = Field(default="", max_length=20000)
    conversacion_id: str | None = Field(default=None, max_length=36)
    cliente_id: str | None = Field(default=None, min_length=1, max_length=128)

    @field_validator("mensaje", "cliente_id")
    @classmethod
    def texto_util(cls, value):
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("El texto no puede estar vacio ni contener solo espacios.")
        return value


class FuenteChat(BaseModel):
    id: str
    documento: str
    pagina: int | None = None
    fragmento: str = ""


class RespuestaChat(BaseModel):
    respuesta: str
    modo: Literal["simulado", "openai"]
    requiere_escalamiento: bool
    conversacion_id: str | None = None
    cliente_id: str | None = None
    caso_id: int | None = None
    fuentes: list[FuenteChat] = Field(default_factory=list)
    estado: Literal["bot", "human"] = "bot"
    enviar_respuesta: bool = True
    resuelto_por_bot: bool = False
