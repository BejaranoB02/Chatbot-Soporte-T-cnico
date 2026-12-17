import asyncio
import json
from datetime import timedelta
from sqlalchemy import select
from fastapi.testclient import TestClient
from app.core.config import settings
from app.db.database import Base, engine, SessionLocal, init_db, utcnow
from app.db.models import ChatContext, Conversation, WebhookEvent, Message
from app.whatsapp import webhook_service as queue
from chisbot_tickets import main as tickets
from app.main import create_app


def test_integrated_whatsapp_workflow(monkeypatch,tmp_path):
    Base.metadata.drop_all(engine); init_db()
    monkeypatch.setattr(tickets,'DB',tmp_path/'tickets.db')
    monkeypatch.setattr(settings,'SUPPORT_INTEGRATION',True)
    monkeypatch.setattr(settings,'WHATSAPP_PHONE_NUMBER_ID','123456')
    monkeypatch.setattr(settings,'WHATSAPP_TOKEN','test-token')
    monkeypatch.setattr(settings,'WHATSAPP_FLOW_ID','123456789')
    monkeypatch.setattr(settings,'CHAT_MODE','simulado')
    monkeypatch.setattr(settings,'KNOWLEDGE_DIR',tmp_path/'docs')
    tickets.init(); tickets.create_user('boss','Supervisor','test-password-123','supervisor'); tickets.create_user('agent','Agente','test-password-123','agent')
    sent=[]
    async def send(phone,to,body):
        sent.append((to,body)); return {'messages':[{'id':'wamid.out.'+str(len(sent))}]}
    async def send_payload(phone,to,payload):
        sent.append((to,payload)); return {'messages':[{'id':'wamid.out.'+str(len(sent))}]}
    monkeypatch.setattr(queue,'send_text',send); monkeypatch.setattr(queue,'send_payload',send_payload)
    def run(coro): return asyncio.run(coro)
    def inbound(mid,body,recipient='573001234567',interactive=None):
        msg={'id':mid,'from':recipient,'type':'text','text':{'body':body}}
        if interactive: msg.update(type='interactive',interactive=interactive)
        return run(queue.procesar_webhook({'entry':[{'changes':[{'value':{'metadata':{'phone_number_id':'123456'},'messages':[msg]}}]}]}))
    with TestClient(create_app(enable_worker=False)) as client:
        assert 'Soporte' in client.get('/soporte/').text
        client.headers.update({'X-Chisbot':'1'})
        assert client.post('/soporte/api/login',json={'username':'boss','password':'test-password-123'}).status_code==200
        # Global FIFO across contacts and persistent idempotence.
        assert inbound('m1','Hola')==1
        assert inbound('m2','Hola','573009999999')==1
        assert inbound('m1','Hola')==0
        assert run(queue.process_pending_once()); assert run(queue.process_pending_once())
        assert [x[0] for x in sent]==['573001234567','573009999999']
        rows=client.get('/soporte/api/tickets').json(); row=next(r for r in rows if r['wa_id']=='573001234567'); tid=row['id']
        assert row['stage']==tickets.BOT_STAGE and row['assigned'] is None
        # Expire a conversation's context without deleting its historical messages.
        with SessionLocal() as db:
            conv=db.scalar(select(Conversation).where(Conversation.client_id=='123456:573001234567')); cid=conv.id
            ctx=db.get(ChatContext,cid); ctx.last_inbound_at=utcnow()-timedelta(hours=13); db.commit()
        inbound('m3','Hola'); assert run(queue.process_pending_once())
        with SessionLocal() as db:
            assert db.get(ChatContext,cid).start_after_id>0
            assert len(list(db.scalars(select(Message).where(Message.conversation_id==cid))))>=4
        inbound('m4','Quiero hablar con un técnico'); assert run(queue.process_pending_once())
        row=client.get(f'/soporte/api/tickets/{tid}').json(); assert row['stage']==tickets.TRANSFER_STAGE and row['assigned'] is not None
        assert [m['body'] for m in row['messages'] if m['sender']=='Cliente']==['Hola','Hola','Quiero hablar con un técnico']
        previous=len(sent); inbound('m5','Mi serial es SN123'); assert run(queue.process_pending_once()); assert len(sent)==previous
        assert client.post('/soporte/api/logout').status_code==200
        assert client.post('/soporte/api/login',json={'username':'agent','password':'test-password-123'}).status_code==200
        assert len(client.get('/soporte/api/tickets').json())==1
        assert client.post(f'/soporte/api/tickets/{tid}/messages',json={'body':'Hola, soy el técnico'}).status_code==200
        assert run(queue.process_pending_once()); assert sent[-1]==('573001234567','Hola, soy el técnico')
        detail=client.get(f'/soporte/api/tickets/{tid}').json(); assert detail['messages'][-1]['delivery']=='Aceptado por Meta'
        assert client.patch(f'/soporte/api/tickets/{tid}',json={'stage':'Resuelto','values':{}}).status_code==422
        assert client.patch(f'/soporte/api/tickets/{tid}',json={'stage':'Resuelto','values':{'solicitud':'Prueba','solucion':'Resuelto'}}).status_code==200
        assert run(queue.process_pending_once()); assert sent[-1][1]['interactive']['type']=='flow'
        token=sent[-1][1]['interactive']['action']['parameters']['flow_token']
        inbound('m6','',interactive={'type':'nfm_reply','nfm_reply':{'response_json':json.dumps({'flow_token':token,'rating':'5','resolved':'yes','speed':'fast','comment':'Bien'})}})
        assert run(queue.process_pending_once()); assert client.post('/soporte/api/logout').status_code==200
        assert client.post('/soporte/api/login',json={'username':'boss','password':'test-password-123'}).status_code==200
        assert client.get('/soporte/api/surveys').json()[0]['rating']==5
        inbound('m7','Hola'); assert run(queue.process_pending_once()); assert sent[-1][0]=='573001234567'
        assert len(client.get('/soporte/api/tickets').json())==3
    Base.metadata.drop_all(engine)
