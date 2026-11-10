import os
from dotenv import load_dotenv

load_dotenv()


class Settings:
    APP_NAME = "Chatbot Soporte Tecnico"
    APP_VERSION = "0.1.0"

    DATABASE_URL: str = os.getenv("DATABASE_URL", "")

    WHATSAPP_TOKEN: str = os.getenv("WHATSAPP_TOKEN", "")
    WHATSAPP_VERIFY_TOKEN: str = os.getenv("WHATSAPP_VERIFY_TOKEN", "")
    META_APP_SECRET: str = os.getenv("META_APP_SECRET", "")
    GRAPH_API_VERSION: str = os.getenv("GRAPH_API_VERSION", "v25.0")
    WHATSAPP_PHONE_NUMBER_ID: str = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
    WHATSAPP_BUSINESS_ACCOUNT_ID: str = os.getenv(
        "WHATSAPP_BUSINESS_ACCOUNT_ID", ""
    )


settings = Settings()