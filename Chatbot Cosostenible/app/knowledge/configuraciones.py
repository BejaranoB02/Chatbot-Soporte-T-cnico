"""Consulta estructurada del banco de configuraciones; no utiliza embeddings."""
import hashlib
import json
import re
import unicodedata
from pathlib import Path


def _norm(t):
    return ''.join(c for c in unicodedata.normalize('NFKD', t.lower()) if not unicodedata.combining(c)).replace(',', '.')


def _nums(t, unidad):
    return {float(x) for x in re.findall(r'(?<![a-z0-9])([0-9]+(?:\.[0-9]+)?)\s*'+unidad+r'\b', _norm(t))}


def _match(t, palabra):
    return bool(re.search(r'(?<![a-z0-9])'+re.escape(palabra)+r'(?![a-z0-9])', t))


def _fuente(catalogo, etiqueta, texto):
    return {'id': hashlib.sha256(('configuraciones|'+etiqueta+'|'+texto).encode()).hexdigest()[:20],
            'documento': catalogo['fuente']+' | '+catalogo['hoja']+' | '+etiqueta, 'pagina': None, 'texto': texto}


def _familia(p):
    return _norm(p['inversor'])


def _control(cat, p):
    c=cat['control']; inv=_familia(p)
    keys=['Lectura de tablas','Todos los equipos','Baterías de litio']
    if 'srne 3 kw' in inv: keys+=['SRNE 3 kW – 24 V']
    elif 'srne 3.5 kw' in inv or 'hyp' in inv: keys+=['SRNE 3,5 kW / HYP 5 kW']
    elif 'asp' in inv: keys+=['SRNE ASP 6,5 / 10 kW']
    elif 'greenpoint hf' in inv: keys+=['GreenPoint HF 12 / 24 V']
    return '\n'.join(k+': '+c[k] for k in keys)


def buscar_configuraciones(base: Path, consulta: str, tema: str | None = None):
    """None: consulta no cubierta. Lista: perfil unico o informacion sin valores."""
    actual=_norm(tema or consulta); q=_norm(consulta)
    if not re.search(r'\b(configur\w*|program\w*|parametr\w*|ajust\w*|sbu|sub|uti)\b', actual):
        return None
    if re.search(r'\b(wifi|wi-fi|mppt|paneles|fotovoltaic\w*|alarma|error|inyeccion|exportacion|firmware)\b', actual) and not re.search(r'\b(sbu|sub|uti|bateria|inicial)\b',actual):
        return None
    archivo=base/'configuraciones_luna.json'
    if not archivo.is_file(): return None
    cat=json.loads(archivo.read_text(encoding='utf-8'))
    perfiles=cat['perfiles']; pot=_nums(q,'kw'); cap=_nums(q,'ah'); volts=_nums(q,'v(?:dc)?')
    # La potencia comercial no se confunde con la capacidad de la bateria.
    if len(pot)!=1:
        return [_fuente(cat,'identificacion', 'Catalogo de configuracion: falta identificar la potencia comercial de un unico inversor. No hay valores de parametros disponibles para esta seleccion.')]
    perfiles=[p for p in perfiles if _nums(p['inversor'],'kw')==pot]
    # Identidad del inversor: SRNE vs GreenPoint. Si ambas marcas aparecen,
    # SRNE ASP/HYP o HF/VS permiten distinguir inversor de bateria.
    if _match(q,'asp') or re.search(r'\basp\d',q): perfiles=[p for p in perfiles if 'asp' in _familia(p)]
    elif _match(q,'hyp') or re.search(r'\bhyp\d',q): perfiles=[p for p in perfiles if 'hyp' in _familia(p)]
    elif _match(q,'hf') or re.search(r'\bvs\d+amy\b',q): perfiles=[p for p in perfiles if 'greenpoint hf' in _familia(p)]
    elif _match(q,'srne') and not _match(q,'greenpoint'): perfiles=[p for p in perfiles if 'srne' in _familia(p)]
    elif _match(q,'greenpoint') and not _match(q,'srne'): perfiles=[p for p in perfiles if 'greenpoint' in _familia(p)]
    elif not (_match(q,'srne') or _match(q,'greenpoint')):
        return [_fuente(cat,'identificacion','Falta identificar la marca del inversor. No hay valores de parametros disponibles.')]
    if not perfiles: return None
    # Una marca de inversor distinta nunca debe heredar un perfil de esta base.
    if re.search(r'\b(saj|solax|goodwe|deye|growatt|tsun|techfine|victron|huawei)\b',q): return None
    if len(cap)>1:
        return [_fuente(cat,'seleccion de perfil','Hay varias capacidades de bateria en la consulta. Confirma la bateria actual; no hay valores de parametros disponibles.')]
    if cap: perfiles=[p for p in perfiles if _nums(p['bateria'],'ah') & cap]
    # Referencias de bateria: no usar una coincidencia parcial de ES-BOX12
    # para elegir PLUS o MAX; capacidad y variante deben concordar.
    refs={r for r in ['gp-5120-rt','gp-10240-rt','ess-5120-ks12','es-box12','sr-se05b','sr-se10b','sr-se16b-pro'] if _match(q,r)}
    if refs:
        perfiles=[p for p in perfiles if any(_match(_norm(p['bateria']),r) for r in refs)]
        if _match(q,'plus'): perfiles=[p for p in perfiles if _match(_norm(p['bateria']),'plus')]
        if _match(q,'max'): perfiles=[p for p in perfiles if _match(_norm(p['bateria']),'max')]
    elif _match(q,'rack'): perfiles=[p for p in perfiles if 'rack' in _norm(p['bateria']) or 'gp-5120-rt' in _norm(p['bateria']) or 'gp-10240-rt' in _norm(p['bateria']) or 'ess-5120-ks12' in _norm(p['bateria'])]
    elif _match(q,'modular'): perfiles=[p for p in perfiles if 'modular' in _norm(p['bateria']) or 'es-box12' in _norm(p['bateria']) or 'sr-se' in _norm(p['bateria'])]
    # Si se indico GP/GreenPoint como bateria, excluir baterias SRNE SE.
    if not refs and re.search(r'\b(?:bateria(?:s)? (?:de )?(?:greenpoint|gp)|(?:greenpoint|gp)\s+\d+(?:\.\d+)?\s*v)\b',q):
        perfiles=[p for p in perfiles if 'sr-se' not in _norm(p['bateria'])]
    if not refs and re.search(r'\b(?:bateria(?:s)? (?:de )?srne|srne se)\b',q):
        perfiles=[p for p in perfiles if 'sr-se' in _norm(p['bateria'])]
    # Solo voltajes claramente asociados a bateria; el mismo mensaje puede
    # incluir la tension nominal del inversor.
    if volts:
        compatibles=[p for p in perfiles if (_nums(p['bateria'],'v') or _nums(p['inversor'],'v')) & volts]
        perfiles=compatibles
    modes={m for m in ['sbu','sub','sol','uti'] if _match(q,m)}
    if len(modes)==1:
        m=next(iter(modes)); perfiles=[p for p in perfiles if _match(_norm(p['modo']),m) or (m in {'sol','sub'} and (_match(_norm(p['modo']),'sol') or _match(_norm(p['modo']),'sub')))]
    sin=bool(re.search(r'\b(solo (?:carga )?solar|sin (?:carga (?:de|desde) )?red|red deshabilitada|red deshabilitado)\b',q))
    con=bool(re.search(r'\b(con (?:carga (?:de|desde) )?red|solar y red|red habilitada|red habilitado|carga (?:de|desde) red habilitada)\b',q))
    if sin != con:
        perfiles=[p for p in perfiles if (bool(re.search(r'deshabilitad[oa]|solo carga solar|sin red electrica',_norm(p['modo']))) if sin else bool(re.search(r'(?<!des)habilitad[oa]|carga red con prioridad|sin paneles solares',_norm(p['modo']))))]
    # No seleccionar una bateria solo por capacidad. Se requiere referencia
    # o marca/tipo y tension; tampoco adivinar el modo.
    bateria_descrita=bool(len(refs)==1 or (not refs and cap and volts and re.search(r'\b(?:bateria(?:s)? (?:de )?(?:greenpoint|gp|srne)|(?:greenpoint|gp)\s+\d+(?:\.\d+)?\s*v|srne se)\b',q)))
    if sin and con: bateria_descrita=False
    if 'es-box12' in refs and not (_match(q,'plus') or _match(q,'max')) and perfiles and any('plus' in _norm(p['bateria']) or 'max' in _norm(p['bateria']) for p in perfiles):
        bateria_descrita=False
    if len(perfiles)!=1 or not bateria_descrita or len(modes)!=1:
        equipos=sorted({p['inversor'] for p in perfiles}); baterias=sorted({p['bateria'] for p in perfiles}); modos=sorted({p['modo'] for p in perfiles})
        texto='Seleccion de configuracion incompleta o ambigua. No se han recuperado valores de parametros.\n'
        texto+='Equipos compatibles con la busqueda: '+('; '.join(equipos) or 'ninguno')+'\n'
        texto+='Baterias candidatas: '+('; '.join(baterias[:20]) or 'ninguna')+'\n'
        texto+='Modos candidatos: '+('; '.join(modos) or 'ninguno')
        return [_fuente(cat,'seleccion de perfil',texto)]
    p=perfiles[0]; texto=f"Inversor: {p['inversor']}\nBateria: {p['bateria']}\nModo: {p['modo']}\nCeldas: {p['rango']}\n"
    texto+='Control tecnico: '+_control(cat,p)+'\n'
    if p['bloqueado']:
        texto+='Perfil con restriccion documental pendiente. Valores no disponibles para entrega automatica.'
    else:
        texto+='Valores documentados (orientativos; verificar compatibilidad antes de aplicar):\n'
        for x in p['parametros']:
            k=x['parametro']
            if 'asp' in _familia(p) and k.isdigit() and int(k)>=63: continue
            texto+=f"Parametro {k}: {x['valor']} ({x['celda']})"+(' [personalizado]' if x['personalizado'] else '')+'\n'
        if p['notas']: texto+='Notas: '+'; '.join(p['notas'])+'\n'
        if 'asp' in _familia(p): texto+='Parametros 63 en adelante: no disponibles para entrega automatica; requieren revision tecnica.'
    return [_fuente(cat,p['rango'],texto)]


def buscar_comunicacion(base: Path, consulta: str, tema: str | None = None):
    """Recupera parametros BMS comunes a perfiles compatibles, no una configuracion completa.

    No selecciona un modo de carga por defecto ni modifica ajustes ajenos a BMS.
    """
    q = _norm(consulta)
    actual = _norm(tema or consulta)
    bms = bool(re.search(r'\b(?:bms|comunicaci\w*|protocol\w*|rs485|can|wow)\b',actual))
    # Error 58 documentado para la serie ASP, no universal a todas las marcas.
    if re.search(r'\b(?:error|alarma)\s*[:#-]?\s*58\b',actual) and _match(q,'srne') and _match(q,'asp'):
        bms = True
    if not bms: return None
    archivo=base/'configuraciones_luna.json'
    if not archivo.is_file(): return None
    cat=json.loads(archivo.read_text(encoding='utf-8'))
    pot=_nums(q,'kw')
    if len(pot)!=1 or not (_match(q,'srne') and _match(q,'asp')): return None
    # Esta primera regla se limita a la familia cuyo significado y parametros
    # se han cotejado. No traslada numeros de parametros a otras series.
    perfiles=[p for p in cat['perfiles'] if 'srne asp' in _familia(p) and _nums(p['inversor'],'kw')==pot]
    if not perfiles: return None
    refs=[r for r in ('gp-5120-rt','ess-5120-ks12','gp-10240-rt','es-box12','sr-se05b','sr-se10b','sr-se16b-pro') if _match(q,r)]
    if refs:
        if len(refs)!=1: return None
        perfiles=[p for p in perfiles if _match(_norm(p['bateria']),refs[0])]
        if refs[0]=='es-box12':
            perfiles=[p for p in perfiles if _match(_norm(p['bateria']),'plus')==_match(q,'plus') and _match(_norm(p['bateria']),'max')==_match(q,'max')]
    elif re.search(r'\bgreen\s*point\b',q) and _match(q,'rack'):
        # Las referencias rack se identifican expresamente en Control tecnico.
        perfiles=[p for p in perfiles if any(_match(_norm(p['bateria']),r) for r in ('gp-5120-rt','ess-5120-ks12','gp-10240-rt'))]
    else: return None
    cap=_nums(q,'ah')
    if len(cap)>1: return None
    if cap: perfiles=[p for p in perfiles if _nums(p['bateria'],'ah') & cap]
    if not perfiles: return None
    nombres=sorted({p['bateria'] for p in perfiles})
    encabezado='Inversor: '+perfiles[0]['inversor']+'\nBaterias candidatas: '+'; '.join(nombres)+'\n'
    if any(p['bloqueado'] for p in perfiles):
        return [_fuente(cat,'comunicacion BMS restringida',encabezado+'Hay perfiles restringidos. No entregar valores sin revision tecnica.')]
    # Solo entregar los valores identicos en TODAS las combinaciones candidatas.
    # No es necesario saber SBU/SOL/UTI para revisar parametros invariantes.
    claves=('08','32','33','39')
    comunes={}
    for k in claves:
        registros=[[x for x in p['parametros'] if x['parametro']==k] for p in perfiles]
        if not all(len(r)==1 for r in registros): continue
        valores={r[0]['valor'] for r in registros}
        if len(valores)==1 and next(iter(valores)).lower() not in {'n/a','no mover','defecto'}:
            comunes[k]=(next(iter(valores)),[r[0]['celda'] for r in registros])
    if not all(k in comunes for k in ('32','33')):
        return [_fuente(cat,'comunicacion BMS: seleccion',encabezado+'Los parametros de interfaz/protocolo no son comunes. Confirma referencia de bateria antes de recomendar valores.')]
    texto=encabezado+'Parametros de comunicacion comunes a '+str(len(perfiles))+' perfiles de las tablas. No son una configuracion completa. No cambiar el modo de funcionamiento para resolver esta alarma.\n'
    for k,(valor,celdas) in comunes.items():
        texto+=f'Parametro {k}: {valor}. Celdas: '+', '.join(celdas)+'\n'
    texto+='Rangos de origen: '+', '.join(p['rango'] for p in perfiles)+'\n'
    texto+='Control tecnico: '+_control(cat,perfiles[0])+'\nNo recomendar cambios en parametros 63 en adelante. Verificar la referencia real, cableado, interfaz y compatibilidad de firmware antes de aplicar; los valores no prueban por si solos la compatibilidad fisica.'
    return [_fuente(cat,'comunicacion BMS: parametros comunes',texto)]
