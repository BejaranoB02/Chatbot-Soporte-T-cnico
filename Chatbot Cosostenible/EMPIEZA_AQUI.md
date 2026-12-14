# Instalacion rapida

1. Deten el servidor con Ctrl+C. Extrae **el contenido** del ZIP dentro de tu
   carpeta `Chatbot Cosostenible` y acepta reemplazar los archivos coincidentes.
   El ZIP contiene codigo, no solo el informe de revision.
2. En la terminal de VS Code, desde esa carpeta y con .venv activado, ejecuta:

```bash
python -m pip install -r requirements.txt
python preparar_local.py
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

3. Abre [el chat](http://127.0.0.1:8000/). Escribe `Hola` y despues
   `Necesito hablar con un tecnico` para comprobar la creacion de un caso.
4. Abre [soporte](http://127.0.0.1:8000/soporte). Copia el valor de ADMIN_API_TOKEN
   desde `data/acceso_soporte.txt`, entra y responde al caso. Veras la respuesta
   del tecnico en el chat. Cierra el caso para devolverlo a Luna.
5. Pon manuales aprobados en `knowledge/documentos/`. Para respuestas reales
   configura OpenAI en `.env`; para WhatsApp completa tambien las variables de
   Meta y registra una URL HTTPS `/webhook`. Los valores exactos van en readme.md.

El preparador guarda un respaldo de .env y genera accesos locales. Selecciona
SQLite y modo simulado; no borra la base. Funciona localmente sin claves externas.
No vuelvas a ejecutar el preparador despues de cambiar al modo real salvo que
quieras volver al modo local. Nunca compartas .env o data/acceso_soporte.txt.

No se incluyen credenciales ni manuales ficticios. El modo real y el webhook
externo necesitan tus cuentas y una prueba real. Primero comprueba este paquete
en tu rama de trabajo; el ZIP no contiene .git ni un entorno virtual.
