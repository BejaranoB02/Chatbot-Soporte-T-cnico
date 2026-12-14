# Verificacion de la entrega

- 37 pruebas automatizadas aprobadas con dependencias reales en un entorno limpio.
- SDK OpenAI 3.46.0 comprobado con transporte HTTP simulado y salidas estructuradas.
- Servidor Uvicorn iniciado por HTTP: chat, caso, respuesta humana y persistencia tras reinicio comprobados.
- Lectura de PDF y referencia a pagina verificadas con documento ficticio temporal.
- Firma Meta, configuracion, duplicados, reintentos y envios inciertos cubiertos.
- Instalacion limpia y pip check correctos en Python 3.12 Linux.
- Resolucion y descarga de paquetes binarios compatibles con Windows x64 y Python 3.14 correctas. No se ejecuto Windows.
- Sintaxis Python y JavaScript correctas. Git diff --check sin errores.

No se usaron claves reales ni se enviaron mensajes a Meta. La respuesta tecnica
con tus manuales y tu modelo debe validarse antes de usarlo con clientes.
La prueba local usa SQLite; no se hizo una prueba contra un servidor PostgreSQL.
El aviso de deprecacion de telemetria de FastAPI no hizo fallar las pruebas.

Para reproducir:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

La carpeta de documentos se entrega vacia. El paquete no incluye .env, accesos
locales, bases de datos, entornos virtuales ni historial .git.
