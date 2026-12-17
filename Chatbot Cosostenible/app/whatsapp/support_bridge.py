"""Adapter between the persistent chatbot and the existing ticket database.

Only one WhatsApp business number and one queue worker are supported in this MVP.
The ticket stage is the authority for who owns a WhatsApp conversation.
"""
import json
import re
import secrets
from datetime import timedelta, timezone
from uuid import uuid4
from sqlalchemy import select
from app.core.config import settings
from app.db.database import SessionLocal, utcnow
from app.db.models import Conversation, SupportCase, Message, ClientProfile, TechnicalIntake, WebhookEvent
from chisbot_tickets import main as tickets


def active(c, recipient):
    return c.execute("SELECT * FROM tickets WHERE wa_id=? AND channel='whatsapp' AND stage!='Resuelto'", (recipient,)).fetchone()


def sync_owner(phone, recipient):
    """Reconcile both DBs before processing; historical legacy cases remain human."""
    with tickets.db() as c:
        t = active(c, recipient)
        ever = c.execute("SELECT 1 FROM tickets WHERE wa_id=? AND channel='whatsapp' LIMIT 1", (recipient,)).fetchone()
        human = t is not None and t['stage'] != tickets.BOT_STAGE
    with SessionLocal() as db:
        conv = db.scalar(select(Conversation).where(Conversation.channel=='whatsapp', Conversation.client_id==f'{phone}:{recipient}'))
        if conv is None:
            conv=Conversation(id=str(uuid4()),channel='whatsapp',client_id=f'{phone}:{recipient}',state='human' if human else 'bot')
            db.add(conv); db.flush()
        if human:
            conv.state='human'
        elif ever and t is None:
            conv.state='bot'
            for case in db.scalars(select(SupportCase).where(SupportCase.conversation_id==conv.id,SupportCase.state.in_(['open','in_progress']))):
                case.state='closed'
        # An old chatbot case with no ticket yet keeps its existing human state.
        if human and not db.scalar(select(SupportCase).where(SupportCase.conversation_id==conv.id,SupportCase.state.in_(['open','in_progress']))):
            db.add(SupportCase(conversation_id=conv.id,state='open',reason='Atención humana desde Soporte',summary=''))
        db.commit(); return conv.id


def _stamp(dt):
    return dt.replace(tzinfo=timezone.utc).isoformat(timespec='microseconds')


def project(phone, recipient, event_id, result):
    """Idempotent projection of a processed inbound turn. No real send here."""
    conv_id=result.get('conversacion_id')
    if not conv_id: return
    with SessionLocal() as db:
        profile=db.get(ClientProfile,conv_id)
        tech=db.get(TechnicalIntake,conv_id)
        data=json.loads(tech.payload) if tech else {}
        fields={'cliente':(profile.name or profile.company) if profile else '', 'empresa':profile.company if profile else '', 'serial':profile.serial if profile else '', 'solicitud':profile.initial_query if profile else '', 'marca':str(data.get('marca') or ''), 'referencia':' '.join(str(data.get(k) or '') for k in ('serie','potencia')).strip()}
        inbound=db.scalar(select(Message).where(Message.external_id==event_id))
        reply=db.scalar(select(Message).where(Message.external_id==f'reply:{event_id}'))
        previous_solution=db.scalar(select(Message).where(Message.conversation_id==conv_id,Message.role=='assistant',Message.id<(inbound.id if inbound else 0)).order_by(Message.id.desc()).limit(1))
        # Legacy cases may predate the ticket platform. Include their conversation on first import.
        history=list(db.scalars(select(Message).where(Message.conversation_id==conv_id,Message.role.in_(['user','assistant','operator'])).order_by(Message.id)))
    human=result.get('estado')=='human' or result.get('requiere_escalamiento')
    with tickets.db(True) as c:
        t=active(c,recipient)
        # A crash/retry after closure must not open a duplicate ticket.
        existing=c.execute('SELECT ticket_id FROM messages WHERE external_id=?',(event_id,)).fetchone()
        if existing and (not t or existing['ticket_id']!=t['id']): return
        if not t:
            uid=tickets.assign(c) if human else None
            stage=tickets.TRANSFER_STAGE if human else tickets.BOT_STAGE
            stamp=tickets.now()
            tid=c.execute('INSERT INTO tickets(assigned,stage,created,updated,channel,wa_id,telefono,external_key) VALUES(?,?,?,?,?,?,?,?)',(uid,stage,stamp,stamp,'whatsapp',recipient,'+'+recipient,'chat:'+event_id)).lastrowid
            tickets.log(c,tid,None,'Creado por chatbot',conv_id)
            if human: tickets.log(c,tid,None,'Transferido por chatbot',str(uid or 'En cola'))
            # Import only historical messages not already recorded in any prior ticket.
            prior=c.execute("SELECT 1 FROM tickets WHERE wa_id=? AND id<>? LIMIT 1",(recipient,tid)).fetchone()
            for m in ([] if prior else history):
                if m.id in {getattr(inbound,'id',None),getattr(reply,'id',None)}: continue
                key=m.external_id or f'conversation:{conv_id}:{m.id}'
                c.execute('INSERT OR IGNORE INTO messages(ticket_id,sender,body,created,delivery,external_id) VALUES(?,?,?,?,?,?)',(tid,{'user':'Cliente','assistant':'Chisbot','operator':'Agente'}[m.role],m.content,_stamp(m.created_at),'Histórico',key))
            t=c.execute('SELECT * FROM tickets WHERE id=?',(tid,)).fetchone()
        tid=t['id']
        if human and t['stage']==tickets.BOT_STAGE:
            uid=tickets.assign(c)
            c.execute('UPDATE tickets SET stage=?,assigned=? WHERE id=?',(tickets.TRANSFER_STAGE,uid,tid))
            tickets.log(c,tid,None,'Transferido por chatbot',str(uid or 'En cola'))
        # Never overwrite a technician's edits. Bot-managed tickets can track the latest intake.
        for key,value in fields.items():
            if value and (not t[key] or t['stage']==tickets.BOT_STAGE):
                c.execute(f'UPDATE tickets SET {key}=? WHERE id=?',(str(value)[:10000],tid))
        if inbound:
            c.execute('INSERT OR IGNORE INTO messages(ticket_id,sender,body,created,delivery,external_id) VALUES(?,?,?,?,?,?)',(tid,'Cliente',inbound.content,_stamp(inbound.created_at),'Recibido',event_id))
        if result.get('enviar_respuesta') and reply:
            c.execute('INSERT OR IGNORE INTO messages(ticket_id,sender,body,created,delivery,external_id) VALUES(?,?,?,?,?,?)',(tid,'Chisbot',result['respuesta'],_stamp(reply.created_at),'En cola','reply:'+event_id))
        if result.get('resuelto_por_bot') and t['stage']==tickets.BOT_STAGE and not human:
            stamp=tickets.now()
            solution=previous_solution.content if previous_solution else 'Cliente confirmó la solución.'
            c.execute("UPDATE tickets SET stage='Resuelto',closed=?,solucion=?,solicitud=COALESCE(NULLIF(solicitud,''),?) WHERE id=?",(stamp,solution[:10000],inbound.content if inbound else 'Consulta por WhatsApp',tid))
            c.execute('INSERT OR IGNORE INTO surveys(ticket_id,agent_id,token,requested,source) VALUES(?,?,?,?,?)',(tid,None,secrets.token_urlsafe(24),stamp,'whatsapp'))
            tickets.log(c,tid,None,'Resuelto por chatbot','Confirmación explícita del cliente')
        c.execute('UPDATE tickets SET updated=? WHERE id=?',(tickets.now(),tid))


def pump_outbox():
    """Move operator messages to durable chatbot queue with deterministic IDs."""
    with tickets.db() as c:
        rows=[dict(r) for r in c.execute("SELECT m.*,t.wa_id FROM messages m JOIN tickets t ON t.id=m.ticket_id WHERE m.delivery='En cola' AND m.external_id LIKE 'support:%' ORDER BY m.id")]
    for row in rows:
        phone=settings.WHATSAPP_PHONE_NUMBER_ID
        if not phone or not settings.WHATSAPP_TOKEN: continue
        conv_id=sync_owner(phone,row['wa_id'])
        with SessionLocal() as db:
            if not db.get(WebhookEvent,row['external_id']):
                db.add(WebhookEvent(id=row['external_id'],kind='operator',phone_number_id=phone,client_id=row['wa_id'],text=row['body'],reply_text=row['body'],conversation_id=conv_id,status='pending'))
                db.add(Message(conversation_id=conv_id,role='operator',content=row['body'],external_id=row['external_id']))
                db.commit()
        update_delivery(row['external_id'])
    # Optional Flow, sent once per closed case within the customer service window.
    if settings.WHATSAPP_FLOW_ID and settings.WHATSAPP_PHONE_NUMBER_ID:
        with tickets.db() as c:
            surveys=[dict(r) for r in c.execute("SELECT s.*,t.wa_id FROM surveys s JOIN tickets t ON t.id=s.ticket_id WHERE t.channel='whatsapp' AND s.answered IS NULL AND s.delivery IN ('Pendiente','En cola') ORDER BY s.id")]
        for survey in surveys:
            event_id='survey:'+survey['token']
            with SessionLocal() as db:
                e=db.get(WebhookEvent,event_id)
                if e is None:
                    if not window_open(settings.WHATSAPP_PHONE_NUMBER_ID,survey['wa_id']):
                        with tickets.db(True) as c: c.execute("UPDATE surveys SET delivery='Fuera de ventana de 24 h' WHERE id=?",(survey['id'],))
                        continue
                    db.add(WebhookEvent(id=event_id,kind='survey',phone_number_id=settings.WHATSAPP_PHONE_NUMBER_ID,client_id=survey['wa_id'],text=survey['token'],reply_text=survey['token'],status='pending'))
                    db.commit()
            update_delivery(event_id)
    # Repair a status projection after a restart without resending anything.
    with tickets.db() as c:
        keys=[r['external_id'] for r in c.execute("SELECT external_id FROM messages WHERE delivery='En cola' AND external_id LIKE 'reply:%'")]
    for key in keys: update_delivery(key[6:])


def update_delivery(event_id):
    with SessionLocal() as db:
        e=db.get(WebhookEvent,event_id)
        if not e: return
        key=e.id if e.kind=='operator' else 'reply:'+e.id
        kind=e.kind
        status={'done':'Aceptado por Meta' if e.outbound_id else 'No enviado','failed':'Rechazado / error','uncertain':'Envío no confirmado','retry':'En cola','pending':'En cola','processing':'En cola','sending':'En cola'}.get(e.status,'En cola')
        accepted=bool(e.outbound_id and e.status=='done')
    with tickets.db(True) as c:
        if kind=='survey':
            c.execute('UPDATE surveys SET delivery=? WHERE token=?',(status,event_id[7:]))
            return
        row=c.execute('SELECT ticket_id FROM messages WHERE external_id=?',(key,)).fetchone()
        if row:
            c.execute('UPDATE messages SET delivery=? WHERE external_id=?',(status,key))
            if accepted: c.execute('UPDATE tickets SET first_reply=COALESCE(first_reply,?) WHERE id=?',(tickets.now(),row['ticket_id']))


def bot_reply_allowed(recipient, result):
    if result.get('estado')=='human' or result.get('requiere_escalamiento'):
        return True # the one handoff acknowledgement
    with tickets.db() as c:
        row=active(c,recipient)
        return row is None or row['stage']==tickets.BOT_STAGE


def window_open(phone,recipient):
    with SessionLocal() as db:
        latest=db.scalar(select(WebhookEvent.created_at).where(WebhookEvent.phone_number_id==phone,WebhookEvent.client_id==recipient,WebhookEvent.kind=='inbound').order_by(WebhookEvent.created_at.desc()).limit(1))
        return bool(latest and utcnow()-latest<timedelta(hours=24))


def process_survey(recipient, raw):
    try:
        data=json.loads(raw)
        if not isinstance(data,dict): return False
        token=data.get('flow_token')
        if not isinstance(token,str): return False
        rating=int(data['rating'])
        resolved={'yes':'Sí','partial':'Parcialmente','no':'No'}.get(data['resolved'],data['resolved'])
        speed={'fast':'Rápido','normal':'Aceptable','slow':'Demorado'}.get(data['speed'],data['speed'])
        tickets.record_survey(token,rating,resolved,speed,str(data.get('comment','')),source='whatsapp',wa_id=recipient)
        return True
    except (ValueError,TypeError,KeyError): return False


def apply_meta_status(outbound_id,status):
    if status not in {'sent','delivered','read','failed'}: return
    with SessionLocal() as db:
        e=db.scalar(select(WebhookEvent).where(WebhookEvent.outbound_id==outbound_id))
        key=(e.id if e.kind=='operator' else 'reply:'+e.id) if e else outbound_id
        survey_token=e.id[7:] if e and e.kind=='survey' else None
    label={'sent':'Enviado','delivered':'Entregado','read':'Leído','failed':'Falló entrega'}[status]
    rank={'Aceptado por Meta':0,'Enviado':1,'Entregado':2,'Leído':3,'Falló entrega':4}
    with tickets.db(True) as c:
        if survey_token:
            row=c.execute('SELECT delivery FROM surveys WHERE token=?',(survey_token,)).fetchone()
            if row and rank.get(label,0)>=rank.get(row['delivery'],0): c.execute('UPDATE surveys SET delivery=? WHERE token=?',(label,survey_token))
        else:
            row=c.execute('SELECT delivery FROM messages WHERE external_id=?',(key,)).fetchone()
            if row and rank.get(label,0)>=rank.get(row['delivery'],0): c.execute('UPDATE messages SET delivery=? WHERE external_id=?',(label,key))
