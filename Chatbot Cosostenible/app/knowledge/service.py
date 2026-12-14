"""Indice lexical persistente de documentos aprobados. Sin llamadas a API."""
import hashlib
import json
import re
import sqlite3
import threading
import unicodedata
from contextlib import closing
from pathlib import Path

from app.core.config import settings

STOP = set("a al algo ante como con cual cuales cuando de del desde donde el ella en es esa ese eso esta este estos falta hay la las le lo los me mi mis muy necesito no nos o para pero por porque que quien se si sin sobre son su sus te tiene tengo tu tus un una unos y ya ayuda favor hola buenas buenos dias tardes noches equipo inversor bateria consulta problema".split())
_lock = threading.RLock()


def normalizar(texto: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", texto.lower()) if not unicodedata.combining(ch))


def tokens(texto: str) -> set[str]:
    texto = normalizar(texto).replace("_", " ")
    return {t for t in re.findall(r"[a-z0-9]+(?:[-.][a-z0-9]+)*", texto) if len(t) > 1 and t not in STOP}


def referencias(texto: str) -> set[str]:
    return {
        t for t in tokens(texto)
        if len(t) >= 4 and re.search(r"[a-z]", t) and re.search(r"\d", t)
        and not re.fullmatch(r"\d+(?:\.\d+)?(?:v|vac|vdc|w|kw|kwh|a|ah|hz|mm2|va|kva|wh|ma|mv|h|ms|s|c|mm|cm|m)", t)
        and not re.fullmatch(r"(?:e|f|err|error|alarm|alarma)[-_.]?\d+", t)
    }


def _partes(texto: str, tamano: int = 1800):
    texto = re.sub(r"[ \t]+", " ", texto).strip()
    for inicio in range(0, len(texto), tamano - 200):
        parte = texto[inicio:inicio + tamano].strip()
        if parte:
            yield parte


def _codificar(termino):
    # Conserva referencias con puntos y guiones como terminos exactos en FTS5.
    return "t" + termino.encode("utf-8").hex()


def _terminos(texto):
    return " ".join(_codificar(t) for t in sorted(tokens(texto)))


def _base():
    base = Path(settings.KNOWLEDGE_DIR).resolve()
    base.mkdir(parents=True, exist_ok=True)
    return base


def _abrir(base):
    conn = sqlite3.connect(base / ".indice_conocimiento.sqlite3", timeout=120)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=120000")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS documentos (
                nombre TEXT PRIMARY KEY, mtime INTEGER NOT NULL,
                tamano INTEGER NOT NULL, fragmentos INTEGER NOT NULL,
                avisos TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS modelos (
                documento TEXT NOT NULL, modelo TEXT NOT NULL,
                PRIMARY KEY (documento, modelo)
            );
            CREATE INDEX IF NOT EXISTS modelos_por_modelo ON modelos(modelo, documento);
            CREATE TABLE IF NOT EXISTS fragmentos (
                id TEXT PRIMARY KEY, documento TEXT NOT NULL, pagina INTEGER,
                texto TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS fragmentos_por_doc ON fragmentos(documento);
            CREATE VIRTUAL TABLE IF NOT EXISTS busqueda USING fts5(
                nombre_tokens, texto_tokens, content='', tokenize='unicode61'
            );
        """)
        return conn
    except Exception:
        conn.close()
        raise


def _borrar(conn, nombre):
    # FTS5 contentless requiere los terminos originales para borrar una fila.
    nombre_tokens = _terminos(nombre)
    cursor = conn.execute("SELECT rowid, texto FROM fragmentos WHERE documento=?", (nombre,))
    for fila in cursor:
        conn.execute("INSERT INTO busqueda(busqueda,rowid,nombre_tokens,texto_tokens) VALUES('delete',?,?,?)",
                     (fila['rowid'], nombre_tokens, _terminos(fila['texto'])))
    conn.execute("DELETE FROM fragmentos WHERE documento=?", (nombre,))
    conn.execute("DELETE FROM modelos WHERE documento=?", (nombre,))
    conn.execute("DELETE FROM documentos WHERE nombre=?", (nombre,))


def _paginas(archivo, avisos):
    if archivo.suffix.lower() != ".pdf":
        yield None, archivo.read_text(encoding="utf-8-sig")
        return
    import pymupdf
    # Los errores de apertura se reportan por documento; los de pagina no
    # impiden extraer las paginas siguientes. No se realiza OCR automatico.
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    pymupdf.TOOLS.mupdf_warnings(reset=True)
    vacias = 0
    try:
        with pymupdf.open(archivo) as lector:
            if lector.needs_pass:
                raise ValueError("PDF protegido")
            for i in range(len(lector)):
                try:
                    texto = lector[i].get_text("text", sort=True).strip()
                    if texto:
                        yield i + 1, texto
                    else:
                        vacias += 1
                except Exception as error:
                    avisos.append(f"pagina {i+1}: {type(error).__name__}")
        if vacias:
            avisos.append(f"{vacias} paginas sin texto extraible (posible OCR).")
    finally:
        if pymupdf.TOOLS.mupdf_warnings(reset=True):
            avisos.append("PDF con advertencias internas; verificar calidad del texto.")


def _indexar_archivo(conn, archivo, nombre, stat):
    avisos, modelos, cantidad = [], referencias(nombre), 0
    nombre_tokens = _terminos(nombre)
    _borrar(conn, nombre)
    # Un documento parcialmente legible conserva las paginas recuperadas.
    # Si falla SQLite, se propaga el error y se revierte la transaccion.
    try:
        for pagina, texto in _paginas(archivo, avisos):
            modelos.update(referencias(texto))
            for indice, parte in enumerate(_partes(texto)):
                ident = hashlib.sha256(f"{nombre}|{pagina}|{indice}|{parte}".encode()).hexdigest()[:20]
                cursor = conn.execute("INSERT INTO fragmentos(id,documento,pagina,texto) VALUES(?,?,?,?)",
                                      (ident, nombre, pagina, parte))
                conn.execute("INSERT INTO busqueda(rowid,nombre_tokens,texto_tokens) VALUES(?,?,?)",
                             (cursor.lastrowid, nombre_tokens, _terminos(parte)))
                cantidad += 1
    except sqlite3.Error:
        raise
    except Exception as error:
        avisos.append(f"no se pudo completar la lectura ({type(error).__name__}).")
    if not cantidad:
        avisos.append("sin texto indexado; revisar archivo, proteccion u OCR.")
    conn.executemany("INSERT INTO modelos(documento,modelo) VALUES(?,?)",
                     ((nombre, m) for m in sorted(modelos)))
    conn.execute("INSERT INTO documentos VALUES(?,?,?,?,?)",
                 (nombre, stat.st_mtime_ns, stat.st_size, cantidad, json.dumps(avisos, ensure_ascii=False)))
    return cantidad, avisos


def indexar_documentos(progreso=None, reindexar=False):
    """Actualiza solo archivos nuevos/modificados; devuelve estadisticas sin leer todos los fragmentos."""
    base = _base()
    with _lock, closing(_abrir(base)) as conn:
        archivos = []
        for p in sorted(base.rglob('*')):
            if p.suffix.lower() not in {'.pdf', '.txt', '.md'} or p.name.lower() == 'readme.md':
                continue
            if p.is_file() and p.resolve().is_relative_to(base):
                archivos.append((p.relative_to(base).as_posix(), p))
        presentes = {nombre for nombre, _ in archivos}
        existentes = {r['nombre']: (r['mtime'], r['tamano']) for r in conn.execute('SELECT nombre,mtime,tamano FROM documentos')}
        nuevos = reutilizados = eliminados = 0
        for nombre in sorted(existentes.keys() - presentes):
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                if not (base / nombre).is_file():
                    _borrar(conn, nombre)
                    eliminados += 1
        for i, (nombre, archivo) in enumerate(archivos, 1):
            try:
                stat = archivo.stat()
            except FileNotFoundError:
                continue
            firma = (stat.st_mtime_ns, stat.st_size)
            if not reindexar and existentes.get(nombre) == firma:
                reutilizados += 1
                continue
            if progreso:
                progreso(f'[{i}/{len(archivos)}] Leyendo: {nombre}')
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                previo = conn.execute('SELECT mtime,tamano FROM documentos WHERE nombre=?', (nombre,)).fetchone()
                if not reindexar and previo is not None and tuple(previo) == firma:
                    reutilizados += 1
                    continue
                cantidad, avisos = _indexar_archivo(conn, archivo, nombre, stat)
                nuevos += 1
            if progreso:
                progreso(f'  -> {cantidad} fragmentos; {len(avisos)} avisos')
        filas = conn.execute('SELECT nombre,fragmentos,avisos FROM documentos ORDER BY nombre').fetchall()
        avisos = [f"{r['nombre']}: {a}" for r in filas for a in json.loads(r['avisos'])]
        return {'documentos': sum(r['fragmentos'] > 0 for r in filas),
                'fragmentos': sum(r['fragmentos'] for r in filas),
                'archivos': len(filas), 'sin_texto': sum(r['fragmentos'] == 0 for r in filas),
                'avisos': avisos, 'actualizados': nuevos, 'reutilizados': reutilizados,
                'eliminados': eliminados, 'indice': str(base / '.indice_conocimiento.sqlite3')}


def cargar_documentos() -> tuple[list[dict], list[str], int]:
    """Compatibilidad con consumidores anteriores; no usar en health o arranque."""
    resumen = indexar_documentos()
    with closing(_abrir(_base())) as conn:
        modelos = {}
        for r in conn.execute('SELECT documento,modelo FROM modelos'):
            modelos.setdefault(r['documento'], set()).add(r['modelo'])
        chunks = []
        for r in conn.execute('SELECT id,documento,pagina,texto FROM fragmentos'):
            item = dict(r)
            item['_tokens'] = tokens(item['documento'] + ' ' + item['texto'])
            item['_modelos'] = modelos.get(item['documento'], set())
            chunks.append(item)
    return chunks, resumen['avisos'], resumen['documentos']


# Vocabulario de consulta: solo expande la busqueda, no aporta hechos tecnicos.
_MARCAS = {'srne', 'greenpoint', 'solax', 'saj', 'goodwe', 'tsun', 'techfine', 'inhenergy', 'anern', 'belttt', 'felicity', 'poojin', 'deye', 'growatt', 'victron', 'sungrow', 'huawei', 'must', 'epever'}
_SERIES = {'asp', 'hesp', 'asf', 'hfp', 'hf', 'aelio', 'trene', 'r6', 'r5', 'h2', 'hs160', 'chs2'}
_TEMAS = (
    (r'\b(?:panel\w*|fotovolta\w*|mppt\w*|pv|voc|vmp|isc|imp|string\w*|solar\w*)\b',
     'mppt voc vmp isc imp pv photovoltaic fotovoltaica fotovoltaico panel paneles solar strings string tension voltaje voltage corriente current potencia power entrada input rango range maximo maxima maximum rated specifications especificaciones parametros',
     'mppt voc vmp isc imp pv solar photovoltaic fotovoltaica fotovoltaico strings string'),
    (r'\b(?:bms|can|rs485|rs-485|comunicaci\w*|protocol\w*)\b',
     'bms can rs485 rs-485 comunicacion communication protocolo protocol pylontech lithium litio',
     'bms can rs485 rs-485 comunicacion communication protocolo protocol'),
    (r'\b(?:alarma\w*|error\w*|fault\w*|alarm\w*|fall[ao]\w*)\b',
     'alarma alarm alarmas error errores fault faults failure codigo code troubleshooting falla',
     'alarma alarm alarmas error errores fault faults codigo code troubleshooting'),
    (r'\b(?:carga\w*|descarga\w*|bateria\w*|battery|charging|charge|soc)\b',
     'bateria baterias battery batteries carga charging charge descarga discharge corriente current amperios soc',
     'bateria baterias battery batteries charging charge descarga discharge corriente current soc'),
    (r'\b(?:configur\w*|parametr\w*|ajust\w*|setting\w*|setup|program\w*)\b',
     'configuracion configurar parametros parametro ajustes ajuste settings setting setup programming menu display pantalla',
     'configuracion parametros parametro ajustes settings setting setup programming menu'),
)


def _potencias(texto):
    # Normaliza 10 kW, 10KW, 6,5 kW y nombres de ficha como "6 5K".
    texto = normalizar(texto)
    valores = {float(a.replace(',', '.').replace(' ', '.')) for a in re.findall(
        r'(?<![a-z0-9])([0-9]+(?:[., ][0-9]+)?)\s*k(?:w)?\b', texto)}
    # 10000 W is a useful alternate rating; do not confuse 630 W panels.
    valores.update(float(a.replace(',', '.')) / 1000 for a in re.findall(
        r'(?<![a-z0-9])([0-9]+(?:[.,][0-9]+)?)\s*w\b', texto) if float(a.replace(',', '.')) >= 1000)
    return valores


def _tema(consulta):
    texto = normalizar(consulta)
    expansion, fuertes = set(), set()
    for patron, palabras, importantes in _TEMAS:
        if re.search(patron, texto):
            expansion.update(tokens(palabras))
            fuertes.update(tokens(importantes))
    return expansion, fuertes


def _modelos_consulta(texto):
    return {m for m in referencias(texto) if not re.fullmatch(
        r'(?:mppt|pv|string|rs|can|soc|bms|ip|ac|dc)[-_.]?\d+[a-z]*', m)}


def _buscar_manuales(consulta: str, limite: int = 4, *, tema: str | None = None) -> list[dict]:
    consulta_tokens, modelos = tokens(consulta), _modelos_consulta(consulta)
    if not consulta_tokens or limite <= 0:
        return []
    actuales = tokens(tema if tema is not None else consulta)
    expansion, fuertes = _tema(tema if tema is not None else consulta)
    marcas, series = consulta_tokens & _MARCAS, consulta_tokens & _SERIES
    series |= {serie for serie in _SERIES if len(serie) >= 3 and any(re.match(re.escape(serie) + r"\d", m) for m in modelos)}
    potencias = _potencias(consulta)
    # Solo tratar la potencia como identificador si hay una unica potencia y
    # una marca/serie/referencia. No mezclar potencias de paneles y del equipo.
    potencia = next(iter(potencias)) if len(potencias) == 1 and (marcas or series or modelos) else None
    identidad = marcas | series | modelos
    tema_tokens = (actuales - identidad) | expansion
    # Quita unidades de potencia de los terminos de tema, no de la identidad.
    tema_tokens = {t for t in tema_tokens if not re.fullmatch(r'\d+(?:\.\d+)?(?:kw|k|w|kva|va)?', t)}
    codigos = _codigos_alarma(tema if tema is not None else consulta)
    tema_tokens.update(c for c in codigos if len(c) > 1)
    # Unicamente terminos codificados: el usuario no introduce sintaxis FTS.
    total = consulta_tokens | expansion | series
    consulta_fts = ' OR '.join(_codificar(t) for t in sorted(total)[:160])
    if tema_tokens:
        tema_fts = ' OR '.join(_codificar(t) for t in sorted(tema_tokens)[:160])
        consulta_fts = f'({consulta_fts}) AND texto_tokens : ({tema_fts})'
    with closing(_abrir(_base())) as conn:
        nombres = [r['nombre'] for r in conn.execute('SELECT nombre FROM documentos WHERE fragmentos > 0') if not _es_banco(r['nombre'])]
        # La ruta da contexto; la potencia del nombre manda sobre la carpeta.
        if marcas:
            nombres = [n for n in nombres if tokens(n) & marcas]
        if potencia is not None:
            nombres = [n for n in nombres if not _potencias(Path(n).stem) or potencia in _potencias(Path(n).stem)]
        exactos = set()
        if modelos:
            canon = lambda t: re.sub(r"[^a-z0-9]", "", normalizar(t))
            claves = {canon(m) for m in modelos}
            exactos = {r['documento'] for r in conn.execute('SELECT documento,modelo FROM modelos') if canon(r['modelo']) in claves}
            exactos.intersection_update(nombres)
        if series:
            nombres = [n for n in nombres if n in exactos or tokens(n) & series or any(
                re.match(re.escape(serie) + r"\d", t) for serie in series for t in tokens(n))]
        elif modelos:
            # Sin una familia reconocida, no atribuir especificaciones de
            # otro modelo desconocido. Si solo coincide marca, se aclara.
            nombres = [n for n in nombres if n in exactos]
        if not nombres:
            return []
        # Tabla temporal evita el limite de parametros al crecer el catalogo.
        conn.execute('CREATE TEMP TABLE permitidos(nombre TEXT PRIMARY KEY)')
        conn.executemany('INSERT INTO permitidos VALUES (?)', ((n,) for n in nombres))
        filas = conn.execute('''SELECT f.id,f.documento,f.pagina,f.texto,bm25(busqueda,0.2,1.0) AS relevancia
            FROM busqueda JOIN fragmentos f ON f.rowid=busqueda.rowid
            JOIN permitidos p ON p.nombre=f.documento
            WHERE busqueda MATCH ? ORDER BY relevancia LIMIT ?''',
            (consulta_fts, max(240, min(limite, 100) * 40))).fetchall()
    candidatos = []
    for fila in filas:
        item = dict(fila)
        rank = item.pop('relevancia')
        cuerpo = tokens(item['texto'])
        nombre = tokens(Path(item['documento']).stem)
        ruta = tokens(item['documento'])
        comunes = consulta_tokens & (cuerpo | ruta)
        if not comunes and not (expansion & cuerpo and identidad & ruta):
            continue
        if fuertes and not (fuertes & cuerpo):
            continue
        # El tema del ultimo mensaje pesa mas que palabras de turnos anteriores.
        # Una coincidencia de referencia en el nombre del archivo pesa mas que
        # una coincidencia en el nombre de la carpeta.
        score = (4 * len(fuertes & cuerpo) + 2 * len(tema_tokens & cuerpo)
                 + 2 * len(actuales & cuerpo) + len(consulta_tokens & cuerpo)
                 + 5 * len(identidad & nombre) + 2 * len(identidad & ruta))
        if potencia is not None and potencia in _potencias(Path(item['documento']).stem):
            score += 12
        if fuertes & {'mppt', 'voc', 'fotovoltaica'}:
            texto = normalizar(item['texto'])
            magnitudes = len(re.findall(r'\b\d+(?:[.,]\d+)?\s*(?:vdc|v|adc|a|kw|w)\b', texto))
            indicadores = len(re.findall(r'\b(?:maxim\w*|max\.?|rango|range|rated|nominal|especificaciones|specifications|limite\w*)\b', texto))
            score += min(30, 3 * magnitudes) + min(18, 3 * indicadores)
            if re.search(r'(?:entrada|input)\s+(?:solar|pv|fotovoltaic\w*)|(?:solar|pv|fotovoltaic\w*)\s+(?:input|entrada)', texto):
                score += 12
        if item['documento'] in exactos:
            score += 8
        if codigos:
            score += 35 * len(codigos & cuerpo) + 50 * len(codigos & _codigos_alarma(item['texto']))
        if score >= 2:
            candidatos.append((score, rank, item))
    candidatos.sort(key=lambda x: (-x[0], x[1], x[2]['documento'], x[2]['pagina'] or 0, x[2]['id']))
    # Evita devolver varios fragmentos solapados de la misma pagina cuando hay
    # otras paginas relevantes. Conserva el contrato id/documento/pagina/texto.
    salida, repetidos, vistos = [], [], set()
    for _, _, item in candidatos:
        clave = (item['documento'], item['pagina'])
        if item['pagina'] is not None and clave in vistos:
            repetidos.append(item)
        else:
            salida.append(item)
            vistos.add(clave)
    seleccion = (salida + repetidos)[:min(limite, 100)]
    with closing(_abrir(_base())) as conn:
        for item in seleccion:
            if item['pagina'] is None:
                continue
            partes = [r['texto'] for r in conn.execute(
                'SELECT texto FROM fragmentos WHERE documento=? AND pagina=? ORDER BY rowid',
                (item['documento'], item['pagina']))]
            if sum(map(len, partes)) + len(partes) <= 6000:
                item['texto'] = '\n'.join(partes)
            else:
                item['texto'] = (item['texto'] + '\n' + '\n'.join(t for t in partes if t != item['texto']))[:6000]
    return seleccion


# Fuente de primer nivel: preguntas frecuentes aprobadas por el equipo tecnico.
def _es_banco(nombre: str) -> bool:
    titulo = re.sub(r"[^a-z0-9]+", " ", normalizar(Path(nombre).stem)).strip()
    return bool(re.fullmatch(r"banco de preguntas y respuestas del chatbot(?: (?:copia|copy|version|v|\d+))*", titulo))


def _codigos_alarma(texto):
    """Codigos explicitos; nunca deducir una alarma de la potencia o serial."""
    return {m.group(1) for m in re.finditer(
        r"\b(?:error|alarma|alarm|fault|fallo|codigo(?: de error)?)\s*[:#-]?\s*([ef]?\d{1,4})\b",
        normalizar(texto))}


def _buscar_banco(consulta: str, limite: int, tema: str | None = None) -> list[dict]:
    if limite <= 0:
        return []
    actual = tema if tema is not None else consulta
    actuales = tokens(actual)
    identidad = (tokens(consulta) & (_MARCAS | _SERIES)) | _modelos_consulta(consulta)
    codigos = _codigos_alarma(actual)
    # Conserva el codigo como termino obligatorio en preguntas de alarma.
    # Se consultan tambien formatos E21/F21; el texto debe confirmar su aplicabilidad.
    variantes = {v for c in codigos for v in (c, c.lstrip('ef'), 'e'+c.lstrip('ef'), 'f'+c.lstrip('ef'))}
    relevantes = {t for t in actuales - identidad if not re.fullmatch(
        r"\d+(?:[.,]\d+)?(?:kw|k|w|kva|va|v|a|ah)?", t)}
    _, fuertes = _tema(actual)
    terminos = relevantes | fuertes | variantes
    if not terminos:
        return []
    expresion = 'texto_tokens : (' + ' OR '.join(_codificar(t) for t in sorted(terminos)[:160]) + ')'
    if variantes and all(len(v) > 1 for v in variantes):
        expresion += ' AND texto_tokens : (' + ' OR '.join(_codificar(v) for v in sorted(variantes)) + ')'
    with closing(_abrir(_base())) as conn:
        nombres = [r['nombre'] for r in conn.execute('SELECT nombre FROM documentos WHERE fragmentos > 0') if _es_banco(r['nombre'])]
        if not nombres:
            return []
        conn.execute('CREATE TEMP TABLE bancos(nombre TEXT PRIMARY KEY)')
        conn.executemany('INSERT INTO bancos VALUES (?)', ((n,) for n in nombres))
        filas = conn.execute('''SELECT f.id,f.documento,f.pagina,f.texto,bm25(busqueda,0.0,1.0) AS relevancia
            FROM busqueda JOIN fragmentos f ON f.rowid=busqueda.rowid
            JOIN bancos b ON b.nombre=f.documento
            WHERE busqueda MATCH ? ORDER BY relevancia LIMIT 200''', (expresion,)).fetchall()
    candidatos = []
    for fila in filas:
        item = dict(fila)
        rank = item.pop('relevancia')
        cuerpo = tokens(item['texto'])
        directos = relevantes & cuerpo
        tematicos = fuertes & cuerpo
        exactos = _codigos_alarma(item['texto'])
        coincide = bool(variantes & cuerpo or codigos & exactos)
        if codigos and not coincide:
            continue
        if not codigos and not directos and len(tematicos) < 2:
            continue
        score = (5 * len(directos) + 2 * len(tematicos) + 12 * len(identidad & cuerpo)
                 + 50 * len(codigos & exactos) + 20 * len(variantes & cuerpo))
        candidatos.append((score, rank, item))
    candidatos.sort(key=lambda x: (-x[0], x[1], x[2]['id']))
    salida = []
    paginas_vistas = set()
    # Evita gastar el cupo en varios fragmentos de la misma pagina.
    # Prioriza la pregunta exacta sobre texto general que solo menciona la alarma.
    for _, _, item in candidatos:
        clave = (item['documento'], item['pagina'])
        if item['pagina'] is not None and clave in paginas_vistas:
            continue
        paginas_vistas.add(clave)
        salida.append(item)
        if len(salida) >= limite:
            break
    # Mantiene juntas pregunta y respuesta cuando se extrajeron de una misma pagina.
    with closing(_abrir(_base())) as conn:
        for item in salida:
            if item['pagina'] is None:
                continue
            partes = [r['texto'] for r in conn.execute(
                'SELECT texto FROM fragmentos WHERE documento=? AND pagina=? ORDER BY rowid',
                (item['documento'], item['pagina']))]
            if sum(map(len, partes)) + len(partes) <= 6000:
                item['texto'] = '\n'.join(partes)
    return salida


def buscar_documentos(consulta: str, limite: int = 4, *, tema: str | None = None) -> list[dict]:
    """Consulta el banco primero y conserva espacio para verificar los manuales."""
    if limite <= 0 or not tokens(consulta):
        return []
    indexar_documentos()
    from app.knowledge.configuraciones import buscar_configuraciones, buscar_comunicacion
    comunicacion = buscar_comunicacion(_base(), consulta, tema)
    if comunicacion is not None:
        # Conservar banco y manual junto a la tabla; no devolver una seleccion
        # de configuracion completa como unica fuente para una alarma BMS.
        banco = _buscar_banco(consulta, min(2, max(0, limite - 1)), tema)
        fuentes = (banco + comunicacion)[:limite]
        restantes = limite - len(fuentes)
        if restantes > 0:
            inv = comunicacion[0]['texto'].split('\n',1)[0]
            fuentes += _buscar_manuales(inv + ' ' + (tema or 'BMS comunicacion protocolo'), restantes, tema=tema)
        return fuentes[:limite]
    configuraciones = buscar_configuraciones(_base(), consulta, tema)
    if configuraciones is not None:
        return configuraciones[:limite]
    banco = _buscar_banco(consulta, min(2, max(1, limite // 3)), tema)
    manuales = _buscar_manuales(consulta, limite - len(banco), tema=tema)
    return banco + manuales
