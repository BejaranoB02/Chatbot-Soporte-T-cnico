import os
from dotenv import load_dotenv

load_dotenv()


class Settings:
    APP_NAME = "Chatbot Soporte Tecnico"
    APP_VERSION = "0.1.0"

    DATABASE_URL: str = os.getenv("DATABASE_URL", "")


settings = Settings()