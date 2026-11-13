from app.schemas import ConsultaChat, RespuestaChat


def responder_simulado(consulta: ConsultaChat) -> RespuestaChat:
    if not consulta.contexto.strip():
        return RespuestaChat(
            respuesta=(
                "PRUEBA SIMULADA: no se recibió información externa. "
                "Se requiere atención del equipo de soporte."
            ),
            modo="simulado",
            requiere_escalamiento=True,
        )

    return RespuestaChat(
        respuesta=(
            "PRUEBA SIMULADA: se recibió el mensaje y la información externa. "
            "Todavía no se ha generado una respuesta con OpenAI."
        ),
        modo="simulado",
        requiere_escalamiento=False,
    )