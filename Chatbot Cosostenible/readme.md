# Luna — Chatbot de soporte CoSostenible

Version funcional de prueba del proyecto original: FastAPI, OpenAI, WhatsApp,
historial, busqueda de documentos y bandeja de soporte. Empieza en modo simulado.

## Arranque local

Desde esta carpeta, con tu entorno virtual activado:

```bash
python -m pip install -r requirements.txt
python preparar_local.py
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Abre [el chat](http://127.0.0.1:8000/) y [soporte](http://127.0.0.1:8000/soporte).
El token de soporte esta en `data/acceso_soporte.txt`; pega solo su valor.

`preparar_local.py` conserva una copia del .env anterior y las credenciales que
ya existian. Selecciona SQLite y modo simulado para la prueba; no elimina datos.
No lo ejecutes de nuevo despues de configurar el modo real, a menos que quieras
volver a la configuracion local. Los respaldos contienen secretos: no compartirlos.

## Agregar conocimiento

Coloca PDF con texto seleccionable, TXT o MD aprobados en `knowledge/documentos/`.
Indica marca, referencia y version en el nombre y en el documento. Comprueba:

```bash
python -m app.knowledge
```

La busqueda se actualiza automaticamente, utiliza palabras y referencias y
conserva documento/pagina. No tiene embeddings ni OCR; los PDF escaneados se
convierten primero a texto. Los manuales originales no venian en el proyecto:
esta carpeta se entrega vacia. Un saludo funciona sin documentos; una consulta
sin respaldo pide datos o crea un caso, sin inventar una respuesta tecnica.

## Activar OpenAI

En `.env`, conserva las demas variables y completa:

```dotenv
CHAT_MODE=openai
OPENAI_API_KEY=TU_CLAVE_REAL
OPENAI_MODEL=MODELO_DISPONIBLE_EN_TU_CUENTA
```

El modelo debe admitir Responses API y Structured Outputs. Reinicia Uvicorn.
El nombre de modelo queda vacio en la plantilla: no se presupone acceso a un
modelo concreto. `contexto` puede describir el caso, pero solo los archivos
aprobados aportan informacion tecnica para responder.

## Activar WhatsApp

En `.env` completa estas variables con valores de tu aplicacion Meta:

```dotenv
WHATSAPP_TOKEN=TOKEN_REAL
WHATSAPP_VERIFY_TOKEN=UN_TOKEN_DE_VERIFICACION_PROPIO
META_APP_SECRET=SECRETO_DE_LA_APLICACION_META
GRAPH_API_VERSION=v25.0
```

Se conserva la version Graph del proyecto original; confirma la version
habilitada en tu aplicacion antes de usarla. Registra en Meta una URL HTTPS
publica que termine en `/webhook`, utiliza el mismo token de verificacion y
suscribe los eventos de mensajes del numero. Para responder con IA, activa
OpenAI y agrega los documentos aprobados. `phone_number_id` se toma del evento.

La llamada de verificacion y los POST son publicos solo en su ruta, con token
de verificacion y firma respectivamente. No hace falta exponer la bandeja para
recibir mensajes por el webhook. Las claves y la configuracion externa dependen
de tus cuentas; no se incluyen ni se configuraron en esta entrega.

## Bandeja de soporte

Cuando Luna escala, crea un caso y cambia la conversacion a atencion humana.
El operador entra en `/soporte`, ve el historial y puede responder y cerrar.
Mientras el caso esta abierto, los mensajes adicionales se registran y el bot
no responde automaticamente por WhatsApp. El chat web muestra las respuestas
del tecnico; en WhatsApp se colocan en cola.

Los casos quedan en la bandeja: no se envian avisos a correo/Slack ni se asigna
personal automaticamente. El equipo debe revisar la bandeja durante la atencion.
Las respuestas humanas de WhatsApp dependen de las condiciones de envio de la
cuenta y de la ventana permitida por Meta; no hay plantillas de mensajes fuera
de esa ventana en este MVP.

## Cola y errores de WhatsApp

Cada ID entrante se almacena una vez. Se guarda la respuesta antes de enviarla.
Los fallos temporales tienen reintentos limitados; los fallos permanentes y los
envios inciertos aparecen en soporte. Un envio incierto requiere confirmacion
manual antes de repetirlo, porque podria haberse aceptado ya.

`done` significa aceptacion de Meta con ID saliente, no lectura o entrega final.
Los estados de entrega se registran de forma basica. No se promete envio
exactamente una vez ante cualquier fallo de red. La recuperacion de trabajos
interrumpidos ocurre despues de diez minutos. Mantener **un solo worker**.

## Base de datos y operacion

La prueba usa `data/chatbot.db`. Para PostgreSQL cambia DATABASE_URL:

```dotenv
DATABASE_URL=postgresql+psycopg2://USUARIO:CLAVE@HOST:5432/BASE
```

La base debe existir. Las tablas se crean al iniciar. Cambiar la URL no migra
historial de SQLite a PostgreSQL; planifica esa migracion antes de cambiar una
base con datos. La entrega inicial crea tablas nuevas; futuros cambios de
esquema requeriran migraciones explicitas. Respalda los datos y los manuales.

Para un servidor publico: APP_ENV=production, CHAT_MODE=openai, tokens de acceso
largos, HTTPS y configuracion de las cuentas reales. El chat web es una interfaz
local/interna, no un portal publico con registro de clientes. La administracion
siempre exige su token; el chat remoto tambien. Las credenciales internas no se
entregan a clientes de WhatsApp. El worker se inicia con la aplicacion: usa
un unico proceso Uvicorn y, en produccion, omite --reload. Hay limite de consultas
web por direccion y limite de salida por consulta IA; no hay presupuesto global
monetario automatico. La validacion con clientes y servicios reales sigue siendo
necesaria antes de operar el piloto.

## Rutas principales

| Ruta | Uso |
| --- | --- |
| `/` | Chat web |
| `/soporte` | Bandeja del equipo tecnico |
| `/health` | Salud de la BD y modo configurado |
| `/docs` | API documentada |
| `POST /chat/mensaje` | Modo configurado |
| `POST /chat/simulado` | Prueba sin OpenAI |
| `POST /chat/openai` | Modo OpenAI, requiere clave/modelo |
| `GET /chat/conversaciones/{id}` | Historial del cliente web correspondiente |
| `GET /webhook` | Verificacion Meta |
| `POST /webhook` | Recepcion firmada y durable |
| `/soporte/api/*` | Casos y reintentos, autenticacion administrativa |

Ejemplo minimo para el chat local:

```json
{"mensaje": "Hola", "cliente_id": "mi-cliente-de-prueba"}
```

Conserva cliente_id y conversacion_id devuelto para los turnos siguientes.

## Pruebas

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Las pruebas usan datos ficticios temporales y servicios HTTP simulados. El SDK
OpenAI real se comprueba con transporte HTTP falso; no se consumen creditos ni
se envian mensajes a Meta. Incluyen conversaciones separadas, cambio de modelo,
PDF, citas, escalamiento, respuesta humana, firma, duplicados y recuperacion.

La revision se preparo sobre integration/chatbot (commit 1140bff). No se hizo
commit ni push en tu repositorio remoto. Tras probar en tu equipo, revisa los
cambios antes del commit sugerido: `feat: integrar Luna con historial y soporte`.
