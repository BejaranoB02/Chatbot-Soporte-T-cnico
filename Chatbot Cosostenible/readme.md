# Chatbot de Soporte Técnico

Chatbot para la atención de un primer de un nivel en soporte técnico de energía solar.

## Tecnologías

- Python
- FastAPI
- PostgreSQL
- WhatsApp Business Cloud API
- OpenAI API

## Estado

Proyecto en desarrollo.

## Prueba del chat simulado

Esta prueba funciona sin clave de OpenAI. No genera respuestas con IA
ni evalúa si la información externa permite resolver la consulta.

Ejecutar estos comandos en PowerShell desde la carpeta
`Chatbot Cosostenible`.

Instalar las dependencias en un entorno virtual existente:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Iniciar el servidor local:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Abrir http://127.0.0.1:8000/docs y probar POST /chat/simulado.

Ejemplo de entrada:

```json
{
  "mensaje": "Consulta de prueba",
  "contexto": ""
}
```

Resultados comprobados:
- Sin contexto: HTTP 200, modo simulado y requiere_escalamiento true.
- Con contexto: HTTP 200, modo simulado y requiere_escalamiento false.
- Con mensaje vacío: HTTP 422 por validación.

En esta simulación, el indicador de escalamiento solo depende de
si se recibió contexto; no representa una evaluación técnica.

La integración con OpenAI está implementada, pero su funcionamiento con la API real está pendiente de prueba.

## Ruta de OpenAI

- Endpoint: `POST /chat/openai`.
- Recibe los campos `mensaje` y `contexto`.
- Requiere configurar `OPENAI_API_KEY` y `OPENAI_MODEL` en el archivo `.env`.
- El modelo seleccionado debe admitir Responses API y salidas estructuradas.
- Devuelve los campos `respuesta`, `modo` y `requiere_escalamiento`.
- Marcar escalamiento no transfiere automáticamente el caso a una persona.

Prueba realizada: sin clave configurada, devuelve HTTP 503 con un mensaje explicativo antes de consultar la API.

Pendiente: probar respuestas reales, evaluar su respaldo en la información externa y comprobar el manejo de errores del proveedor.
Las claves deben guardarse únicamente en .env, excluido de Git.