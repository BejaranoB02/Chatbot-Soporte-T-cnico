"""Regresiones del registro progresivo. No usan red ni credenciales reales."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.db.database import SessionLocal
from app.db.models import ClientProfile, TechnicalIntake
from app.schemas import ConsultaChat, RespuestaChat


@pytest.fixture
def ai(api, monkeypatch):
    import app.conversation_service as service
    captured = []
    async def respond(query, *, historial, documentos):
        captured.append((query, historial, documentos))
        return RespuestaChat(respuesta='¿Qué comportamiento observas?', modo='openai', requiere_escalamiento=False)
    monkeypatch.setattr(service, 'responder_openai', respond)
    monkeypatch.setattr(settings, 'OPENAI_API_KEY', 'solo-pruebas')
    monkeypatch.setattr(settings, 'OPENAI_MODEL', 'modelo-prueba')
    return api, captured


def send(client, text, who='flexible'):
    r = client.post('/chat/openai', json={'mensaje': text, 'cliente_id': who})
    assert r.status_code == 200, r.text
    return r.json()


def test_saludo_invita_a_consultar_sin_pedir_identidad(ai):
    client, calls = ai
    result = send(client, 'Hola')
    assert 'ayudarte' in result['respuesta']
    assert 'nombre' not in result['respuesta'].lower()
    assert 'serial' not in result['respuesta'].lower()
    assert not calls


@pytest.mark.parametrize('text', [
    '¿Qué es un MPPT?',
    'Mi inversor no enciende',
    'Tengo un inversor SRNE ASP de 10 kW con alarma 58',
    'DEMO123 codigo ZETA',
])
def test_consulta_llega_a_ia_sin_nombre_ni_serial(ai, text):
    client, calls = ai
    result = send(client, text)
    assert len(calls) == 1
    assert calls[0][0].mensaje == text
    assert result['estado'] == 'bot' and not result['caso_id']
    with SessionLocal() as db:
        profile = db.get(ClientProfile, result['conversacion_id'])
        assert profile.initial_query == text
        assert profile.name == '' and profile.serial == ''
        assert profile.registration_end_id is not None


def test_responde_consulta_despues_de_saludo(ai):
    client, calls = ai
    send(client, 'Hola')
    send(client, '¿Qué significa la alarma 58?')
    assert len(calls) == 1
    assert 'alarma 58' in calls[0][0].mensaje


def test_registro_heredado_incompleto_deja_de_bloquear(ai):
    client, calls = ai
    result = send(client, 'Hola')
    with SessionLocal() as db:
        profile = db.get(ClientProfile, result['conversacion_id'])
        profile.initial_query = 'Mi inversor no enciende'
        row = db.get(TechnicalIntake, profile.conversation_id)
        row.payload = json.dumps({'_pending': ['serial'], 'marca': 'SRNE'})
        db.commit()
    send(client, 'No tengo el serial')
    assert len(calls) == 1
    assert calls[0][0].mensaje == 'Mi inversor no enciende'
    with SessionLocal() as db:
        row = db.get(TechnicalIntake, result['conversacion_id'])
        assert '_pending' not in json.loads(row.payload)


def test_datos_tardios_completan_ficha_sin_reabrir_registro(ai):
    client, calls = ai
    result = send(client, 'Mi inversor no enciende')
    send(client, 'Marca: SRNE\nModelo: ASP\nPotencia: 10 kW\nSerial: ABC123456')
    assert len(calls) == 2
    with SessionLocal() as db:
        profile = db.get(ClientProfile, result['conversacion_id'])
        data = json.loads(db.get(TechnicalIntake, profile.conversation_id).payload)
        assert profile.serial == 'ABC123456'
        assert data['marca'] == 'SRNE' and data['serie'] == 'ASP'
        assert data['potencia'] == '10 kW' and '_pending' not in data
    assert 'ABC123456' not in calls[-1][0].mensaje
    assert 'ABC123456' not in calls[-1][0].contexto


def test_datos_bateria_no_reemplazan_inversor(ai):
    client, calls = ai
    result = send(client, 'Tengo un inversor SRNE ASP de 10 kW con alarma 58')
    send(client, 'Bateria: Felicity LPBF\nVoltaje de bateria: 51.2\nCapacidad de bateria: 100')
    with SessionLocal() as db:
        data = json.loads(db.get(TechnicalIntake, result['conversacion_id']).payload)
        assert data['marca'].upper() == 'SRNE' and data['serie'] == 'ASP'
        assert data['capacidad_bateria'] == '100'
    assert len(calls) == 2


def test_historial_retiene_la_consulta_inicial(ai):
    client, calls = ai
    send(client, 'Mi inversor no enciende')
    send(client, 'No aparece ninguna alarma')
    assert any('Mi inversor no enciende' in m['contenido'] for m in calls[-1][1])
    assert calls[-1][0].mensaje == 'No aparece ninguna alarma'


@pytest.mark.parametrize('text', ['Sale humo del inversor', 'Quiero hablar con un tecnico'])
def test_seguridad_y_solicitud_humana_conservan_prioridad(ai, text):
    client, calls = ai
    result = send(client, text)
    assert result['requiere_escalamiento'] and result['caso_id']
    assert result['estado'] == 'human' and not calls


def test_fuente_inventada_sigue_rechazada(ai, monkeypatch):
    import app.openai_service as service
    class FakeClient:
        def __init__(self): self.responses = self
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        async def parse(self, **kwargs):
            return SimpleNamespace(status='completed', output_parsed=service.ResultadoOpenAI(
                respuesta='Contenido no respaldado', tipo='respuesta', fuentes_ids=['inventada']))
    monkeypatch.setattr(service, 'crear_cliente_openai', FakeClient)
    result = asyncio.run(service.responder_openai(ConsultaChat(mensaje='Consulta')))
    assert result.requiere_escalamiento and not result.fuentes
