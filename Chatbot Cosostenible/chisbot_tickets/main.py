import os, sqlite3, secrets, hashlib, hmac, json, io, re
from urllib.request import Request as UrlRequest, urlopen
from urllib.error import HTTPError
from contextlib import contextmanager, asynccontextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, Depends, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

load_dotenv(Path(__file__).resolve().parents[1]/'.env',override=False)
DB = Path(os.getenv('CHISBOT_TICKET_DB', 'data/tickets_v1.db'))
BOT_STAGE = 'Creado por chatbot'
TRANSFER_STAGE = 'Transferido por chatbot'
STAGES = ['En espera','En proceso','Escalado','Garantía o reparación','Resuelto',BOT_STAGE,TRANSFER_STAGE]
EQUIPMENT_TYPES = ['Inversor','Batería','Controlador','Micro-Inversor','Accesorio']
SUPPORT_TYPES = ['Asesoramiento','Validación de instalación','Configuración','Pruebas en laboratorio','Actualización','Tarea designada','Plataforma']
CATALOG = [{'marca': 'Sin identificar', 'tipo_equipo': 'Controlador', 'referencia': 'Controlador 10A Verde'}, {'marca': 'Sin identificar', 'tipo_equipo': 'Controlador', 'referencia': 'Controlador 20A Verde'}, {'marca': 'Sin identificar', 'tipo_equipo': 'Controlador', 'referencia': 'Controlador 30A Verde'}, {'marca': 'Sin identificar', 'tipo_equipo': 'Controlador', 'referencia': 'Controlador 40A Verde'}, {'marca': 'Sin identificar', 'tipo_equipo': 'Controlador', 'referencia': 'Controlador 60A Verde'}, {'marca': 'Sin identificar', 'tipo_equipo': 'Controlador', 'referencia': 'Controlador 10A Naranja'}, {'marca': 'Sin identificar', 'tipo_equipo': 'Controlador', 'referencia': 'Controlador 20A Naranja'}, {'marca': 'Sin identificar', 'tipo_equipo': 'Controlador', 'referencia': 'Controlador 30A Naranja'}, {'marca': 'Sin identificar', 'tipo_equipo': 'Controlador', 'referencia': 'Controlador 40A Naranja'}, {'marca': 'SRNE', 'tipo_equipo': 'Batería', 'referencia': 'SRNE Bateria rack 100A-51.2V'}, {'marca': 'SRNE', 'tipo_equipo': 'Batería', 'referencia': 'SRNE Batería 51.2 205Ah Modular'}, {'marca': 'SRNE', 'tipo_equipo': 'Batería', 'referencia': 'SRNE Batería 51.2V 100Ah modular'}, {'marca': 'SRNE', 'tipo_equipo': 'Batería', 'referencia': 'SRNE Batería 51.2V 314Ah modular'}, {'marca': 'SRNE', 'tipo_equipo': 'Batería', 'referencia': 'SRNE Batería 51.2V 200Ah modular'}, {'marca': 'SRNE', 'tipo_equipo': 'Inversor', 'referencia': 'SRNE Inversor cargador 3000W Mppt60A'}, {'marca': 'SRNE', 'tipo_equipo': 'Inversor', 'referencia': 'SRNE Inversor cargador 3000W Mppt80A'}, {'marca': 'SRNE', 'tipo_equipo': 'Inversor', 'referencia': 'SRNE Inversor cargador 3500W HF'}, {'marca': 'SRNE', 'tipo_equipo': 'Inversor', 'referencia': 'SRNE Inversor cargador 5000W  HYP'}, {'marca': 'SRNE', 'tipo_equipo': 'Inversor', 'referencia': 'SRNE Inversor cargador 6500W ASP'}, {'marca': 'SRNE', 'tipo_equipo': 'Inversor', 'referencia': 'SRNE Inversor cargador 10000W ASP'}, {'marca': 'SRNE', 'tipo_equipo': 'Inversor', 'referencia': 'SRNE Inversor hibrido 6000W'}, {'marca': 'SRNE', 'tipo_equipo': 'Inversor', 'referencia': 'SRNE Inversor hibrido 8800W'}, {'marca': 'SRNE', 'tipo_equipo': 'Inversor', 'referencia': 'SRNE Inversor hibrido 10000W'}, {'marca': 'SRNE', 'tipo_equipo': 'Inversor', 'referencia': 'SRNE Inversor hibrido 12000W'}, {'marca': 'SRNE', 'tipo_equipo': 'Inversor', 'referencia': 'SRNE Inversor hibrido 18000W'}, {'marca': 'SRNE', 'tipo_equipo': 'Controlador', 'referencia': 'SRNE Controlador SHINNER 20A'}, {'marca': 'SRNE', 'tipo_equipo': 'Controlador', 'referencia': 'SRNE Controlador SHINNER 30A'}, {'marca': 'SRNE', 'tipo_equipo': 'Controlador', 'referencia': 'SRNE Controlador SHINNER 40A'}, {'marca': 'SRNE', 'tipo_equipo': 'Controlador', 'referencia': 'SRNE Controlador ML 20A'}, {'marca': 'SRNE', 'tipo_equipo': 'Controlador', 'referencia': 'SRNE Controlador ML 30A'}, {'marca': 'SRNE', 'tipo_equipo': 'Controlador', 'referencia': 'SRNE Controlador ML 40A'}, {'marca': 'SRNE', 'tipo_equipo': 'Controlador', 'referencia': 'SRNE Controlador ML 60A'}, {'marca': 'SRNE', 'tipo_equipo': 'Controlador', 'referencia': 'SRNE Controlador MF 60A'}, {'marca': 'SRNE', 'tipo_equipo': 'Accesorio', 'referencia': 'SRNE ACCESORIO (WIFI, CT)'}, {'marca': 'GREENPOINT', 'tipo_equipo': 'Inversor', 'referencia': 'GREENPOINT 6000W 48V LF'}, {'marca': 'GREENPOINT', 'tipo_equipo': 'Inversor', 'referencia': 'GREENPOINT 2000W 24V LF'}, {'marca': 'GREENPOINT', 'tipo_equipo': 'Inversor', 'referencia': 'GREENPOINT Inversor cargador 1200W 12V'}, {'marca': 'GREENPOINT', 'tipo_equipo': 'Inversor', 'referencia': 'GREENPOINT Inversor cargador 1200W 24V'}, {'marca': 'GREENPOINT', 'tipo_equipo': 'Inversor', 'referencia': 'GREENPOINT Inversor cargador 1600W 12V'}, {'marca': 'GREENPOINT', 'tipo_equipo': 'Inversor', 'referencia': 'GREENPOINT Inversor cargador 1600W 24V'}, {'marca': 'GREENPOINT', 'tipo_equipo': 'Inversor', 'referencia': 'GREENPOINT Inversor cargador 2400W 24V'}, {'marca': 'GREENPOINT', 'tipo_equipo': 'Inversor', 'referencia': 'GREENPOINT Inversor cargador 2400W 12V'}, {'marca': 'GREENPOINT', 'tipo_equipo': 'Batería', 'referencia': 'GREENPOINT Bateria GEL 12V  100AH'}, {'marca': 'GREENPOINT', 'tipo_equipo': 'Batería', 'referencia': 'GREENPOINT Bateria Monoblock 25.6V  150AH'}, {'marca': 'GREENPOINT', 'tipo_equipo': 'Batería', 'referencia': 'GREENPOINT Bateria Monoblock 12.6V  100AH'}, {'marca': 'GREENPOINT', 'tipo_equipo': 'Batería', 'referencia': 'GREENPOINT Bateria tipo Rack 100AH (GP-5120-RT Modelo Nuevo)'}, {'marca': 'GREENPOINT', 'tipo_equipo': 'Batería', 'referencia': 'GREENPOINT Bateria tipo Rack 100AH (Modelo antiguo)'}, {'marca': 'GREENPOINT', 'tipo_equipo': 'Batería', 'referencia': 'GREENPOINT Bateria tipo Rack 100AH (ESS-KS7-16100)'}, {'marca': 'GREENPOINT', 'tipo_equipo': 'Batería', 'referencia': 'GREENPOINT Bateria tipo Rack 200AH (ESS-KS7-16200)'}, {'marca': 'GREENPOINT', 'tipo_equipo': 'Batería', 'referencia': 'GREENPOINT Bateria Modular 100AH (ES-BOX12)'}, {'marca': 'GREENPOINT', 'tipo_equipo': 'Batería', 'referencia': 'GREENPOINT Bateria Modular 200AH (ES-BOX12 PLUS)'}, {'marca': 'GREENPOINT', 'tipo_equipo': 'Batería', 'referencia': 'GREENPOINT Bateria Modular 314AH (ES-BOX12 PLUS)'}, {'marca': 'SOLAX', 'tipo_equipo': 'Inversor', 'referencia': 'SOLAX X1 Mini 3300W'}, {'marca': 'SOLAX', 'tipo_equipo': 'Inversor', 'referencia': 'SOLAX X1 BOOST 5000W'}, {'marca': 'SOLAX', 'tipo_equipo': 'Inversor', 'referencia': 'SOLAX X1 BOOST 6000W'}, {'marca': 'SOLAX', 'tipo_equipo': 'Inversor', 'referencia': 'SOLAX X1 SMART 8000W'}, {'marca': 'SOLAX', 'tipo_equipo': 'Inversor', 'referencia': 'SOLAX X1 SMART 10000W'}, {'marca': 'SOLAX', 'tipo_equipo': 'Inversor', 'referencia': 'SOLAX X3 MIC 6000W'}, {'marca': 'SOLAX', 'tipo_equipo': 'Inversor', 'referencia': 'SOLAX X3 MIC 8000W'}, {'marca': 'SOLAX', 'tipo_equipo': 'Inversor', 'referencia': 'SOLAX X3 PRO 10000W'}, {'marca': 'SOLAX', 'tipo_equipo': 'Inversor', 'referencia': 'SOLAX X3 PRO 15000W'}, {'marca': 'SOLAX', 'tipo_equipo': 'Inversor', 'referencia': 'SOLAX X3 MGA 20000W'}, {'marca': 'SOLAX', 'tipo_equipo': 'Inversor', 'referencia': 'SOLAX X3 MGA 25000W'}, {'marca': 'SOLAX', 'tipo_equipo': 'Inversor', 'referencia': 'SOLAX X3 MGA 30000W'}, {'marca': 'SOLAX', 'tipo_equipo': 'Inversor', 'referencia': 'SOLAX X3 MGA 35000W'}, {'marca': 'SOLAX', 'tipo_equipo': 'Inversor', 'referencia': 'SOLAX X3 FOTH LV 50000W'}, {'marca': 'SOLAX', 'tipo_equipo': 'Inversor', 'referencia': 'SOLAX X3 FOTH LV 60000W'}, {'marca': 'SOLAX', 'tipo_equipo': 'Inversor', 'referencia': 'SOLAX X3 FOTH LV 70000W'}, {'marca': 'SOLAX', 'tipo_equipo': 'Inversor', 'referencia': 'SOLAX X3 FOTH LV 100000W'}, {'marca': 'SOLAX', 'tipo_equipo': 'Micro-Inversor', 'referencia': 'SOLAX MICROINVERSOR 2000W'}, {'marca': 'SOLAX', 'tipo_equipo': 'Micro-Inversor', 'referencia': 'SOLAX MICROINVERSOR 2200W'}, {'marca': 'SOLAX', 'tipo_equipo': 'Accesorio', 'referencia': 'SOLAX DATAHUB'}, {'marca': 'SOLAX', 'tipo_equipo': 'Accesorio', 'referencia': 'SOLAX ACCESORIO (METER, CT, BRIDGE WIFI)'}, {'marca': 'SAJ', 'tipo_equipo': 'Inversor', 'referencia': 'SAJ S3-R6 - 5000W'}, {'marca': 'SAJ', 'tipo_equipo': 'Inversor', 'referencia': 'SAJ S3-R6 - 6000W'}, {'marca': 'SAJ', 'tipo_equipo': 'Inversor', 'referencia': 'SAJ S3-R6 - 8000W'}, {'marca': 'SAJ', 'tipo_equipo': 'Inversor', 'referencia': 'SAJ S3-R6 - 10000W'}, {'marca': 'SAJ', 'tipo_equipo': 'Inversor', 'referencia': 'SAJ T2-R6 - 6000W'}, {'marca': 'SAJ', 'tipo_equipo': 'Inversor', 'referencia': 'SAJ T2-R6 - 8000W'}, {'marca': 'SAJ', 'tipo_equipo': 'Inversor', 'referencia': 'SAJ T2-R6 - 10000W'}, {'marca': 'SAJ', 'tipo_equipo': 'Inversor', 'referencia': 'SAJ T2-R6 - 15000W'}, {'marca': 'SAJ', 'tipo_equipo': 'Inversor', 'referencia': 'SAJ T2-R6 - 20000W'}, {'marca': 'SAJ', 'tipo_equipo': 'Inversor', 'referencia': 'SAJ T2-R6 - 25000W'}, {'marca': 'SAJ', 'tipo_equipo': 'Inversor', 'referencia': 'SAJ T2-R6 - 30000W'}, {'marca': 'SAJ', 'tipo_equipo': 'Inversor', 'referencia': 'SAJ T6-C6 - 50000W'}, {'marca': 'SAJ', 'tipo_equipo': 'Inversor', 'referencia': 'SAJ T6-C6 - 75000W'}, {'marca': 'BELTTT', 'tipo_equipo': 'Inversor', 'referencia': 'BELTTT ONDA PURA INVERSOR'}, {'marca': 'BELTTT', 'tipo_equipo': 'Inversor', 'referencia': 'BELTTT INVERSOR CARGADOR'}, {'marca': 'SAJ', 'tipo_equipo': 'Accesorio', 'referencia': 'SAJ ACCESORIO (METER, CT, WIFI)'}, {'marca': 'SRNE', 'tipo_equipo': '', 'referencia': 'SRNE (Plataforma)'}, {'marca': 'GOODWE', 'tipo_equipo': 'Inversor', 'referencia': 'GOODWE DNS 5000W - 6000W'}, {'marca': 'GOODWE', 'tipo_equipo': 'Inversor', 'referencia': 'GOODWE MS 8500W - 10000W'}, {'marca': 'GOODWE', 'tipo_equipo': 'Inversor', 'referencia': 'GOODWE SDT 17000W - 23000W'}, {'marca': 'GOODWE', 'tipo_equipo': 'Inversor', 'referencia': 'GOODWE SMT 37500W'}, {'marca': 'GOODWE', 'tipo_equipo': 'Inversor', 'referencia': 'GOODWE GT 50000W - 75000W'}, {'marca': 'GOODWE', 'tipo_equipo': 'Accesorio', 'referencia': 'GOODWE ACCESORIO (METER, CT, WIFI)'}, {'marca': 'TSUN', 'tipo_equipo': 'Micro-Inversor', 'referencia': 'TSUN MICROINVERSOR 2250W'}, {'marca': 'TSUN', 'tipo_equipo': 'Micro-Inversor', 'referencia': 'TSUN MICROINVERSOR 3000W'}, {'marca': 'TSUN', 'tipo_equipo': 'Accesorio', 'referencia': 'DTU TSUN'}]
BY_REF = {r['referencia']:r for r in CATALOG}
BRANDS = sorted({r['marca'] for r in CATALOG})
FIELDS = ['cliente','telefono','empresa','marca','referencia','serial','tipo','solicitud','solucion','observaciones','fabrica','motivo_escalado','tipo_ingreso','motivo_ingreso','numero_ingreso','motivo_espera','tipo_equipo']

def now(): return datetime.now(timezone.utc).isoformat(timespec='seconds')
@contextmanager
def db(write=False):
    DB.parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(DB,timeout=15); c.row_factory=sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    try:
        if write: c.execute('BEGIN IMMEDIATE')
        yield c
        c.commit()
    except BaseException:
        c.rollback(); raise
    finally: c.close()

def init():
    with db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, name TEXT NOT NULL, password TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('supervisor','agent')), availability TEXT NOT NULL DEFAULT 'Disponible', capacity INTEGER NOT NULL DEFAULT 10, last_assigned TEXT NOT NULL DEFAULT '');
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), expires TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS tickets(id INTEGER PRIMARY KEY, assigned INTEGER REFERENCES users(id), stage TEXT NOT NULL DEFAULT 'En espera', created TEXT NOT NULL, updated TEXT NOT NULL, closed TEXT, first_reply TEXT, channel TEXT NOT NULL DEFAULT 'demo', wa_id TEXT NOT NULL DEFAULT '', external_key TEXT UNIQUE, cliente TEXT DEFAULT '', telefono TEXT DEFAULT '', empresa TEXT DEFAULT '', marca TEXT DEFAULT '', referencia TEXT DEFAULT '', serial TEXT DEFAULT '', tipo TEXT DEFAULT '', solicitud TEXT DEFAULT '', solucion TEXT DEFAULT '', observaciones TEXT DEFAULT '', fabrica TEXT DEFAULT '', motivo_escalado TEXT DEFAULT '', tipo_ingreso TEXT DEFAULT '', motivo_ingreso TEXT DEFAULT '', numero_ingreso TEXT DEFAULT '', motivo_espera TEXT DEFAULT '');
        CREATE UNIQUE INDEX IF NOT EXISTS live_wa_ticket ON tickets(wa_id) WHERE wa_id <> '' AND stage <> 'Resuelto';
        CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, ticket_id INTEGER NOT NULL REFERENCES tickets(id), sender TEXT NOT NULL, body TEXT NOT NULL, created TEXT NOT NULL, delivery TEXT NOT NULL, external_id TEXT UNIQUE);
        CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, ticket_id INTEGER NOT NULL REFERENCES tickets(id), actor INTEGER REFERENCES users(id), event TEXT NOT NULL, detail TEXT NOT NULL, created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS help(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), ticket_id INTEGER REFERENCES tickets(id), kind TEXT NOT NULL, reason TEXT NOT NULL, created TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Pendiente', resolution TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS surveys(id INTEGER PRIMARY KEY, ticket_id INTEGER UNIQUE NOT NULL REFERENCES tickets(id), agent_id INTEGER REFERENCES users(id), token TEXT UNIQUE NOT NULL, requested TEXT NOT NULL, answered TEXT, rating INTEGER CHECK(rating BETWEEN 1 AND 5), resolved TEXT, speed TEXT, comment TEXT, source TEXT NOT NULL);
        ''')
        if 'delivery' not in {r['name'] for r in c.execute('PRAGMA table_info(surveys)')}:
            c.execute("ALTER TABLE surveys ADD COLUMN delivery TEXT NOT NULL DEFAULT 'Pendiente'")
        if 'tipo_equipo' not in {r['name'] for r in c.execute('PRAGMA table_info(tickets)')}:
            c.execute("ALTER TABLE tickets ADD COLUMN tipo_equipo TEXT NOT NULL DEFAULT ''")
        # Backfill exact catalog matches only; leave historic labels untouched.
        for r in CATALOG:
            if r['tipo_equipo']:
                c.execute("UPDATE tickets SET tipo_equipo=? WHERE referencia=? AND tipo_equipo=''",(r['tipo_equipo'],r['referencia']))

def password_hash(password, salt=None):
    salt=salt or secrets.token_hex(16)
    return salt+':'+hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),600000).hex()
def verify(password, stored): return hmac.compare_digest(password_hash(password,stored.split(':')[0]),stored)
def create_user(username,name,password,role):
    if role not in ('supervisor','agent') or len(password)<10: raise ValueError('Rol inválido o contraseña menor a 10 caracteres')
    with db(True) as c: c.execute('INSERT INTO users(username,name,password,role) VALUES(?,?,?,?)',(username,name,password_hash(password),role))
def log(c,tid,actor,event,detail=''):
    c.execute('INSERT INTO history(ticket_id,actor,event,detail,created) VALUES(?,?,?,?,?)',(tid,actor,event,detail,now()))
def assign(c):
    # Atomic assignment under BEGIN IMMEDIATE; count every unresolved case equally.
    for r in c.execute("""SELECT u.id,u.capacity,COUNT(t.id) load FROM users u LEFT JOIN tickets t ON t.assigned=u.id AND t.stage NOT IN ('Resuelto','Creado por chatbot') WHERE u.role='agent' AND u.availability='Disponible' GROUP BY u.id HAVING COUNT(t.id)<u.capacity ORDER BY load,u.last_assigned,u.id LIMIT 1"""):
        c.execute('UPDATE users SET last_assigned=? WHERE id=?',(now(),r['id'])); return r['id']
    return None

def drain(c):
    for row in c.execute("SELECT id FROM tickets WHERE assigned IS NULL AND stage NOT IN ('Resuelto','Creado por chatbot') ORDER BY created,id").fetchall():
        uid=assign(c)
        if uid is None: break
        c.execute('UPDATE tickets SET assigned=?,updated=? WHERE id=?',(uid,now(),row['id'])); log(c,row['id'],None,'Asignación automática',str(uid))

def escalate_case(data, conversation=None, *, channel='whatsapp', wa_id='', external_key=None):
    """Integration hook: call only after chatbot handoff; return existing active ticket if any."""
    if channel=='whatsapp' and not wa_id: raise ValueError('wa_id obligatorio')
    with db(True) as c:
        existing=None
        if external_key: existing=c.execute('SELECT id FROM tickets WHERE external_key=?',(external_key,)).fetchone()
        if not existing and wa_id: existing=c.execute("SELECT id FROM tickets WHERE wa_id=? AND stage!='Resuelto'",(wa_id,)).fetchone()
        if existing: return existing['id']
        data=dict(data)
        if data.get('referencia') in BY_REF:
            item=BY_REF[data['referencia']]; data.update(marca=item['marca'],tipo_equipo=item['tipo_equipo'])
        values=[str(data.get(k) or '')[:10000] for k in FIELDS]
        uid=assign(c); t=now()
        cur=c.execute(f"INSERT INTO tickets(assigned,created,updated,channel,wa_id,external_key,{','.join(FIELDS)}) VALUES({','.join('?' for _ in range(6+len(FIELDS)))})",[uid,t,t,channel,wa_id,external_key]+values)
        tid=cur.lastrowid; log(c,tid,None,'Creación'); log(c,tid,None,'Asignación automática',str(uid or 'En cola'))
        for m in conversation or []:
            c.execute('INSERT INTO messages(ticket_id,sender,body,created,delivery) VALUES(?,?,?,?,?)',(tid,str(m['sender']),str(m['body']),t,'Histórico'))
        return tid

def receive_message(wa_id,body,external_id):
    """Call from verified WhatsApp webhook before AI. True means human routing owns message."""
    if not wa_id or not external_id: raise ValueError('Identificadores obligatorios')
    with db(True) as c:
        duplicate=c.execute('SELECT id FROM messages WHERE external_id=?',(external_id,)).fetchone()
        if duplicate: return True
        r=c.execute("SELECT id FROM tickets WHERE wa_id=? AND stage!='Resuelto'",(wa_id,)).fetchone()
        if not r: return False
        c.execute('INSERT INTO messages(ticket_id,sender,body,created,delivery,external_id) VALUES(?,?,?,?,?,?)',(r['id'],'Cliente',body,now(),'Recibido',external_id))
        c.execute('UPDATE tickets SET updated=? WHERE id=?',(now(),r['id'])); return True

def record_survey(token,rating,resolved,speed,comment='',source='whatsapp',wa_id=None):
    """Call from verified Flow response. Match original wa_id for real responses."""
    if rating not in range(1,6) or resolved not in ('Sí','Parcialmente','No') or speed not in ('Rápido','Aceptable','Demorado'): raise ValueError('Respuesta inválida')
    with db(True) as c:
        r=c.execute('SELECT s.*,t.wa_id,t.channel FROM surveys s JOIN tickets t ON t.id=s.ticket_id WHERE token=?',(token,)).fetchone()
        if not r or (r['channel']=='whatsapp' and (source!='whatsapp' or not wa_id or wa_id!=r['wa_id'])) or (r['channel']=='demo' and source!='demo'): raise ValueError('Encuesta no encontrada')
        if r['answered']: return False
        c.execute('UPDATE surveys SET answered=?,rating=?,resolved=?,speed=?,comment=? WHERE id=?',(now(),rating,resolved,speed,comment[:4000],r['id'])); return True

@asynccontextmanager
async def lifespan(app):
    init(); yield
app=FastAPI(title='Soporte',lifespan=lifespan)
@app.middleware('http')
async def protection(request:Request, call_next):
    if request.method not in ('GET','HEAD','OPTIONS') and request.headers.get('x-chisbot')!='1':
        return Response('Solicitud no autorizada',status_code=403)
    response=await call_next(request); response.headers['Cache-Control']='no-store'; response.headers['X-Content-Type-Options']='nosniff'; response.headers['X-Frame-Options']='DENY'; return response

def current(request:Request):
    token=request.cookies.get('chisbot_session','')
    with db() as c:
        r=c.execute('SELECT u.* FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.token=? AND s.expires>?',(hashlib.sha256(token.encode()).hexdigest(),now())).fetchone()
    if not r: raise HTTPException(401,'Inicia sesión')
    return dict(r)
def supervisor(u=Depends(current)):
    if u['role']!='supervisor': raise HTTPException(403,'Solo supervisor')
    return u

def access(c,tid,u):
    r=c.execute('SELECT t.*,u.name agente FROM tickets t LEFT JOIN users u ON u.id=t.assigned WHERE t.id=?',(tid,)).fetchone()
    if not r or (u['role']!='supervisor' and r['assigned']!=u['id']): raise HTTPException(404,'Ticket no disponible')
    return dict(r)

def list_rows(c,u,q='',stage='',agent='',start='',end='',brand='',equipment='',support='',reference=''):
    conditions=[]; params=[]
    if u['role']!='supervisor': conditions.append('t.assigned=?'); params.append(u['id'])
    for col,val in [('t.stage',stage),('t.assigned',agent),('t.marca',brand),('t.tipo_equipo',equipment),('t.tipo',support),('t.referencia',reference)]:
        if val: conditions.append(col+'=?'); params.append(val)
    if start: conditions.append('substr(t.created,1,10)>=?'); params.append(start)
    if end: conditions.append('substr(t.created,1,10)<=?'); params.append(end)
    if q:
        cols=['CAST(t.id AS TEXT)','t.cliente','t.telefono','t.empresa','t.marca','t.referencia','t.serial','t.tipo_equipo','t.tipo','t.solicitud','t.solucion']
        conditions.append('('+' OR '.join(x+' LIKE ?' for x in cols)+')'); params.extend(['%'+q+'%']*len(cols))
    sql='SELECT t.*,u.name agente,s.rating,s.resolved survey_resolved FROM tickets t LEFT JOIN users u ON u.id=t.assigned LEFT JOIN surveys s ON s.ticket_id=t.id'
    if conditions: sql+=' WHERE '+' AND '.join(conditions)
    return [dict(x) for x in c.execute(sql+' ORDER BY t.created DESC,t.id DESC',params)]

class Login(BaseModel): username:str=Field(max_length=100); password:str=Field(max_length=200)
@app.get('/')
def home(): return FileResponse(Path(__file__).with_name('index.html'))
@app.post('/api/login')
def login(p:Login,response:Response):
    with db(True) as c:
        r=c.execute('SELECT * FROM users WHERE username=?',(p.username,)).fetchone()
        if not r or not verify(p.password,r['password']): raise HTTPException(401,'Credenciales incorrectas')
        token=secrets.token_urlsafe(32); c.execute('DELETE FROM sessions WHERE expires<=?',(now(),)); c.execute('INSERT INTO sessions VALUES(?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),r['id'],(datetime.now(timezone.utc)+timedelta(hours=8)).isoformat(timespec='seconds')))
    response.set_cookie('chisbot_session',token,httponly=True,samesite='strict',secure=os.getenv('CHISBOT_SECURE_COOKIE')=='1',max_age=28800); return {'ok':True}
@app.post('/api/logout')
def logout(request:Request,response:Response):
    with db(True) as c: c.execute('DELETE FROM sessions WHERE token=?',(hashlib.sha256(request.cookies.get('chisbot_session','').encode()).hexdigest(),))
    response.delete_cookie('chisbot_session'); return {'ok':True}
@app.get('/api/me')
def me(u=Depends(current)): return {k:u[k] for k in ('id','name','role','availability','capacity')}
@app.get('/api/catalog')
def catalog(u=Depends(current)):
    return {'references':CATALOG,'brands':BRANDS,'equipment_types':EQUIPMENT_TYPES,'support_types':SUPPORT_TYPES}

@app.get('/api/tickets')
def tickets(q:str='',stage:str='',agent:str='',start:str='',end:str='',brand:str='',equipment:str='',support:str='',reference:str='',u=Depends(current)):
    with db() as c: return list_rows(c,u,q,stage,agent,start,end,brand,equipment,support,reference)
def outbound_config():
    # The unified server loads .env via app.core.config. Legacy variables remain supported.
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parents[1]/'.env', override=False)
    keys=('CHISBOT_WA_TOKEN','CHISBOT_WA_PHONE_ID','CHISBOT_WA_API_VERSION','CHISBOT_WA_TEMPLATE','CHISBOT_WA_LANGUAGE')
    cfg={k:os.getenv(k,'').strip() for k in keys}
    for key, source in [('CHISBOT_WA_TOKEN','WHATSAPP_TOKEN'),('CHISBOT_WA_PHONE_ID','WHATSAPP_PHONE_NUMBER_ID'),('CHISBOT_WA_API_VERSION','GRAPH_API_VERSION')]:
        if not cfg[key]: cfg[key]=os.getenv(source,'').strip()
    if not all(cfg.values()) or not re.fullmatch(r'v[0-9]+\.[0-9]+',cfg[keys[2]]) or not cfg[keys[1]].isdigit(): return None
    if os.getenv('SUPPORT_INTEGRATION')=='1' and cfg['CHISBOT_WA_PHONE_ID']!=os.getenv('WHATSAPP_PHONE_NUMBER_ID',''): return None
    return cfg

@app.get('/api/outbound')
def outbound(u=Depends(current)):
    cfg=outbound_config()
    return {'enabled':bool(cfg),'template':cfg['CHISBOT_WA_TEMPLATE'] if cfg else None}

def send_initial_template(cfg, phone):
    payload={'messaging_product':'whatsapp','to':phone,'type':'template','template':{'name':cfg['CHISBOT_WA_TEMPLATE'],'language':{'code':cfg['CHISBOT_WA_LANGUAGE']}}}
    url='https://graph.facebook.com/'+cfg['CHISBOT_WA_API_VERSION']+'/'+cfg['CHISBOT_WA_PHONE_ID']+'/messages'
    req=UrlRequest(url,data=json.dumps(payload).encode(),headers={'Authorization':'Bearer '+cfg['CHISBOT_WA_TOKEN'],'Content-Type':'application/json'},method='POST')
    with urlopen(req,timeout=15) as r: result=json.load(r)
    return result['messages'][0]['id']

class ManualTicket(BaseModel):
    values:dict[str,str]
    initial_message:str=Field(default='',max_length=4096)
    mode:str='demo'
    consent:bool=False

def normalize_contact(raw: str) -> tuple[str, str | None]:
    """Return display contact and phone recipient; aliases are not API recipients."""
    raw=raw.strip()
    if raw.startswith('@'):
        # Local input policy, not an assertion that the handle exists on WhatsApp.
        if not re.fullmatch(r'@[A-Za-z0-9._]{1,64}',raw):
            raise HTTPException(422,'Usuario inválido. Escribe @usuario, sin espacios; usa letras, números, puntos o guiones bajos.')
        return raw,None
    phone=re.sub(r'[\s()-]','',raw)
    if not re.fullmatch(r'\+?[1-9][0-9]{7,14}',phone):
        raise HTTPException(422,'Ingresa un teléfono con indicativo internacional o un usuario @nombre.')
    digits=phone.lstrip('+')
    if not phone.startswith('+') and len(digits)==10 and digits.startswith('3'): digits='57'+digits
    return '+'+digits,digits

@app.post('/api/tickets',status_code=201)
def create_manual_ticket(p:ManualTicket,u=Depends(current)):
    allowed={'cliente','telefono','empresa','marca','referencia','serial','tipo','tipo_equipo','solicitud','observaciones'}
    if any(k not in allowed or len(v)>10000 for k,v in p.values.items()): raise HTTPException(422,'Datos inválidos')
    values={k:v.strip() for k,v in p.values.items()}
    if not values.get('cliente') or len(values['cliente'])>200: raise HTTPException(422,'Nombre del cliente obligatorio (máximo 200 caracteres)')
    values['telefono'],digits=normalize_contact(values.get('telefono',''))
    if p.mode not in ('demo','whatsapp'): raise HTTPException(422,'Modo inválido')
    if p.mode=='whatsapp' and digits is None: raise HTTPException(422,'El usuario @nombre se puede registrar en modo local. Para enviar por WhatsApp real falta vincular su identificador BSUID verificado.')
    cfg=outbound_config() if p.mode=='whatsapp' else None
    if p.mode=='whatsapp' and (not cfg or not p.consent or p.initial_message.strip()): raise HTTPException(422,'Para WhatsApp real configura una plantilla aprobada sin variables y confirma el permiso de contacto. No se admite texto libre inicial.')
    allowed_order=[k for k in FIELDS if k in allowed]
    mid=None; stamp=now(); delivery=None
    with db(True) as c:
        if p.mode=='whatsapp' and c.execute("SELECT id FROM tickets WHERE wa_id=? AND stage!='Resuelto'",(digits,)).fetchone(): raise HTTPException(409,'Ya existe un ticket abierto para este WhatsApp')
        uid=u['id'] if u['role']=='agent' else assign(c)
        if u['role']=='agent': c.execute('UPDATE users SET last_assigned=? WHERE id=?',(stamp,uid))
        cur=c.execute(f"INSERT INTO tickets(assigned,created,updated,channel,wa_id,{','.join(allowed_order)}) VALUES({','.join('?' for _ in range(5+len(allowed_order)))})",[uid,stamp,stamp,p.mode,digits if cfg else '']+[values.get(k,'') for k in allowed_order])
        tid=cur.lastrowid
        log(c,tid,u['id'],'Creación manual'); log(c,tid,u['id'],'Asignación propia' if u['role']=='agent' else 'Asignación automática',str(uid or 'En cola'))
        if cfg or p.initial_message.strip():
            delivery='Pendiente de envío' if cfg else 'Simulado'
            body='Plantilla WhatsApp: '+cfg['CHISBOT_WA_TEMPLATE'] if cfg else p.initial_message.strip()
            mid=c.execute('INSERT INTO messages(ticket_id,sender,body,created,delivery) VALUES(?,?,?,?,?)',(tid,u['name'],body,stamp,delivery)).lastrowid
            if not cfg: c.execute('UPDATE tickets SET first_reply=? WHERE id=?',(stamp,tid))
    if cfg:
        external=None
        try:
            external=send_initial_template(cfg,digits); delivery='Aceptado por Meta'
        except HTTPError: delivery='Rechazado por Meta'
        except Exception: delivery='Envío no confirmado; verificar antes de reenviar'
        with db(True) as c:
            c.execute('UPDATE messages SET delivery=?,external_id=? WHERE id=?',(delivery,external,mid))
            if external: c.execute('UPDATE tickets SET first_reply=COALESCE(first_reply,?),updated=? WHERE id=?',(now(),now(),tid))
            log(c,tid,u['id'],'Mensaje inicial',delivery)
    return {'id':tid,'assigned':uid,'delivery':delivery}

@app.get('/api/tickets/{tid:int}')
def ticket(tid:int,u=Depends(current)):
    with db() as c:
        t=access(c,tid,u); t['messages']=[dict(r) for r in c.execute('SELECT * FROM messages WHERE ticket_id=? ORDER BY id',(tid,))]; t['history']=[dict(r) for r in c.execute('SELECT h.*,u.name actor_name FROM history h LEFT JOIN users u ON u.id=h.actor WHERE ticket_id=? ORDER BY h.id DESC',(tid,))]; return t
class Edit(BaseModel): values:dict[str,str]; stage:str
@app.patch('/api/tickets/{tid:int}')
def edit(tid:int,p:Edit,u=Depends(current)):
    if p.stage not in STAGES or any(k not in FIELDS or len(v)>10000 for k,v in p.values.items()): raise HTTPException(422,'Datos inválidos')
    with db(True) as c:
        t=access(c,tid,u)
        if 'telefono' in p.values and p.values['telefono']!=t['telefono']:
            p.values['telefono']=normalize_contact(p.values['telefono'])[0] if p.values['telefono'].strip() else ''
        merged=t|p.values
        changed_catalog={k for k in ('marca','referencia','tipo_equipo','tipo') if k in p.values and p.values[k]!=t[k]}
        for k,options in [('marca',BRANDS),('tipo_equipo',EQUIPMENT_TYPES),('tipo',SUPPORT_TYPES),('referencia',BY_REF)]:
            if k in changed_catalog and merged[k] and merged[k] not in options: raise HTTPException(422,'Selecciona un valor del catálogo: '+k)
        if changed_catalog & {'marca','referencia','tipo_equipo'} and merged['referencia'] in BY_REF:
            item=BY_REF[merged['referencia']]
            for k in ('marca','tipo_equipo'):
                if merged[k] and merged[k]!=item[k]: raise HTTPException(422,'Marca o tipo de equipo no corresponde a la referencia')
                p.values[k]=item[k]; merged[k]=item[k]
        if t['stage']=='Resuelto': raise HTTPException(409,'Reabre el caso antes de editarlo')
        if p.stage in (BOT_STAGE,TRANSFER_STAGE) and p.stage!=t['stage']: raise HTTPException(422,'Etapa reservada al chatbot; selecciona En espera o En proceso')
        if t['stage']==BOT_STAGE and p.stage!=BOT_STAGE:
            if u['role']!='supervisor': raise HTTPException(403,'Solo supervisor puede tomar un caso del chatbot')
            uid=assign(c)
            c.execute('UPDATE tickets SET assigned=? WHERE id=?',(uid,tid))
            log(c,tid,u['id'],'Atención humana',str(uid or 'En cola'))
        if p.stage=='Escalado' and not all(merged[k].strip() for k in ('fabrica','motivo_escalado')): raise HTTPException(422,'Indica fábrica y motivo del escalamiento')
        if p.stage=='Garantía o reparación' and (merged['tipo_ingreso'] not in ('Garantía','Reparación') or not merged['motivo_ingreso'].strip()): raise HTTPException(422,'Indica tipo y motivo de solicitud de ingreso')
        if p.stage=='Resuelto' and not all(merged[k].strip() for k in ('solicitud','solucion')): raise HTTPException(422,'Solicitud y solución obligatorias')
        changed={k:v for k,v in p.values.items() if v!=t[k]}
        if changed: c.execute('UPDATE tickets SET '+','.join(k+'=?' for k in changed)+' WHERE id=?',list(changed.values())+[tid]); log(c,tid,u['id'],'Edición de campos',', '.join(changed))
        closed=now() if p.stage=='Resuelto' else None
        c.execute('UPDATE tickets SET stage=?,updated=?,closed=? WHERE id=?',(p.stage,now(),closed,tid))
        if p.stage!=t['stage']: log(c,tid,u['id'],'Cambio de etapa',t['stage']+' → '+p.stage)
        if closed:
            c.execute('INSERT OR IGNORE INTO surveys(ticket_id,agent_id,token,requested,source) VALUES(?,?,?,?,?)',(tid,t['assigned'],secrets.token_urlsafe(24),now(),t['channel'])); drain(c)
    return {'ok':True}
class Message(BaseModel): body:str=Field(min_length=1,max_length=4096)
@app.post('/api/tickets/{tid:int}/messages')
def message(tid:int,p:Message,u=Depends(current)):
    if not p.body.strip(): raise HTTPException(422,'Mensaje vacío')
    with db(True) as c:
        t=access(c,tid,u)
        if t['stage']=='Resuelto': raise HTTPException(409,'Caso resuelto')
        if t['stage']==BOT_STAGE: raise HTTPException(409,'Transfiere el caso a atención humana antes de responder')
        if t['channel']!='demo':
            from app.core.config import settings
            if not settings.SUPPORT_INTEGRATION or not settings.WHATSAPP_PHONE_NUMBER_ID or not settings.WHATSAPP_TOKEN: raise HTTPException(503,'Configura la integración WhatsApp')
            if not re.fullmatch(r'[0-9]{1,64}',t['wa_id']): raise HTTPException(422,'Falta un identificador WhatsApp verificado')
            from app.whatsapp.support_bridge import window_open
            if not window_open(settings.WHATSAPP_PHONE_NUMBER_ID,t['wa_id']): raise HTTPException(409,'Ventana de 24 horas cerrada. Espera un mensaje del cliente o inicia con plantilla aprobada.')
            # Durable local outbox; the single worker enqueues with a deterministic ID.
            if len(p.body)>4000: raise HTTPException(422,'Máximo 4000 caracteres')
            c.execute('INSERT INTO messages(ticket_id,sender,body,created,delivery,external_id) VALUES(?,?,?,?,?,?)',(tid,u['name'],p.body.strip(),now(),'En cola','support:'+secrets.token_hex(16)))
        else:
            c.execute('INSERT INTO messages(ticket_id,sender,body,created,delivery) VALUES(?,?,?,?,?)',(tid,u['name'],p.body,now(),'Simulado'))
        if t['channel']=='demo': c.execute('UPDATE tickets SET first_reply=COALESCE(first_reply,?),updated=? WHERE id=?',(now(),now(),tid))
        else: c.execute('UPDATE tickets SET updated=? WHERE id=?',(now(),tid))
    return {'ok':True}
class Availability(BaseModel): availability:str
@app.patch('/api/availability')
def availability(p:Availability,u=Depends(current)):
    if p.availability not in ('Disponible','Ocupado','No disponible'): raise HTTPException(422,'Estado inválido')
    with db(True) as c: c.execute('UPDATE users SET availability=? WHERE id=?',(p.availability,u['id'])); drain(c)
    return {'ok':True}
@app.get('/api/agents')
def agents(u=Depends(supervisor)):
    with db() as c: return [dict(r) for r in c.execute("SELECT u.id,u.name,u.username,u.availability,u.capacity,COUNT(t.id) load FROM users u LEFT JOIN tickets t ON t.assigned=u.id AND t.stage NOT IN ('Resuelto','Creado por chatbot') WHERE u.role='agent' GROUP BY u.id ORDER BY u.name")]
class Capacity(BaseModel):
    capacity:int|None=Field(default=None,ge=1,le=500)
    availability:str|None=None
@app.patch('/api/agents/{uid:int}')
def capacity(uid:int,p:Capacity,u=Depends(supervisor)):
    if p.availability is not None and p.availability not in ('Disponible','Ocupado','No disponible'): raise HTTPException(422,'Estado inválido')
    changes={k:v for k,v in p.model_dump().items() if v is not None}
    if not changes: raise HTTPException(422,'No hay cambios')
    with db(True) as c:
        if not c.execute("UPDATE users SET "+','.join(k+'=?' for k in changes)+" WHERE id=? AND role='agent'",[*changes.values(),uid]).rowcount: raise HTTPException(404,'Agente no encontrado')
        drain(c)
    return {'ok':True}
class Assign(BaseModel): agent:int
@app.post('/api/tickets/{tid:int}/assign')
def reassign(tid:int,p:Assign,u=Depends(supervisor)):
    with db(True) as c:
        t=access(c,tid,u)
        if t['stage']=='Resuelto': raise HTTPException(409,'Caso resuelto')
        if not c.execute("SELECT id FROM users WHERE id=? AND role='agent'",(p.agent,)).fetchone(): raise HTTPException(422,'Agente inválido')
        c.execute('UPDATE tickets SET assigned=?,updated=?,stage=? WHERE id=?',(p.agent,now(),TRANSFER_STAGE if t['stage']==BOT_STAGE else t['stage'],tid)); c.execute('UPDATE users SET last_assigned=? WHERE id=?',(now(),p.agent)); log(c,tid,u['id'],'Reasignación',f"{t['assigned']} → {p.agent}"); drain(c)
    return {'ok':True}
@app.post('/api/tickets/{tid:int}/reopen')
def reopen(tid:int,u=Depends(supervisor)):
    with db(True) as c:
        t=access(c,tid,u)
        if t['stage']!='Resuelto': raise HTTPException(409,'El caso no está resuelto')
        if t['wa_id'] and c.execute("SELECT id FROM tickets WHERE wa_id=? AND stage!='Resuelto'",(t['wa_id'],)).fetchone(): raise HTTPException(409,'Ya hay otro caso activo para este contacto')
        c.execute("UPDATE tickets SET stage='En proceso',closed=NULL,updated=? WHERE id=?",(now(),tid)); log(c,tid,u['id'],'Reapertura'); drain(c)
    return {'ok':True}
class Help(BaseModel): kind:str; reason:str=Field(min_length=1,max_length=2000); ticket_id:int|None=None
@app.post('/api/help')
def ask_help(p:Help,u=Depends(current)):
    if p.kind not in ('Apoyo técnico','Redistribución') or not p.reason.strip() or (p.kind=='Apoyo técnico' and not p.ticket_id): raise HTTPException(422,'Solicitud inválida')
    with db(True) as c:
        if p.ticket_id: access(c,p.ticket_id,u)
        c.execute('INSERT INTO help(user_id,ticket_id,kind,reason,created) VALUES(?,?,?,?,?)',(u['id'],p.ticket_id,p.kind,p.reason,now()))
    return {'ok':True}
@app.post('/api/help/overload')
def overload(u=Depends(current)):
    if u['role']!='agent': raise HTTPException(403,'Solo agentes pueden solicitar apoyo por carga')
    with db(True) as c:
        existing=c.execute("SELECT id FROM help WHERE user_id=? AND kind='Sobrecarga' AND status='Pendiente'",(u['id'],)).fetchone()
        load=c.execute("SELECT COUNT(*) FROM tickets WHERE assigned=? AND stage!='Resuelto'",(u['id'],)).fetchone()[0]
        if existing: return {'id':existing['id'],'created':False,'load':load}
        r=c.execute('INSERT INTO help(user_id,kind,reason,created) VALUES(?,?,?,?)',(u['id'],'Sobrecarga',f'Solicita apoyo: {load} casos abiertos al avisar.',now()))
        return {'id':r.lastrowid,'created':True,'load':load}
@app.get('/api/help/overload')
def overload_list(u=Depends(current)):
    with db() as c:
        return [dict(r) for r in c.execute("SELECT h.id,h.user_id,h.created,h.reason,u.name agent,(SELECT COUNT(*) FROM tickets t WHERE t.assigned=u.id AND t.stage NOT IN ('Resuelto','Creado por chatbot')) load FROM help h JOIN users u ON u.id=h.user_id WHERE h.kind='Sobrecarga' AND h.status='Pendiente' "+('' if u['role']=='supervisor' else 'AND h.user_id=? ')+ 'ORDER BY h.created',() if u['role']=='supervisor' else (u['id'],))]
@app.get('/api/help')
def help_list(u=Depends(current)):
    with db() as c: return [dict(r) for r in c.execute('SELECT h.*,u.name agent FROM help h JOIN users u ON u.id=h.user_id '+('' if u['role']=='supervisor' else 'WHERE h.user_id=? ')+'ORDER BY h.id DESC',() if u['role']=='supervisor' else (u['id'],))]
class HelpClose(BaseModel): resolution:str=Field(min_length=1,max_length=2000)
@app.post('/api/help/{hid:int}/close')
def help_close(hid:int,p:HelpClose,u=Depends(supervisor)):
    with db(True) as c:
        if not c.execute("UPDATE help SET status='Atendida',resolution=? WHERE id=? AND status='Pendiente'",(p.resolution,hid)).rowcount: raise HTTPException(404,'Solicitud no disponible')
    return {'ok':True}
@app.get('/api/surveys')
def surveys(u=Depends(supervisor)):
    with db() as c: return [dict(r) for r in c.execute('SELECT s.id,s.ticket_id,s.requested,s.answered,s.rating,s.resolved,s.speed,s.comment,s.source,s.delivery,u.name agent,t.cliente FROM surveys s JOIN tickets t ON t.id=s.ticket_id LEFT JOIN users u ON u.id=s.agent_id ORDER BY s.id DESC')]
@app.get('/api/stats')
def stats(u=Depends(supervisor)):
    with db() as c:
        rows=list_rows(c,u); s=[dict(r) for r in c.execute('SELECT * FROM surveys')]
        def avg(xs): return round(sum(xs)/len(xs),2) if xs else None
        def mins(a,b): return (datetime.fromisoformat(b)-datetime.fromisoformat(a)).total_seconds()/60
        answered=[r for r in s if r['answered']]
        return {'total':len(rows),'stages':{k:sum(r['stage']==k for r in rows) for k in STAGES},'brands':{k:sum(r['marca']==k for r in rows) for k in sorted({r['marca'] for r in rows if r['marca']})},'equipment_types':{k:sum(r['tipo_equipo']==k for r in rows) for k in EQUIPMENT_TYPES},'support_types':{k:sum(r['tipo']==k for r in rows) for k in SUPPORT_TYPES},'references':{k:sum(r['referencia']==k for r in rows) for k in sorted({r['referencia'] for r in rows if r['referencia']})},'first_reply_minutes':avg([mins(r['created'],r['first_reply']) for r in rows if r['first_reply']]),'resolution_minutes':avg([mins(r['created'],r['closed']) for r in rows if r['closed']]),'survey_requested':len(s),'survey_answered':len(answered),'average_rating':avg([r['rating'] for r in answered]),'csat':round(100*sum(r['rating']>=4 for r in answered)/len(answered),1) if answered else None,'unhappy':sum(r['rating']<=2 or r['resolved']=='No' for r in answered)}
EXPORT=[('id','Ticket'),('created','Apertura UTC'),('closed','Cierre UTC'),('stage','Etapa'),('agente','Agente'),('cliente','Cliente'),('telefono','Teléfono o usuario'),('empresa','Empresa'),('marca','Marca'),('referencia','Referencia'),('serial','Serial'),('tipo','Tipo de soporte'),('solicitud','Solicitud'),('solucion','Solución'),('observaciones','Observaciones'),('fabrica','Fábrica'),('motivo_escalado','Motivo de escalado'),('tipo_ingreso','Tipo de ingreso'),('motivo_ingreso','Motivo de ingreso'),('numero_ingreso','Número de ingreso'),('motivo_espera','Motivo de espera'),('rating','Calificación'),('survey_resolved','Solucionado según cliente'),('channel','Canal'),('tipo_equipo','Tipo de equipo')]
@app.get('/api/export.xlsx')
def export(q:str='',stage:str='',agent:str='',start:str='',end:str='',brand:str='',equipment:str='',support:str='',reference:str='',u=Depends(supervisor)):
    with db() as c: rows=list_rows(c,u,q,stage,agent,start,end,brand,equipment,support,reference)
    w=Workbook(); ws=w.active; ws.title='Casos'; ws.append([v for _,v in EXPORT]); ws.freeze_panes='F2'
    for row in rows:
        ws.append([row.get(k) for k,_ in EXPORT])
        for cell in ws[ws.max_row]:
            if isinstance(cell.value,str): cell.data_type='s' # prevent formula execution
            cell.alignment=Alignment(vertical='top',wrap_text=True)
    for cell in ws[1]: cell.fill=PatternFill('solid',fgColor='124C46'); cell.font=Font(color='FFFFFF',bold=True); cell.alignment=Alignment(wrap_text=True)
    for i,(k,_) in enumerate(EXPORT,1): ws.column_dimensions[get_column_letter(i)].width=44 if k in ('solicitud','solucion','observaciones','motivo_escalado','motivo_ingreso') else 22
    ws.auto_filter.ref=ws.dimensions; ws.row_dimensions[1].height=32
    stream=io.BytesIO(); w.save(stream); stream.seek(0)
    return StreamingResponse(stream,media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename="chisbot_casos.xlsx"'})
