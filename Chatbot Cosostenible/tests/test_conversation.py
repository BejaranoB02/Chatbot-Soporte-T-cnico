import asyncio
import json
from types import SimpleNamespace

from sqlalchemy import func, select

from app.core.config import settings
from app.db.database import SessionLocal
from app.db.models import Message, SupportCase, WebhookEvent
from app.schemas import ConsultaChat


def test_application_routes_and_missing_credentials(api):
    assert api.get("/").status_code == 200
    assert api.get("/soporte").status_code == 200
    assert api.get("/health").json()["modo"] == "simulado"
    paths = api.get("/openapi.json").json()["paths"]
    assert "/webhook" in paths and "/chat/openai" in paths
    assert api.get("/webhook").status_code == 503
    assert api.post("/chat/openai", json={"mensaje": "Hola"}).status_code == 503
    assert api.post("/chat/mensaje", json={"mensaje": "   "}).status_code == 422


def test_conversation_history_and_isolation(api):
    first = api.post("/chat/mensaje", json={"mensaje": "Hola", "cliente_id": "cliente-a"}).json()
    cid = first["conversacion_id"]
    assert not first["requiere_escalamiento"]
    second = api.post("/chat/mensaje", json={"mensaje": "Tengo un equipo REF999 sin documentacion", "cliente_id": "cliente-a", "conversacion_id": cid}).json()
    assert second["caso_id"] and second["estado"] == "human"
    history = api.get(f"/chat/conversaciones/{cid}", params={"cliente_id": "cliente-a"}).json()
    assert len(history["mensajes"]) == 4
    assert api.get(f"/chat/conversaciones/{cid}", params={"cliente_id": "cliente-b"}).status_code == 404
    assert api.post("/chat/mensaje", json={"mensaje": "Hola", "conversacion_id": cid, "cliente_id": "cliente-b"}).status_code == 404


def test_greeting_does_not_skip_equipment_identification(api):
    first = api.post("/chat/mensaje", json={"mensaje": "Hola", "cliente_id": "sin-modelo"}).json()
    second = api.post("/chat/mensaje", json={"mensaje": "Mi inversor no enciende", "cliente_id": "sin-modelo", "conversacion_id": first["conversacion_id"]}).json()
    assert not second["requiere_escalamiento"]
    assert "referencia" in second["respuesta"]


def test_equipment_change_does_not_reintroduce_old_model(api):
    from app.conversation_service import _consulta_para_fuentes
    history = [{"rol": "user", "contenido": "Equipo A100"}, {"rol": "user", "contenido": "Ahora es B200"}]
    query = _consulta_para_fuentes("Y el voltaje?", history)
    assert "B200" in query and "A100" not in query
    query = _consulta_para_fuentes("Aparece alarma E011", history)
    assert "B200" in query and "A100" not in query


def test_pdf_source_page_is_preserved(api):
    from pypdf import PdfWriter
    from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
    from app.knowledge.service import buscar_documentos
    settings.KNOWLEDGE_DIR.mkdir(parents=True, exist_ok=True)
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=300)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 20 250 Td (DEMO321 codigo ZETA. Documento ficticio para pruebas.) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    writer.write(settings.KNOWLEDGE_DIR / "DEMO321.pdf")
    docs = buscar_documentos("DEMO321 codigo ZETA")
    assert docs and docs[0]["pagina"] == 1


def test_escalation_operator_response_and_close(api, admin_headers):
    response = api.post("/chat/mensaje", json={"mensaje": "Necesito hablar con un tecnico", "cliente_id": "cliente-soporte"}).json()
    case_id, cid = response["caso_id"], response["conversacion_id"]
    assert api.get("/soporte/api/casos").status_code == 401
    result = api.post(f"/soporte/api/casos/{case_id}/responder", headers=admin_headers, json={"mensaje": "Hola, soy del equipo de soporte. Describe la alarma."})
    assert result.status_code == 200
    history = api.get(f"/chat/conversaciones/{cid}", params={"cliente_id": "cliente-soporte"}).json()
    assert any(m["rol"] == "operator" for m in history["mensajes"])
    again = api.post("/chat/mensaje", json={"mensaje": "Aparece una alarma", "cliente_id": "cliente-soporte", "conversacion_id": cid}).json()
    assert again["caso_id"] == case_id
    with SessionLocal() as db:
        assert db.scalar(select(func.count(SupportCase.id))) == 1
    assert api.post(f"/soporte/api/casos/{case_id}/cerrar", headers=admin_headers).status_code == 200
    answer = api.post("/chat/mensaje", json={"mensaje": "Gracias", "cliente_id": "cliente-soporte", "conversacion_id": cid}).json()
    assert answer["estado"] == "bot"


def test_approved_document_and_exact_model(api):
    settings.KNOWLEDGE_DIR.mkdir(parents=True, exist_ok=True)
    (settings.KNOWLEDGE_DIR / "PRUEBA_DEMO123.txt").write_text("Documento ficticio de prueba. DEMO123: el codigo de prueba ZETA identifica una consulta de demostracion. No es un equipo real.")
    from app.knowledge.service import buscar_documentos
    assert buscar_documentos("DEMO123 codigo ZETA")
    assert not buscar_documentos("OTRO999 codigo ZETA")
    response = api.post("/chat/simulado", json={"mensaje": "DEMO123 codigo ZETA"}).json()
    assert response["modo"] == "simulado" and response["fuentes"]
    assert "MODO DE PRUEBA" in response["respuesta"]


def test_openai_contract_and_invalid_sources(api, monkeypatch):
    import app.openai_service as service
    captured = {}
    source = {"id": "real-id", "documento": "manual.txt", "pagina": None, "texto": "Texto aprobado"}
    parsed = service.ResultadoOpenAI(respuesta="Respuesta de prueba", tipo="respuesta", fuentes_ids=["real-id"])

    class FakeClient:
        responses = None
        def __init__(self): self.responses = self
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        async def parse(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(status="completed", output_parsed=parsed)

    monkeypatch.setattr(service, "crear_cliente_openai", FakeClient)
    result = asyncio.run(service.responder_openai(ConsultaChat(mensaje="Consulta"), historial=[{"rol": "user", "contenido": "Dato anterior"}], documentos=[source]))
    assert result.fuentes[0].id == "real-id"
    assert captured["store"] is False and captured["max_output_tokens"] == settings.MAX_OUTPUT_TOKENS
    assert json.loads(captured["input"])["historial"][0]["contenido"] == "Dato anterior"
    parsed.fuentes_ids = ["inventado"]
    result = asyncio.run(service.responder_openai(ConsultaChat(mensaje="Consulta"), documentos=[source]))
    assert result.requiere_escalamiento and not result.fuentes


def test_real_openai_sdk_parses_mock_http_response(api, monkeypatch):
    import httpx2
    from openai import AsyncOpenAI
    import app.openai_service as service
    captured = {}

    def handle(request):
        captured.update(json.loads(request.content))
        body = {
            "id": "resp_test", "object": "response", "created_at": 1,
            "status": "completed", "model": "modelo-prueba", "error": None,
            "incomplete_details": None,
            "output": [{"id": "msg_test", "type": "message", "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": json.dumps({"respuesta": "Respuesta de prueba respaldada.", "tipo": "respuesta", "fuentes_ids": ["doc1"]}), "annotations": []}]}],
            "usage": {"input_tokens": 10, "output_tokens": 10, "total_tokens": 20},
        }
        return httpx2.Response(200, json=body)

    def factory():
        return AsyncOpenAI(api_key="clave-solo-test", max_retries=0, http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handle)))

    monkeypatch.setattr(service, "crear_cliente_openai", factory)
    monkeypatch.setattr(settings, "OPENAI_MODEL", "modelo-prueba")
    response = asyncio.run(service.responder_openai(ConsultaChat(mensaje="Consulta de prueba"), documentos=[{"id": "doc1", "documento": "manual.txt", "pagina": 1, "texto": "Texto aprobado."}]))
    assert response.fuentes[0].id == "doc1"
    assert captured["text"]["format"]["type"] == "json_schema"
    assert captured["store"] is False


def test_whatsapp_end_to_end_without_network(api, monkeypatch, admin_headers):
    import app.whatsapp.webhook_service as queue
    import hashlib, hmac
    monkeypatch.setattr(settings, "META_APP_SECRET", "secreto-de-prueba")
    monkeypatch.setattr(settings, "WHATSAPP_TOKEN", "token-de-prueba")
    sent = []

    async def fake_send(phone_id, cliente, texto):
        sent.append((phone_id, cliente, texto))
        return {"messages": [{"id": f"out-{len(sent)}"}]}

    monkeypatch.setattr(queue, "send_text", fake_send)

    def receive(identifier, text):
        payload = {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "123"}, "messages": [{"id": identifier, "from": "573001234567", "type": "text", "text": {"body": text}}]}}]}]}
        raw = json.dumps(payload).encode()
        signature = "sha256=" + hmac.new(settings.META_APP_SECRET.encode(), raw, hashlib.sha256).hexdigest()
        return api.post("/webhook", content=raw, headers={"Content-Type": "application/json", "X-Hub-Signature-256": signature})

    assert receive("wamid.1", "Hola").status_code == 200
    assert receive("wamid.1", "Hola").status_code == 200
    assert asyncio.run(queue.process_pending_once())
    assert len(sent) == 1
    assert not asyncio.run(queue.process_pending_once())
    assert receive("wamid.2", "Necesito hablar con un tecnico").status_code == 200
    asyncio.run(queue.process_pending_once())
    assert len(sent) == 2
    with SessionLocal() as db:
        case_id = db.scalar(select(SupportCase.id))
        assert case_id is not None
    assert receive("wamid.3", "Envio mas datos").status_code == 200
    asyncio.run(queue.process_pending_once())
    assert len(sent) == 2  # No interrumpe la atencion humana.
    result = api.post(f"/soporte/api/casos/{case_id}/responder", headers=admin_headers, json={"mensaje": "Mensaje del tecnico de prueba"})
    assert result.json()["estado"] == "en_cola"
    asyncio.run(queue.process_pending_once())
    assert sent[-1][2] == "Mensaje del tecnico de prueba"


def test_whatsapp_response_idempotency(api):
    from app.conversation_service import responder_conversacion
    query = ConsultaChat(mensaje="Necesito un asesor")
    first = asyncio.run(responder_conversacion(query, canal="whatsapp", cliente_id="123:456", external_id="wamid-retry"))
    second = asyncio.run(responder_conversacion(query, canal="whatsapp", cliente_id="123:456", external_id="wamid-retry"))
    assert first.model_dump() == second.model_dump()
    with SessionLocal() as db:
        assert db.scalar(select(func.count(Message.id))) == 2
        assert db.scalar(select(func.count(SupportCase.id))) == 1
