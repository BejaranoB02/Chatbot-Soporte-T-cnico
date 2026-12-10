from fastapi import FastAPI

from app.whatsapp.router import router as whatsapp_router

app = FastAPI()

app.include_router(whatsapp_router)


@app.get("/")
def home():
    return {"mensaje": "Servidor funcionando correctamente"}


@app.get("/health")
def health():
    return {"status": "ok"}