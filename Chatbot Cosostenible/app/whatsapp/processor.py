async def procesar_mensaje(
    phone_number_id: str,
    cliente: str,
    texto: str,
) -> str:
    """Punto de integración futura con la base de datos y la IA."""
    if texto:
        return f"Recibido: {texto}"

    return "Por ahora solo entiendo mensajes de texto."