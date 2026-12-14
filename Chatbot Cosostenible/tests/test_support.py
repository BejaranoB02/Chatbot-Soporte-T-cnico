"""Contratos de soporte con BD aislada y sin llamadas a proveedores."""

import importlib
import json
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.db.database import Base, utcnow
from app.db.models import Conversation, Message, SupportCase, WebhookEvent


@pytest.fixture
def support_api(tmp_path, monkeypatch):
    module = importlib.import_module("app.support.router")
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'support.db').as_posix()}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    monkeypatch.setattr(module, "SessionLocal", sessions)
    monkeypatch.setattr(settings, "ADMIN_API_TOKEN", "support-test-token")
    app = FastAPI()
    app.include_router(module.router)
    headers = {"Authorization": "Bearer support-test-token"}
    with TestClient(app) as client:
        yield client, sessions, headers
    engine.dispose()


def add_case(sessions, channel="web", client_id=None):
    with sessions() as db:
        conversation = Conversation(
            client_id=client_id or str(uuid4()), channel=channel, state="human"
        )
        db.add(conversation)
        db.flush()
        case = SupportCase(
            conversation_id=conversation.id,
            state="open",
            reason="Falta documentación suficiente.",
            summary="Consulta de prueba para soporte.",
        )
        db.add(case)
        db.commit()
        return conversation.id, case.id


def test_support_requires_admin_on_reads_and_writes(support_api, monkeypatch):
    client, _, headers = support_api
    assert client.get("/soporte/api/casos").status_code == 401
    assert client.post("/soporte/api/casos/1/cerrar").status_code == 401
    assert client.get("/soporte/api/eventos", headers={"Authorization": "Bearer incorrecto"}).status_code == 401
    assert client.get("/soporte/api/casos", headers=headers).status_code == 200
    monkeypatch.setattr(settings, "ADMIN_API_TOKEN", "")
    assert client.get("/soporte/api/casos", headers=headers).status_code == 503


def test_web_reply_is_persisted_and_close_reenables_bot(support_api):
    client, sessions, headers = support_api
    conversation_id, case_id = add_case(sessions)
    response = client.post(
        f"/soporte/api/casos/{case_id}/responder",
        headers=headers,
        json={"mensaje": "  Revisaremos el modelo del equipo.  "},
    )
    assert response.status_code == 200
    assert response.json()["estado"] == "disponible_en_chat"
    assert response.json()["evento_id"] is None
    with sessions() as db:
        message = db.scalar(select(Message))
        assert message.content == "Revisaremos el modelo del equipo."
        assert message.role == "operator"
        assert db.get(Conversation, conversation_id).state == "human"
        assert db.get(SupportCase, case_id).state == "in_progress"
    detail = client.get(f"/soporte/api/casos/{case_id}", headers=headers).json()
    assert detail["mensajes"][0]["rol"] == "operator"
    assert detail["mensajes"][0]["fuentes"] == []
    result = client.post(f"/soporte/api/casos/{case_id}/cerrar", headers=headers)
    assert result.status_code == 200
    assert result.json()["estado_conversacion"] == "bot"
    assert client.post(
        f"/soporte/api/casos/{case_id}/responder", headers=headers, json={"mensaje": "No debe enviarse"}
    ).status_code == 409


def test_closing_one_case_keeps_other_active_case_in_human_state(support_api):
    client, sessions, headers = support_api
    conversation_id, case_id = add_case(sessions)
    with sessions() as db:
        other = SupportCase(conversation_id=conversation_id, state="in_progress")
        db.add(other)
        db.commit()
        other_id = other.id
    first = client.post(f"/soporte/api/casos/{case_id}/cerrar", headers=headers)
    assert first.json()["estado_conversacion"] == "human"
    last = client.post(f"/soporte/api/casos/{other_id}/cerrar", headers=headers)
    assert last.json()["estado_conversacion"] == "bot"


@pytest.mark.parametrize("message", ["", "   \n  ", "x" * 3501])
def test_operator_message_rejects_empty_or_oversized_text(support_api, message):
    client, sessions, headers = support_api
    _, case_id = add_case(sessions)
    response = client.post(
        f"/soporte/api/casos/{case_id}/responder", headers=headers, json={"mensaje": message}
    )
    assert response.status_code == 422
    with sessions() as db:
        assert db.scalar(select(Message)) is None
        assert db.get(SupportCase, case_id).state == "open"


def test_whatsapp_reply_is_queued_atomically_without_sending(support_api, monkeypatch):
    client, sessions, headers = support_api
    conversation_id, case_id = add_case(sessions, "whatsapp", "123456789:573001234567")
    service = importlib.import_module("app.whatsapp.webhook_service")
    calls = []

    async def forbidden_send(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("El endpoint de soporte no debe enviar mensajes directamente")

    monkeypatch.setattr(service, "send_text", forbidden_send)
    result = client.post(
        f"/soporte/api/casos/{case_id}/responder", headers=headers, json={"mensaje": "Respuesta humana"}
    )
    assert result.status_code == 200
    assert result.json()["estado"] == "en_cola"
    assert not calls
    with sessions() as db:
        event = db.get(WebhookEvent, result.json()["evento_id"])
        assert event.status == "pending"
        assert event.kind == "operator"
        assert event.conversation_id == conversation_id
        assert event.reply_text == "Respuesta humana"
        assert event.phone_number_id == "123456789"
        assert event.client_id == "573001234567"
        message = db.scalar(select(Message))
        assert message.external_id == event.id
    detail = client.get(f"/soporte/api/casos/{case_id}", headers=headers).json()
    assert detail["mensajes"][0]["estado_envio"] == "pending"


def test_uncertain_retry_requires_confirmation_and_reuses_reply(support_api):
    client, sessions, headers = support_api
    conversation_id, _ = add_case(sessions)
    with sessions() as db:
        db.add(WebhookEvent(
            id="operator:uncertain-test", kind="operator", client_id="573001234567",
            phone_number_id="123456789", conversation_id=conversation_id,
            status="uncertain", attempts=2, locked_at=utcnow(),
            reply_text="Respuesta ya preparada", result_json='{"modo":"simulado"}',
            error="Envío sin confirmación",
        ))
        db.commit()
    path = "/soporte/api/eventos/operator:uncertain-test/reintentar"
    assert client.post(path, headers=headers, json={"confirmacion": False}).status_code == 409
    with sessions() as db:
        assert db.get(WebhookEvent, "operator:uncertain-test").status == "uncertain"
    assert client.post(path, headers=headers, json={"confirmacion": True}).status_code == 200
    with sessions() as db:
        event = db.get(WebhookEvent, "operator:uncertain-test")
        assert event.status == "pending"
        assert event.attempts == 0
        assert event.locked_at is None
        assert event.error is None
        assert event.reply_text == "Respuesta ya preparada"
        assert json.loads(event.result_json)["modo"] == "simulado"
    # Un doble clic no puede reiniciar un evento ya pendiente o en ejecución.
    assert client.post(path, headers=headers, json={"confirmacion": True}).status_code == 409


def test_event_error_output_redacts_credentials(support_api):
    client, sessions, headers = support_api
    with sessions() as db:
        db.add(WebhookEvent(
            id="error-redaction-test", client_id="573001234567", status="failed",
            error="Authorization: Bearer PRIVATE_TEST_TOKEN api_key=private_example_key",
        ))
        db.commit()
    result = client.get("/soporte/api/eventos?estado=failed", headers=headers)
    assert result.status_code == 200
    body = result.text
    assert "PRIVATE_TEST_TOKEN" not in body
    assert "private_example_key" not in body
    assert result.json()["eventos"][0]["estado"] == "failed"


def test_detail_handles_missing_cases_and_malformed_source_data(support_api):
    client, sessions, headers = support_api
    assert client.get("/soporte/api/casos/999999", headers=headers).status_code == 404
    conversation_id, case_id = add_case(sessions)
    with sessions() as db:
        db.add(Message(conversation_id=conversation_id, role="assistant", content="Prueba", sources="null"))
        db.commit()
    result = client.get(f"/soporte/api/casos/{case_id}", headers=headers)
    assert result.status_code == 200
    assert result.json()["mensajes"][0]["fuentes"] == []
