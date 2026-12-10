from fastapi import FastAPI

from app.chat_router import router as chat_router

app = FastAPI()
app.include_router(chat_router)


@app.get("/")
def home():
    return {"mensaje": "Servidor funcionando correctamente"}


@app.get("/health")
def health():
    return {"status": "ok"}
