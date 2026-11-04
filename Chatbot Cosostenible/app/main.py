from fastapi import FastAPI

app = FastAPI()


@app.get("/")
def home():
    return {"mensaje": "Servidor funcionando correctamente"}

@app.get("/health")
def health():
    return {
        "status": "ok"
    }