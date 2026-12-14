"""Pruebas locales: nunca se hacen envíos reales ni se necesitan claves."""
import asyncio
import hashlib
import hmac
import json
from datetime import timedelta

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.db.database import Base, utcnow
from app.db.models import Conversation, Message, WebhookEvent
from app.whatsapp import processor, service, webhook_service as queue
from app.whatsapp.router import MAX_WEBHOOK_BYTES, router
from app.whatsapp.security import validar_firma


def run(coro):
    return asyncio.run(coro)


def event_payload(event_id="wamid.test", message_type="text", body="Hola"):
    message = {"id": event_id, "from": "573001234567", "type": message_type}
    if message_type == "text":
        message["text"] = {"body": body}
    return {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {
        "metadata": {"phone_number_id": "123456789"}, "messages": [message],
    }}]}]}


@pytest.fixture
def store(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    @event.listens_for(engine, "connect")
    def foreign_keys(connection, record):
        connection.execute("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(queue, "SessionLocal", sessions)
    monkeypatch.setattr(processor, "SessionLocal", sessions)
    monkeypatch.setattr(settings, "META_APP_SECRET", "test-secret")
    monkeypatch.setattr(settings, "WHATSAPP_TOKEN", "test-token")
    monkeypatch.setattr(settings, "WHATSAPP_VERIFY_TOKEN", "test-verify")
    monkeypatch.setattr(settings, "GRAPH_API_VERSION", "v25.0")
    monkeypatch.setattr(settings, "MAX_QUEUE_ATTEMPTS", 3)
    yield sessions
    engine.dispose()


@pytest.fixture
def client(store):
    application = FastAPI()
    application.include_router(router)
    with TestClient(application) as test_client:
        yield test_client


def signed_post(client, data):
    raw = json.dumps(data).encode()
    signature = "sha256=" + hmac.new(b"test-secret", raw, hashlib.sha256).hexdigest()
    return client.post("/webhook", content=raw, headers={
        "X-Hub-Signature-256": signature, "Content-Type": "application/json",
    })


def test_signature_requires_secret_and_correct_format(store, monkeypatch):
    raw = b"{}"
    valid = "sha256=" + hmac.new(b"test-secret", raw, hashlib.sha256).hexdigest()
    assert validar_firma(raw, valid)
    assert not validar_firma(raw, "sha256=ñ")
    assert not validar_firma(raw, "")
    assert not validar_firma(b"changed", valid)
    monkeypatch.setattr(settings, "META_APP_SECRET", "")
    assert not validar_firma(raw, valid)


def test_verification_and_missing_configuration(client, monkeypatch):
    parameters = {"hub.mode": "subscribe", "hub.verify_token": "test-verify", "hub.challenge": "123"}
    assert client.get("/webhook", params=parameters).text == "123"
    assert client.get("/webhook", params={**parameters, "hub.verify_token": "wrong"}).status_code == 403
    monkeypatch.setattr(settings, "WHATSAPP_VERIFY_TOKEN", "")
    assert client.get("/webhook", params=parameters).status_code == 503
    monkeypatch.setattr(settings, "META_APP_SECRET", "")
    assert signed_post(client, event_payload()).status_code == 503


def test_webhook_authenticates_validates_and_bounds_input(client):
    assert client.post("/webhook", json=event_payload()).status_code == 403
    assert signed_post(client, {"entry": "invalid"}).status_code == 400
    assert signed_post(client, ["invalid"]).status_code == 400
    assert signed_post(client, {"entry": [{"changes": [{"value": {"messages": [{"id": "x", "from": "1", "type": "text"}]}}]}]}).status_code == 400
    assert client.post("/webhook", content=b"x" * (MAX_WEBHOOK_BYTES + 1)).status_code == 413
    raw = b"{"
    signature = "sha256=" + hmac.new(b"test-secret", raw, hashlib.sha256).hexdigest()
    assert client.post("/webhook", content=raw, headers={"X-Hub-Signature-256": signature}).status_code == 400


def test_webhook_acknowledges_durable_events_and_deduplicates(client, store, monkeypatch):
    async def forbidden(*args, **kwargs):
        raise AssertionError("El endpoint no debe ejecutar IA ni envío.")
    monkeypatch.setattr(queue, "send_text", forbidden)
    monkeypatch.setattr(queue, "procesar_mensaje", forbidden)
    assert signed_post(client, event_payload()).json()["encolados"] == 1
    assert signed_post(client, event_payload()).json()["encolados"] == 0
    with store() as session:
        events = session.scalars(select(WebhookEvent)).all()
        assert len(events) == 1
        assert events[0].status == "pending"
    assert signed_post(client, {"entry": [{"changes": [{"value": {"statuses": [{"status": "delivered"}]}}]}]}).json()["encolados"] == 0


def test_worker_retries_saved_response_without_regenerating(store, monkeypatch):
    run(queue.procesar_webhook(event_payload()))
    generated, sent = [], []
    async def prepare(*args, **kwargs):
        generated.append(kwargs["external_id"])
        return {"respuesta": "Respuesta guardada", "enviar_respuesta": True}
    async def send(*args):
        sent.append(args[-1])
        if len(sent) == 1:
            raise service.ErrorEnvioTemporal("Meta respondió HTTP 429.")
        return {"messages": [{"id": "wamid.outbound"}]}
    monkeypatch.setattr(queue, "procesar_mensaje", prepare)
    monkeypatch.setattr(queue, "send_text", send)
    assert run(queue.process_pending_once())
    with store() as session:
        row = session.get(WebhookEvent, "wamid.test")
        assert row.status == "retry" and row.reply_text == "Respuesta guardada"
        row.available_at = utcnow() - timedelta(seconds=1)
        session.commit()
    assert run(queue.process_pending_once())
    with store() as session:
        row = session.get(WebhookEvent, "wamid.test")
        assert row.status == "done" and row.attempts == 2
        assert row.outbound_id == "wamid.outbound"
    assert generated == ["wamid.test"]
    assert sent == ["Respuesta guardada", "Respuesta guardada"]
    assert not run(queue.process_pending_once())


@pytest.mark.parametrize("exception,status", [
    (service.ErrorEnvioIncierto("Timeout ambiguo"), "uncertain"),
    (service.ErrorEnvioPermanente("Token no válido"), "failed"),
])
def test_worker_does_not_automatically_repeat_uncertain_or_permanent(store, monkeypatch, exception, status):
    run(queue.procesar_webhook(event_payload()))
    async def prepare(*args, **kwargs):
        return {"respuesta": "Respuesta", "enviar_respuesta": True}
    async def send(*args):
        raise exception
    monkeypatch.setattr(queue, "procesar_mensaje", prepare)
    monkeypatch.setattr(queue, "send_text", send)
    run(queue.process_pending_once())
    with store() as session:
        assert session.get(WebhookEvent, "wamid.test").status == status
    assert not run(queue.process_pending_once())


def test_retry_budget_is_bounded(store, monkeypatch):
    run(queue.procesar_webhook(event_payload()))
    async def prepare(*args, **kwargs):
        return {"respuesta": "Respuesta", "enviar_respuesta": True}
    async def send(*args):
        raise service.ErrorEnvioTemporal("Servicio temporalmente no disponible")
    monkeypatch.setattr(queue, "procesar_mensaje", prepare)
    monkeypatch.setattr(queue, "send_text", send)
    for _ in range(3):
        run(queue.process_pending_once())
        with store() as session:
            row = session.get(WebhookEvent, "wamid.test")
            row.available_at = utcnow() - timedelta(seconds=1)
            session.commit()
    with store() as session:
        row = session.get(WebhookEvent, "wamid.test")
        assert row.status == "failed" and row.attempts == 3


def test_recovery_distinguishes_preparation_from_inflight_send(store):
    old = utcnow() - timedelta(minutes=11)
    with store() as session:
        session.add_all([
            WebhookEvent(id="preparing", client_id="1", status="processing", attempts=1, locked_at=old, reply_text="Saved"),
            WebhookEvent(id="sending", client_id="1", status="sending", attempts=1, locked_at=old),
            WebhookEvent(id="exhausted", client_id="1", status="processing", attempts=3, locked_at=old),
            WebhookEvent(id="fresh", client_id="1", status="processing", attempts=1, locked_at=utcnow()),
        ])
        session.commit()
    assert queue.recuperar_eventos_abandonados() == 3
    with store() as session:
        assert session.get(WebhookEvent, "preparing").status == "retry"
        assert session.get(WebhookEvent, "preparing").reply_text == "Saved"
        assert session.get(WebhookEvent, "sending").status == "uncertain"
        assert session.get(WebhookEvent, "exhausted").status == "failed"
        assert session.get(WebhookEvent, "fresh").status == "processing"


def test_operator_reply_is_atomic_and_bypasses_ai(store, monkeypatch):
    with store() as session:
        conversation = Conversation(client_id="123456789:573001234567", channel="whatsapp", state="human")
        session.add(conversation)
        session.flush()
        event_id = queue.enqueue_operator_reply("123456789", "573001234567", "Respuesta humana", conversation.id, db=session)
        session.commit()
    async def forbidden(*args, **kwargs):
        raise AssertionError("Una respuesta humana no debe pasar por IA.")
    async def send(*args):
        assert args[-1] == "Respuesta humana"
        return {"messages": [{"id": "wamid.operator"}]}
    monkeypatch.setattr(queue, "procesar_mensaje", forbidden)
    monkeypatch.setattr(queue, "send_text", send)
    assert run(queue.process_pending_once())
    with store() as session:
        assert session.get(WebhookEvent, event_id).status == "done"


def test_non_text_is_logged_and_does_not_interrupt_human(store):
    with store() as session:
        session.add(Conversation(client_id="123456789:573001234567", channel="whatsapp", state="human"))
        session.commit()
    result = run(processor.procesar_mensaje("123456789", "573001234567", "", external_id="wamid.image", payload_type="image"))
    assert result["enviar_respuesta"] is False
    with store() as session:
        messages = session.scalars(select(Message)).all()
        assert len(messages) == 1 and messages[0].role == "user"
        assert "archivo no procesado" in messages[0].content


@pytest.mark.parametrize("http_status,error_class", [
    (401, service.ErrorEnvioPermanente), (403, service.ErrorEnvioPermanente),
    (429, service.ErrorEnvioTemporal), (503, service.ErrorEnvioTemporal),
])
def test_transport_classifies_http_errors(store, monkeypatch, http_status, error_class):
    original_client = httpx.AsyncClient
    def factory(**kwargs):
        return original_client(transport=httpx.MockTransport(lambda request: httpx.Response(http_status, json={"error": "fake"})), **kwargs)
    monkeypatch.setattr(service.httpx, "AsyncClient", factory)
    with pytest.raises(error_class):
        run(service.send_text("123456789", "573001234567", "Prueba"))


def test_transport_timeout_is_uncertain_and_success_requires_id(store, monkeypatch):
    original_client = httpx.AsyncClient
    def timeout(request):
        raise httpx.ReadTimeout("Simulado")
    monkeypatch.setattr(service.httpx, "AsyncClient", lambda **kwargs: original_client(transport=httpx.MockTransport(timeout), **kwargs))
    with pytest.raises(service.ErrorEnvioIncierto):
        run(service.send_text("123456789", "573001234567", "Prueba"))
    monkeypatch.setattr(service.httpx, "AsyncClient", lambda **kwargs: original_client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"success": True})), **kwargs))
    with pytest.raises(service.ErrorEnvioIncierto):
        run(service.send_text("123456789", "573001234567", "Prueba"))
    monkeypatch.setattr(service.httpx, "AsyncClient", lambda **kwargs: original_client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"messages": [{"id": "outgoing.id"}]})), **kwargs))
    assert run(service.send_text("123456789", "573001234567", "Prueba"))["messages"][0]["id"] == "outgoing.id"
