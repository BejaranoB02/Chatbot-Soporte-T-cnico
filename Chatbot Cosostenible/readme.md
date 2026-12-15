# Actualización acumulativa V1.2 — Chisbot

## Instalación sobre la versión inicial

1. Detener Uvicorn con Ctrl+C. Hacer una copia de `data/tickets_v1.db` con el servidor detenido.
2. Extraer el ZIP y reemplazar únicamente `chisbot_tickets/main.py` e `index.html` dentro de la carpeta `chisbot_tickets` del proyecto. No borrar la base ni ejecutar `setup demo` nuevamente.
3. Desde `Chatbot Cosostenible`, ejecutar `python -m uvicorn chisbot_tickets.main:app --host 127.0.0.1 --port 8001` y recargar el navegador con Ctrl+F5.

## Cambios V1.2

- Creación rápida: nombre y teléfono obligatorios; primer mensaje opcional en demo. Los demás datos se editan durante la atención. El número celular colombiano de 10 dígitos que comienza en 3 recibe el prefijo +57; para otros países ingresar el código internacional.
- Tablero del supervisor por agente, más columna Sin asignar. Por defecto muestra los abiertos, con filtros por etapa o todos los casos. Arrastrar un caso abierto o usar el selector para transferirlo. Mantiene su etapa y registra historial.
- Supervisor puede cambiar disponibilidad y capacidad; la asignación automática respeta ambos campos. La transferencia manual admite agentes ocupados o no disponibles con aviso de confirmación.
- Modales de la plataforma para confirmaciones, errores y avisos; los errores de creación aparecen dentro del modal. No se invocan alert, confirm ni prompt del navegador.
- Mensaje saliente inicial: en demo se guarda como Simulado. El adaptador opcional para WhatsApp real usa exclusivamente una plantilla aprobada sin variables. Está deshabilitado por defecto.

## WhatsApp real: configuración opcional, NO activar aún con clientes

El adaptador de primer contacto fue probado con una respuesta simulada de Meta, no con credenciales reales. La integración del webhook, respuestas posteriores, confirmaciones de entrega y WhatsApp Flows sigue pendiente. No activar en producción hasta conectar el webhook y comprobar el enrutamiento. Si se activa para pruebas controladas, configurar estas variables de entorno específicas (no se leen automáticamente del .env existente):

- `CHISBOT_WA_TOKEN`: token de acceso válido, no compartir ni subir a Git.
- `CHISBOT_WA_PHONE_ID`: identificador del número de negocio de Meta.
- `CHISBOT_WA_API_VERSION`: versión Graph soportada por la cuenta, formato vNN.N.
- `CHISBOT_WA_TEMPLATE`: nombre de plantilla aprobada sin parámetros.
- `CHISBOT_WA_LANGUAGE`: código exacto del idioma de dicha plantilla.

Con los cinco valores configurados se habilita la opción WhatsApp real. Debe confirmarse el permiso de contacto del cliente. El texto libre inicial no se envía por esta opción. El registro diferencia Aceptado por Meta (no garantiza entrega), Rechazado por Meta y Envío no confirmado; no hay reintentos automáticos. Ante incertidumbre comprobar el estado en Meta antes de cualquier reenvío. Los tickets reales bloquean el duplicado abierto por contacto. Las respuestas posteriores de WhatsApp siguen deshabilitadas hasta integrar el webhook y la ventana de atención.

## Verificación

Pruebas automatizadas del backend original y de la actualización superadas, incluyendo autorización, cambio de disponibilidad, creación corta, transferencia, Excel y adaptador de envío simulado. JavaScript validado sintácticamente. El navegador de pruebas bloqueó el acceso al servidor local, por lo que la prueba visual queda pendiente en el equipo del usuario.

---

# Chisbot | Gestión de tickets — MVP local

Módulo independiente para probar la interfaz del área técnica sin modificar el backend existente. Base de datos SQLite separada (`data/tickets_v1.db`). No contiene credenciales ni manuales reales.

## Inicio rápido (Windows / PowerShell)

Extraer el ZIP y copiar **la carpeta interior `chisbot_tickets`** y `requirements-tickets.txt` a la raíz del proyecto (donde está `app/`). No reemplazar archivos existentes. Desde esa raíz, con el entorno virtual activado:

```powershell
pip install -r requirements-tickets.txt
python -m chisbot_tickets.setup demo
python -m uvicorn chisbot_tickets.main:app --host 127.0.0.1 --port 8001
```

El segundo comando pide elegir una contraseña de prueba (mínimo 10 caracteres; no se muestra mientras se escribe). Abrir http://127.0.0.1:8001. Usuarios de prueba: `supervisor`, `agente1`, `agente2`; comparten esa contraseña solo en la demo. El comando demo se ejecuta una sola vez, sobre una base vacía. No usar datos ni contraseñas de producción en esta prueba. La interfaz original de FastAPI puede seguir en el puerto 8000.

## Qué incluye

- Inicio de sesión, roles y autorización en el servidor; sesión de ocho horas.
- Vista de atención con lista, conversación, información editable, notas internas e historial de cambios.
- Cinco etapas: En espera, En proceso, Escalado, Garantía o reparación, Resuelto. Validación de los campos obligatorios en las tres últimas etapas.
- Distribución automática por número de tickets no resueltos entre agentes disponibles y bajo su capacidad; desempate por última asignación. Cola de espera y reasignación manual. Todos los casos abiertos tienen el mismo peso en este MVP; las ponderaciones por etapa se dejan para una iteración posterior.
- Solicitudes de apoyo técnico y redistribución, con seguimiento del supervisor.
- Vista de base de casos exclusiva del supervisor: 24 columnas, búsqueda, filtros por etapa/agente/marca/fecha y ordenamiento por columna en pantalla; exportación XLSX de todos los registros filtrados, no solo los visibles, con orden por apertura descendente. El Excel preserva seriales y teléfonos como texto y neutraliza fórmulas provenientes de campos editables. Fechas de pantalla en Bogotá; fechas de filtro y exportación en UTC.
- Encuestas registradas al resolver casos, resultados y alertas visuales para baja satisfacción; dashboard con casos por marca/etapa, tiempos y satisfacción. Hay una encuesta ficticia en la demo. Las encuestas pendientes son registros locales, no mensajes enviados. Las estadísticas abarcan toda la base local y no incluyen aún casos resueltos únicamente por IA.
- Administración inicial de usuarios por terminal y capacidad de agentes desde la interfaz. Para crear usuarios individuales en una base nueva: `python -m chisbot_tickets.setup user usuario "Nombre completo" agent` (o `supervisor`). No hay gestión de usuarios desde pantalla aún.

## Integración pendiente con el chatbot existente

No se pudo acceder al código de la rama de integración ni a credenciales de WhatsApp. Este paquete **no sustituye** `app/main.py` ni el webhook actual. El adaptador inicial solo realiza envíos reales si se habilita explícitamente según la sección V1.2. Antes de conectar, revisar la implementación efectiva de `send_text`, la estructura de datos de conversación y el mecanismo de escalamiento.

Puntos de integración disponibles en `chisbot_tickets.main`:

- `init()` crea tablas en la base separada. Usar la misma variable `CHISBOT_TICKET_DB` (ruta absoluta recomendada) en ambos procesos.
- `escalate_case(data, conversation, channel='whatsapp', wa_id=..., external_key=...)` crea un ticket idempotente y lo asigna. `data` acepta los campos definidos en `FIELDS`; `conversation` es lista de objetos con `sender` y `body`. `wa_id` es el identificador original e inmutable, no el teléfono de contacto editable. Para varios números de negocio será necesario ampliar la clave de enrutamiento.
- `receive_message(wa_id, body, external_id)` debe invocarse **después** de verificar la firma del webhook y antes de ejecutar la IA. Devuelve `True` cuando el caso está en atención humana y registra el mensaje; en ese caso el bot no debe responder. `False` permite continuar el flujo existente. El ID de mensaje de Meta evita duplicados para mensajes registrados.
- El endpoint de respuestas posteriores permite únicamente enviar mensajes simulados. Devuelve 503 para WhatsApp real hasta integrar el envío con la función existente y estados de entrega. No registra como enviado un mensaje que nunca salió.
- Al resolver un ticket se crea una encuesta local con token único. Falta publicar un WhatsApp Flow, enviar el formulario (y plantilla aprobada cuando aplique), registrar el resultado de envío, procesar `nfm_reply` desde el webhook verificado y llamar `record_survey(token, rating, resolved, speed, comment, source='whatsapp', wa_id=...)`. Esta función valida el contacto y acepta una respuesta por ticket. No hay llamadas reales a Meta para encuestas.

## Pruebas

Instalar `httpx` para ejecutar las pruebas locales:

```powershell
pip install httpx
python -m unittest discover -s tests -v
```

Se verifica asignación, autorización, restricción de exportación, validación de etapas, mensajes demo, solicitudes de apoyo, registro de encuestas, reapertura, reasignación, exportación filtrada y valores de texto seguros, y recepción sin duplicados. La interfaz JavaScript fue comprobada sintácticamente, no validada en un navegador real.

## Antes de producción

No publicar el MVP con `--host 0.0.0.0` ni mediante ngrok. Requiere integración real de mensajes, pruebas del webhook y Flows, migración/backup de datos, TLS, `CHISBOT_SECURE_COOKIE=1`, limitación de intentos de login, auditoría de seguridad y permisos, paginación para grandes volúmenes, protección de datos personales, manejo de múltiples números y pruebas de concurrencia/carga. La actualización de pantalla es manual mediante Actualizar; no usa WebSockets. Los adjuntos no se admiten aún. Revisar política de cierre sin solución y métricas antes de producción.

## Git

Crear rama de trabajo antes de copiar. No subir `data/`, `.env`, `.venv`, archivos de SQLite ni credenciales. Después de probar y revisar `git status`, sugerencia de commit: `feat: add ticket management and supervisor Excel export`.
