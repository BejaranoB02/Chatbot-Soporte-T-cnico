import asyncio
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text

from app.chat_router import router as chat_router
from app.core.config import settings
from app.db.database import engine, init_db
from app.knowledge.service import indexar_documentos
from app.support.router import router as support_router
from app.whatsapp.router import router as whatsapp_router
from app.whatsapp.webhook_service import run_worker

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(*, enable_worker: bool = True):
    @asynccontextmanager
    async def lifespan(application):
        if settings.APP_ENV == "production":
            if not settings.ADMIN_API_TOKEN or not settings.CHAT_API_TOKEN:
                raise RuntimeError("Configura ADMIN_API_TOKEN y CHAT_API_TOKEN antes de publicar el servidor.")
            if settings.CHAT_MODE == "openai" and (not settings.OPENAI_API_KEY or not settings.OPENAI_MODEL):
                raise RuntimeError("Configura OPENAI_API_KEY y OPENAI_MODEL para el modo openai.")
        init_db()
        from chisbot_tickets.main import init as init_tickets
        init_tickets()
        await asyncio.to_thread(indexar_documentos)
        stop = asyncio.Event()
        worker = asyncio.create_task(run_worker(stop)) if enable_worker else None
        application.state.worker = worker
        try:
            yield
        finally:
            stop.set()
            if worker:
                try:
                    await asyncio.wait_for(worker, timeout=5)
                except asyncio.TimeoutError:
                    worker.cancel()
                    with suppress(asyncio.CancelledError):
                        await worker

    application = FastAPI(title=settings.APP_NAME, version=settings.APP_VERSION, lifespan=lifespan)
    application.include_router(chat_router)
    application.include_router(whatsapp_router)
    application.include_router(support_router)

    @application.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cache-Control"] = "no-store"
        return response

    @application.get("/", include_in_schema=False)
    def home():
        return FileResponse(STATIC_DIR / "index.html")

    @application.get("/soporte", include_in_schema=False)
    def soporte():
        if settings.SUPPORT_INTEGRATION:
            from fastapi.responses import RedirectResponse
            return RedirectResponse("/soporte/", status_code=307)
        return FileResponse(STATIC_DIR / "soporte.html")

    @application.get("/soporte-web", include_in_schema=False)
    def soporte_web():
        return FileResponse(STATIC_DIR / "soporte.html")

    @application.get("/health")
    def health():
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except Exception:
            return JSONResponse(status_code=503, content={"status": "error", "detalle": "Base de datos no disponible."})
        resumen = indexar_documentos()
        return {"status": "ok", "modo": settings.CHAT_MODE, "documentos": resumen["documentos"],
                "avisos_documentos": len(resumen["avisos"])}

    from chisbot_tickets.main import app as tickets_app
    application.mount("/soporte", tickets_app)
    return application


app = create_app()
