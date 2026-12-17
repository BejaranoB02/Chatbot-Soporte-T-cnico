"""Registro minimo de cliente, equipo y consulta, sin llamadas de IA."""
import json
import re
import unicodedata

from app.db.models import ClientProfile, TechnicalIntake

BIENVENIDA = (
    "¡Hola! Soy Chisbot, asistente de soporte técnico de CoSostenible. "
    "¿En qué puedo ayudarte? Cuéntame tu consulta y los datos del equipo que tengas."
)


def _norm(texto):
    return ''.join(c for c in unicodedata.normalize('NFKD', texto.lower()) if not unicodedata.combining(c))


def _simple(texto):
    return _norm(texto).strip(' !¡¿?.,\n\t')


def saludo(texto):
    return bool(re.fullmatch(r'(?:hola(?: chisbot)?|buenas(?: tardes| noches)?|buenos dias|hey)', _simple(texto)))


def respuesta_simple(texto):
    t = _simple(texto)
    if saludo(texto):
        return '¡Hola! ¿En qué puedo ayudarte?'
    if t in {'gracias', 'muchas gracias', 'listo gracias', 'ok gracias', 'perfecto gracias', 'ya funciona', 'solucionado'}:
        return '¡Con gusto! Si necesitas algo más, aquí estoy.'
    if t in {'adios', 'hasta luego', 'chao', 'hasta pronto'}:
        return '¡Hasta pronto! Gracias por contactar a CoSostenible.'
    if t in {'quien eres', 'como te llamas', 'en que me puedes ayudar', 'que puedes hacer', 'hola, en que me puedes ayudar', 'hola, ¿en que me puedes ayudar'}:
        return 'Soy Chisbot, asistente de soporte técnico de CoSostenible. Te ayudo con alarmas, configuraciones y consultas de equipos solares.'
    return None


ALIASES = {
    'name': ('nombre', 'nombre del cliente', 'nombre o empresa', 'nombre y/o empresa', 'cliente'),
    'company': ('empresa',), 'serial': ('serial', 'serial del equipo', 'numero de serie', 'numero de serie del equipo', 'sn', 's/n', 's.n.'),
    'initial_query': ('consulta', 'consulta o inconveniente', 'motivo', 'inconveniente', 'problema', 'falla', 'falla o consulta'),
    'equipo': ('equipo', 'tipo de equipo'), 'marca': ('marca', 'marca del equipo'),
    'serie': ('serie', 'modelo', 'referencia', 'serie o modelo', 'referencia comercial'),
    'potencia': ('potencia', 'potencia del inversor', 'potencia del equipo'),
    'sistema': ('sistema', 'tipo de sistema'), 'tipo_consulta': ('tipo de consulta', 'tipo de atencion'),
    'red': ('red', 'tipo de red', 'tension de red', 'red ac'),
    'usa_bateria': ('usa bateria', 'tiene bateria', 'baterias conectadas'),
    'bateria': ('bateria', 'marca y modelo de bateria', 'marca y referencia de bateria'),
    'quimica': ('tipo de bateria', 'quimica'), 'voltaje_bateria': ('voltaje de bateria', 'tension de bateria'),
    'capacidad_bateria': ('capacidad de bateria', 'capacidad ah'), 'cantidad_baterias': ('cantidad de baterias',),
    'modo': ('modo', 'modo deseado', 'modo de funcionamiento'), 'carga_red': ('carga desde red', 'carga red'),
    'exportacion': ('inyeccion', 'inyeccion a red', 'exportacion'),
    'panel': ('potencia del panel', 'potencia panel', 'panel w'), 'voc': ('voc',), 'vmp': ('vmp',), 'isc': ('isc',), 'imp': ('imp',),
    'alarma': ('alarma', 'codigo de error', 'error'), 'sintoma': ('sintoma', 'comportamiento'),
    'momento': ('cuando ocurre', 'momento'), 'pruebas': ('pruebas realizadas', 'pruebas'),
}
_LOOKUP = {a:k for k, aa in ALIASES.items() for a in aa}
# Separadores explicitos: no interpretar dos puntos dentro de una consulta como un campo.
_CAMPOS = re.compile(r'(?:^|[\n;])[ \t]*([^:\n;]{1,65})[ \t]*:[ \t]*')
_LABEL = {k: aa[0].capitalize() for k, aa in ALIASES.items()}
_LABEL.update(serie='Serie o modelo', potencia='Potencia del equipo (kW)', sistema='Sistema (on-grid/off-grid/híbrido/no aplica)', tipo_consulta='Tipo de consulta (configuración/paneles/falla/otra)', red='Red (tensión AC y tipo de red)', usa_bateria='¿Usa batería? (sí/no)', bateria='Batería (marca y referencia)', quimica='Tipo de batería (litio/GEL/AGM/otra)', voltaje_bateria='Voltaje de batería (V)', capacidad_bateria='Capacidad de batería (Ah)', cantidad_baterias='Cantidad de baterías', modo='Modo (SBU/SUB/UTI u objetivo de funcionamiento)', carga_red='Carga desde red (sí/no)', exportacion='Inyección (cero/permitida/no sabe)', panel='Potencia del panel (W)', voc='Voc (V)', vmp='Vmp (V)', isc='Isc (A)', imp='Imp (A)', alarma='Alarma o código (ninguno si no hay)', momento='Cuándo ocurre', pruebas='Pruebas realizadas (ninguna si no hay)', initial_query='Consulta')
# Accept the labels displayed by the bot, including explanatory parentheses.
for k, label in _LABEL.items():
    _LOOKUP[_norm(label)] = k
    _LOOKUP[_norm(label.split(' (')[0]).strip('¿?')] = k
_UNKNOWN = {'no disponible','no aplica','no se','no sabe','desconozco','n/a','na','ninguno','ninguna','sin dato','no tengo'}


def campos(texto):
    encontrados = [m for m in _CAMPOS.finditer(texto) if _norm(m.group(1).strip()) in _LOOKUP]
    datos = {}
    for i,m in enumerate(encontrados):
        val = texto[m.end():encontrados[i+1].start() if i+1<len(encontrados) else len(texto)].strip()
        k = _LOOKUP[_norm(m.group(1).strip())]
        if val:
            datos[k] = val[:3500 if k=='initial_query' else 160]
    return datos


def _tipo_sistema(t):
    t = re.sub(r'[^a-z]', '', _norm(t))
    if t in {'ongrid','conectadoared','red'}: return 'on-grid'
    if t in {'offgrid','aislado','aislada','sinred'}: return 'off-grid'
    if t in {'hibrido','hibrida','hybrid'}: return 'híbrido'
    return None


def _tipo_consulta(t):
    t = _norm(t)
    if re.search(r'\bque es\s+(?:un\s+|una\s+|el\s+|la\s+)?(?:mppt|inyeccion cero|on.grid|off.grid|bms)\b',t): return 'otra'
    if re.search(r'\b(falla\w*|error\w*|alarma\w*|no carga|no enciende|no funciona|se apaga)\b',t): return 'falla'
    if re.search(r'\b(dimension\w*|cuantos? paneles|cantidad de paneles|cuantas? placas|distribucion.*mppt)\b',t): return 'paneles'
    if re.search(r'\b(configur\w*|parametr\w*|program\w*|sbu|sub|uti|inyeccion)\b',t): return 'configuración'
    if re.search(r'\b(falla\w*|error\w*|alarma\w*|no carga|no enciende|no funciona|se apaga)\b',t): return 'falla'
    if t.strip() in {'otra','otro','general','no aplica'}: return 'otra'
    if re.search(r'\b(garantia|devolucion|reparacion)\b',t): return 'garantía'
    if re.search(r'\b(bms|comunicacion|comunicar)\b',t): return 'comunicación'
    if re.search(r'\b(paneles|panel|mppt|strings?)\b',t): return 'paneles'
    return None


def _si_no(t):
    n = _simple(t)
    if n in {'si','s','yes','con','habilitada','habilitado'}: return 'sí'
    if n in {'no','n','sin','deshabilitada','deshabilitado'}: return 'no'
    return None


def _desconocido(t):
    return _simple(t) in _UNKNOWN


def _validar(k,v):
    if _desconocido(v): return 'No disponible'
    if k=='sistema': return _tipo_sistema(v)
    if k=='tipo_consulta': return v if v in {'garantía','comunicación','otra','falla','paneles','configuración'} else _tipo_consulta(v)
    if k in {'usa_bateria','carga_red'}: return _si_no(v)
    if k in {'panel','voc','vmp','isc','imp','voltaje_bateria','capacidad_bateria','cantidad_baterias'}:
        m = re.fullmatch(r'\s*(\d+(?:[.,]\d+)?)\s*(?:w|v(?:dc)?|a|ah)?\s*',_norm(v))
        if not m or float(m.group(1).replace(',','.'))<=0: return None
        if k=='cantidad_baterias' and not float(m.group(1).replace(',','.')).is_integer(): return None
        return m.group(1).replace(',','.')
    return v


def _datos(db, conv_id):
    row = db.get(TechnicalIntake, conv_id)
    return (row, json.loads(row.payload)) if row else (None,{})


def datos_tecnicos(db,conv_id):
    return _datos(db,conv_id)[1]


def contexto_tecnico(d):
    """Solo contexto tecnico, no nombre, empresa ni serial."""
    return {k:v for k,v in d.items() if k in ALIASES and isinstance(v,str) and not _desconocido(v)}


def texto_tecnico(d):
    d = contexto_tecnico(d)
    # Preserva identificadores comerciales y unidades para el buscador de configuraciones.
    pot=d.get('potencia','')
    if re.fullmatch(r'\d+(?:[.,]\d+)?',pot): pot+=' kW'
    partes=[' '.join(x for x in (d.get('equipo',''),d.get('marca',''),d.get('serie',''),pot) if x)]
    for k in ('sistema','red','usa_bateria','quimica','modo','exportacion','alarma','sintoma','momento','pruebas'):
        if d.get(k): partes.append(f'{_LABEL[k]}: {d[k]}')
    if d.get('bateria'): partes.append('bateria '+d['bateria'])
    for k,u in [('voltaje_bateria','V'),('capacidad_bateria','Ah'),('cantidad_baterias',''),('panel','W'),('voc','V'),('vmp','V'),('isc','A'),('imp','A')]:
        if d.get(k): partes.append(f'{_LABEL[k]}: {d[k]} {u}'.strip())
    if d.get('carga_red'): partes.append('con carga desde red' if d['carga_red']=='sí' else 'solo carga solar')
    return '\n'.join(x for x in partes if x)


def _completar_datos_explicitos(d, consulta):
    """Recupera datos inequívocos escritos dentro de la consulta, sin IA."""
    texto = _norm(consulta)
    if d.get('tipo_consulta') == 'paneles':
        potencias = set(re.findall(r'\bpanel(?:es)?\s+(?:de\s+)?(\d+(?:[.,]\d+)?)\s*w\b', texto))
        if not d.get('panel') and len(potencias) == 1:
            val = _validar('panel', next(iter(potencias)))
            if val: d['panel'] = val
        for k in ('voc','vmp','isc','imp'):
            valores = set(re.findall(r'\b'+k+r'\s*(?:=|:)?\s*(\d+(?:[.,]\d+)?)\s*(?:v|a)?\b', texto))
            if not d.get(k) and len(valores)==1:
                val = _validar(k, next(iter(valores)))
                if val: d[k]=val


# Los valores tecnicos permanecen como cadenas normalizadas en el JSON V2.
# Los metadatos de la maquina de estados nunca se envian al buscador ni a soporte.
_PERSONALES = {'name','company','serial','initial_query'}
_NUMERICOS = {'panel','voc','vmp','isc','imp','voltaje_bateria','capacidad_bateria','cantidad_baterias'}
_MARCAS = r"srne|green\s*point|solax|saj|goodwe|techfine|tsun|felicity|poojin|in henergy|inhenergy|anern|deye|growatt|victron|huawei|belttt|mibet"
_PREGUNTAS = {
    'name':'¿Con quién tengo el gusto (nombre o empresa)?',
    'initial_query':'¿En qué podemos ayudarte?',
    'serial':'¿Tienes el serial del equipo? Si no, podemos continuar.',
    'equipo':'¿Qué equipo tienes (inversor, batería, controlador u otro)?',
    'marca':'¿De qué marca es el equipo?',
    'serie':'¿Qué serie o modelo tienes?',
    'potencia':'¿De qué potencia es el equipo?',
    'sistema':'¿Tu sistema es on-grid, off-grid o híbrido?',
    'tipo_consulta':'¿Necesitas configuración, dimensionamiento, diagnóstico o algún otro soporte?',
    'red':'¿Cuál es la tensión AC y el tipo de red?',
    'exportacion':'¿Necesitas inyección cero o permitida?',
    'usa_bateria':'¿Tienes baterías conectadas?',
    'bateria':'¿Qué marca y modelo de batería tienes?',
    'quimica':'¿La batería es de litio, GEL, AGM u otra?',
    'voltaje_bateria':'¿De cuántos voltios es la batería?',
    'capacidad_bateria':'¿Qué capacidad tiene la batería (Ah)?',
    'cantidad_baterias':'¿Cuántas baterías tienes?',
    'modo':'¿Qué modo deseas usar (SBU, SUB, UTI u otro)?',
    'carga_red':'¿Permitirás cargar desde la red?',
    'panel':'¿De cuántos W son los paneles?',
    'alarma':'¿Aparece algún código de alarma o error?',
    'momento':'¿Cuándo ocurre la falla?',
    'pruebas':'¿Qué pruebas has realizado?',
    'voc':'¿Cuál es el Voc (V)?','vmp':'¿Cuál es el Vmp (V)?',
    'isc':'¿Cuál es el Isc (A)?','imp':'¿Cuál es el Imp (A)?',
}


def _valor(perfil,d,k):
    return getattr(perfil,k,'') if k in _PERSONALES else d.get(k,'')


def _guardar(perfil,d,k,v,*,reemplazar=False):
    if not isinstance(v,str) or not v.strip() or k not in ALIASES: return False
    actual=_valor(perfil,d,k)
    if actual and not _desconocido(actual) and not reemplazar: return False
    v=v.strip()[:3500 if k=='initial_query' else 160]
    if k in _PERSONALES:
        if k in {'name','company','initial_query'} and _desconocido(v): return False
        setattr(perfil,k,v)
        return True
    val=_validar(k,v)
    if val is None: return False
    d[k]=val
    return True


def _libre(mensaje):
    """Extrae solo datos explicitos; no deduce compatibilidades ni sistema por marca."""
    t=_norm(mensaje); out={}
    def capture(k,pattern):
        m=re.search(pattern,mensaje,re.I)
        if m: out[k]=m.group(1).strip(' ,.;:')
    capture('name',r'\b(?:soy|me llamo|mi nombre es)\s+([\wÁÉÍÓÚÑáéíóúñ -]{2,70}?)(?=\s+(?:de\s+(?:la empresa\s+)?|tengo\b|necesito\b|quiero\b|y\s+)|[,.;\n]|$)')
    if out.get('name','').lower() in {'tecnico','técnico','instalador','cliente','ingeniero'}: out.pop('name')
    if not out.get('name'):
        capture('name',r'^\s*([A-ZÁÉÍÓÚÑ][a-záéíóúñ]+(?:\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+){0,2})\s+de\s+(?=[A-ZÁÉÍÓÚÑ])')
    if 'name' in out:
        capture('company',r'\b(?:soy|me llamo|mi nombre es)\s+[^,.;\n]{2,70}?\s+de\s+(?:la empresa\s+)?([\wÁÉÍÓÚÑáéíóúñ &.-]{2,90}?)(?=\s+(?:tengo|necesito|quiero|con un|y tengo)\b|[,;\n]|$)')
    if 'name' in out and 'company' not in out:
        capture('company',r'^\s*[A-ZÁÉÍÓÚÑ][^,;\n]{1,60}?\s+de\s+([A-ZÁÉÍÓÚÑ][^,;\n]{1,80}?)(?=\s+(?:tengo|necesito|quiero)\b|[,;\n]|$)')
    capture('company',r'\b(?:empresa|trabajo en)\s*[:=]?\s+([\wÁÉÍÓÚÑáéíóúñ &.-]{2,90}?)(?=\s+(?:tengo|necesito|quiero)\b|[,;\n]|$)')
    capture('serial',r'\b(?:serial|numero de serie|número de serie|s/n|sn)\s*(?:es|[:=])?\s*([a-z0-9][a-z0-9-]{3,})\b')
    if 'serial' in out and _simple(out['serial']) in {'equipo','tengo','disponible','ninguno'}: out.pop('serial')
    m=re.search(r'\b(?:inversor|microinversor|controlador)\s+(?:marca\s+)?('+_MARCAS+r')\b',t)
    if not m and len(set(re.findall(r'\b('+_MARCAS+r')\b',t)))==1:
        m=re.search(r'\b('+_MARCAS+r')\b',t)
        if m and re.search(r'\binversor\b',t) and re.search(r'\bbaterias?\s+(?:marca\s+)?$',t[:m.start()]): m=None
    if m:
        out['marca']=mensaje[m.start(1):m.end(1)] if len(t)==len(mensaje) else m.group(1).upper()
        tail=t[m.end(1):].lstrip(' ,:-')
        ser=re.match(r'(?:serie\s+|modelo\s+)?([a-z][a-z0-9-]{1,30})\b',tail)
        # Los tecnicos tambien escriben 'SRNE de 10 kW ASP'.
        pos=re.match(r'(?:de\s+)?\d+(?:[.,]\d+)?\s*kw\s+(?:serie\s+|modelo\s+)?([a-z][a-z0-9-]{1,30})\b',tail)
        if pos: ser=pos
        if ser and ser.group(1) not in {'de','del','con','que','para','inversor','bateria','hibrido','off','on','off-grid','on-grid','offgrid','ongrid','aislado','no','configuracion','falla','error','alarma','paneles','cuantos','cuantas','necesito','quiero','admite','funciona','tengo','esta','es','y','por','en','mi','un','una','el','la'}:
            out['serie']=ser.group(1).upper()
    # La marca puede aparecer antes o despues de la serie (ASP 10KW SRNE).
    if m and not out.get('serie'):
        series = set(re.findall(r'\b(asp|hesp|asf|hfp|hyp|hf|aelio|trene|r6|r5|h2|hs160|chs2)\b', t))
        if len(series) == 1:
            out['serie'] = next(iter(series)).upper()
    if not out.get('serie'):
        capture('serie',r'\b(?:modelo|referencia)\s*(?:es|[:=])?\s+([a-z0-9][a-z0-9._/-]{2,45})\b')
        if 'serie' in out and (_desconocido(out['serie']) or _simple(out['serie']) in {'equipo','inversor','desconocido','exacto','completo','disponible','no'}): out.pop('serie')
    m=re.search(r'\b(inversor(?:es)?|controlador(?:es)?|bateria(?:s)?|microinversor(?:es)?)\b',t)
    if m: out['equipo']=m.group(1)
    m=re.search(r'\b(\d+(?:[.,]\d+)?)\s*kw\b',t)
    if not m:
        # Abreviatura comercial: 'inversor de 10 off grid'.
        m=re.search(r'\binversor\s+(?:de\s+)?(\d+(?:[.,]\d+)?)\s+(?:off[ -]?grid|on[ -]?grid|hibrid[oa])\b',t)
    if m: out['potencia']=m.group(1).replace(',','.')+' kW'
    m=re.search(r'\b(on[ -]?grid|off[ -]?grid|hibrid[oa]|aislado)\b',t)
    if m: out['sistema']=_tipo_sistema(m.group(1))
    tipo=_tipo_consulta(mensaje)
    if tipo: out['tipo_consulta']=tipo
    capture('panel',r'\bpanel(?:es)?\s+(?:de\s+)?(\d+(?:[.,]\d+)?)\s*w\b')
    for k in ('voc','vmp','isc','imp'):
        capture(k,r'\b'+k+r'\s*(?:=|:)?\s*(\d+(?:[.,]\d+)?)\s*(?:v|a)?\b')
    capture('alarma',r'\b(?:alarma|error|codigo|código)\s*(?:=|:)?\s*([ef]?[0-9]{1,4})\b')
    capture('bateria',r'\bbater[ií]as?\s+(?:marca\s+)?((?:'+_MARCAS+r')\s+[a-z0-9][a-z0-9-]{1,30})\b')
    capture('red',r'\b(\d{2,3}(?:/\d{2,3})?\s*v(?:ac)?\s*(?:monof[aá]sica|bif[aá]sica|trif[aá]sica|fase dividida|l-l|l-n))\b')
    capture('voltaje_bateria',r'\bbater[ií]a(?:s)?[^,;\n]{0,55}?\b(\d+(?:[.,]\d+)?)\s*v(?:dc)?\b')
    capture('capacidad_bateria',r'\b(\d+(?:[.,]\d+)?)\s*ah\b')
    capture('cantidad_baterias',r'\b(\d+)\s*bater[ií]as?\b')
    m=re.search(r'\b(sbu|sub|uti)\b',t)
    if m: out['modo']=m.group(1).upper()
    m=re.search(r'\b(litio|lifepo4|gel|agm)\b',t)
    if m: out['quimica']=m.group(1)
    if re.search(r'\b(?:solo|unicamente)\s+(?:carga\s+)?solar\b',t): out['carga_red']='no'
    if re.search(r'\b(?:sin bateria|no tengo baterias?)\b',t): out['usa_bateria']='no'
    if re.search(r'\b(?:inyeccion cero|cero inyeccion|no exportar)\b',t): out['exportacion']='cero'
    return {k:v for k,v in out.items() if v}


def _modelo_disponible(d):
    # Un nombre comercial basta; no se obliga a conocer un SKU de fabrica.
    return bool(d.get('serie') or (d.get('marca') and d.get('potencia')) or d.get('_model_skipped'))


def _pendientes(perfil,d):
    # La ficha se completa de forma progresiva. Solo la consulta bloquea
    # el inicio de atencion, nunca el nombre, modelo o serial administrativo.
    return [] if perfil.initial_query else ['initial_query']


def _pregunta(p):
    return {
        'name': '¿Cuál es tu nombre o el de tu empresa?',
        'serie': '¿Cuál es el modelo de tu equipo? (Marca, serie y potencia, si las conoces).',
        'serial': '¿Cuál es el número de serie (SN) del equipo? Si no lo tienes, escribe No disponible.',
        'initial_query': '¿Cuál es la falla o consulta que deseas resolver?',
    }[p[0]]


def _omitir(perfil,d,k):
    if k=='name': d['_identity_skipped']=True
    elif k=='serial':
        d['_serial_skipped']=True
        if not perfil.serial: perfil.serial='No disponible'
    elif k=='serie': d['_model_skipped']=True


def _es_consulta(mensaje,libre):
    return bool(libre.get('tipo_consulta') or re.search(
        r'[?¿]|\b(necesito|quiero|ayuda|consulta|problema|como|que|cual|tengo|presenta|muestra|aparece|codigo|no\s+\w+|se\s+apaga|no\s+funciona|dejo de|garantia|compatibilidad)\b',_norm(mensaje)))


async def registrar(db,conv_id,mensaje,input_id,modo='simulado'):
    perfil=db.get(ClientProfile,conv_id)
    if perfil is not None and perfil.registration_end_id is not None:
        if perfil.registration_end_id==input_id: return perfil,None,perfil.initial_query or mensaje
        # Completa datos que el usuario aporta espontaneamente tras el registro,
        # sin reabrirlo ni ejecutar otra extraccion IA. No mezcla otro equipo.
        row,d=_datos(db,conv_id)
        if row is not None and not any(x in _norm(mensaje) for x in ('otro equipo','otro inversor','cambie de equipo','cambie de inversor','nueva consulta')):
            libres=_libre(mensaje); etiquetas=campos(mensaje)
            t=_norm(mensaje)
            # Una respuesta sobre bateria no cambia la identidad del inversor.
            es_bateria = bool(etiquetas.get('bateria') or libres.get('bateria') or
                (re.search(r'\b(?:ah|rack|lifepo4|litio|monoblock|modular)\b|\d+\s*ah\b',t)
                 and not re.search(r'\b(?:inversor|microinversor|\d+\s*kw)\b',t)))
            if es_bateria:
                bateria = etiquetas.get('bateria') or mensaje
                _guardar(perfil,d,'bateria',bateria,reemplazar=True)
                for k in ('capacidad_bateria','voltaje_bateria','cantidad_baterias','quimica'):
                    if k in libres: _guardar(perfil,d,k,libres[k],reemplazar=True)
                for k in ('marca','serie','potencia','equipo'): libres.pop(k,None)
            # Completa la identidad pendiente con la aclaracion posterior del cliente.
            if not es_bateria and libres.get('marca'):
                marca_previa=d.get('marca','')
                if not marca_previa or _desconocido(marca_previa) or _simple(marca_previa)==_simple(libres['marca']):
                    _guardar(perfil,d,'marca',libres['marca'])
                    if libres.get('serie') and (not d.get('serie') or _desconocido(d['serie']) or re.search(r'\binversor\b|off[ -]?grid|on[ -]?grid',_norm(d['serie']))):
                        _guardar(perfil,d,'serie',libres['serie'],reemplazar=True)
                    if libres.get('potencia'): _guardar(perfil,d,'potencia',libres['potencia'])
            for k,v in libres.items():
                if k in _NUMERICOS or k in {'serial','name','company','bateria','alarma','red','modo','carga_red','quimica','sistema','exportacion','equipo','serie','potencia'}:
                    _guardar(perfil,d,k,v)
            for k,v in etiquetas.items():
                if k in {'equipo','marca','serie','potencia'}:
                    if not es_bateria: _guardar(perfil,d,k,v)
                elif k not in {'initial_query','tipo_consulta'}:
                    _guardar(perfil,d,k,v,reemplazar=True)
            row.payload=json.dumps(d,ensure_ascii=False)
        return perfil,None,mensaje
    nuevo=perfil is None
    if nuevo:
        perfil=ClientProfile(conversation_id=conv_id,name='',company='',serial='',initial_query=''); db.add(perfil)
    row,d=_datos(db,conv_id)
    if row is None: row=TechnicalIntake(conversation_id=conv_id,payload='{}'); db.add(row)
    # Un solo campo pendiente por turno; conserva el estado en SQLite.
    basicos = {'name', 'serie', 'serial', 'initial_query'}
    pendientes_previos = [k for k in d.get('_pending', []) if k in basicos]
    activo = pendientes_previos[0] if pendientes_previos else next(iter(_pendientes(perfil, d)), None)
    etiquetas = campos(mensaje)
    simple = respuesta_simple(mensaje)
    t = _simple(mensaje)
    sin_dato = _desconocido(mensaje) or t in {
        'no lo tengo', 'no lo se', 'no lo conozco', 'no tengo el dato',
        'no tengo el serial', 'no tengo el sn', 'no conozco el modelo',
        'no tengo esos datos', 'no lo encuentro', 'no tengo a mano', 'no',
        'no tengo el numero de serie', 'no se el numero de serie', 'no tengo serial',
        'no se el serial', 'no se el modelo', 'no tengo el modelo', 'no tengo la referencia',
        'no conozco la referencia', 'no tengo el serial a mano',
    }
    libre = _libre(mensaje) if not simple and not sin_dato else {}
    # No interpretar un nombre o un serial aislado como marca/modelo.
    parece_consulta = _es_consulta(mensaje, libre) if libre or not simple else False
    if activo in {'name','serial'} and not etiquetas and not parece_consulta:
        if not (libre.get('name') or libre.get('company') or libre.get('serial') or (libre.get('marca') and libre.get('serie'))):
            libre = {}
    for k,v in libre.items(): _guardar(perfil,d,k,v)
    for k,v in etiquetas.items(): _guardar(perfil,d,k,v,reemplazar=True)
    if not simple and not etiquetas:
        if sin_dato and activo in {'name','serie','serial'}:
            _omitir(perfil,d,activo)
        elif not sin_dato:
            if activo == 'name' and not (perfil.name or perfil.company) and not parece_consulta and not (libre.get('marca') or libre.get('serie') or libre.get('serial')):
                _guardar(perfil,d,'name',mensaje)
            elif activo == 'serie' and not _modelo_disponible(d) and not parece_consulta:
                _guardar(perfil,d,'serie',mensaje)
            elif activo == 'serial' and not perfil.serial and not parece_consulta and not (libre.get('marca') or libre.get('serie')):
                _guardar(perfil,d,'serial',mensaje)
            elif activo == 'initial_query' and not perfil.initial_query:
                _guardar(perfil,d,'initial_query',mensaje)
            if parece_consulta and not perfil.initial_query:
                _guardar(perfil,d,'initial_query',mensaje)
    if perfil.initial_query:
        if not d.get('tipo_consulta'): d['tipo_consulta'] = _tipo_consulta(perfil.initial_query) or 'otra'
        _completar_datos_explicitos(d,perfil.initial_query)
    faltan = _pendientes(perfil,d)
    if faltan:
        siguiente = faltan[0]
        d['_pending'] = [siguiente]
        row.payload = json.dumps(d,ensure_ascii=False)
        return perfil, BIENVENIDA if nuevo else (simple or _pregunta([siguiente])), None
    d.pop('_pending',None); row.payload=json.dumps(d,ensure_ascii=False)
    perfil.registration_end_id=input_id
    return perfil,None,perfil.initial_query



def guardar_datos_urgentes(db,conv_id,mensaje):
    """Registra datos explicitos sin bloquear riesgo/solicitud humana ni usar IA."""
    valores={**_libre(mensaje),**campos(mensaje)}
    perfil=db.get(ClientProfile,conv_id)
    if not valores: return perfil
    if perfil is None:
        perfil=ClientProfile(conversation_id=conv_id,name='',company='',serial='',initial_query=''); db.add(perfil)
    row,d=_datos(db,conv_id)
    if row is None:
        row=TechnicalIntake(conversation_id=conv_id,payload='{}'); db.add(row)
    if not perfil.initial_query: perfil.initial_query=mensaje[:3500]
    for k,v in valores.items(): _guardar(perfil,d,k,v)
    row.payload=json.dumps(d,ensure_ascii=False)
    return perfil

def datos_soporte(perfil,tecnicos=None):
    return {'nombre':perfil.name if perfil else '', 'empresa':perfil.company if perfil else '', 'serial':perfil.serial if perfil else '', 'datos_tecnicos':{k:v for k,v in (tecnicos or {}).items() if k in ALIASES}}
