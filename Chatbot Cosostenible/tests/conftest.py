"""Las pruebas usan una BD temporal y nunca las credenciales del proyecto."""
import os
import tempfile
from pathlib import Path

_test_root = Path(tempfile.mkdtemp(prefix="cosostenible_tests_"))
os.environ.update({
    "DATABASE_URL": f"sqlite:///{(_test_root / 'tests.db').as_posix()}",
    "KNOWLEDGE_DIR": str(_test_root / "documentos"),
    "APP_ENV": "local", "CHAT_MODE": "simulado",
    "OPENAI_API_KEY": "", "OPENAI_MODEL": "",
    "WHATSAPP_TOKEN": "", "WHATSAPP_VERIFY_TOKEN": "", "META_APP_SECRET": "",
    "ADMIN_API_TOKEN": "token-administracion-solo-pruebas",
    "CHAT_API_TOKEN": "token-chat-solo-pruebas",
})

import pytest


@pytest.fixture
def api(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from app.core.config import settings
    from app.db.database import Base, engine, init_db
    from app.main import create_app
    from app.security import _rate_limits

    Base.metadata.drop_all(bind=engine)
    init_db()
    _rate_limits.clear()
    monkeypatch.setattr(settings, "KNOWLEDGE_DIR", tmp_path / "documentos")
    monkeypatch.setattr(settings, "RATE_LIMIT_PER_MINUTE", 1000)
    application = create_app(enable_worker=False)
    with TestClient(application, client=("127.0.0.1", 45000)) as client:
        yield client
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def admin_headers():
    from app.core.config import settings
    return {"Authorization": f"Bearer {settings.ADMIN_API_TOKEN}"}
