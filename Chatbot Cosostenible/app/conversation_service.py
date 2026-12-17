"""Flujo comun para la web y WhatsApp: historial, fuentes y casos humanos."""
import asyncio
import json
import logging
import re
from contextlib import asynccontextmanager
from uuid import uuid4
from datetime import timedelta

from fastapi import HTTPException
from openai import APIError
from pydantic import ValidationError
from sqlalchemy import select

from app.core.config import settings
from app.db.database import SessionLocal, utcnow
from app.db.models import Conversation, Message, SupportCase, ClientProfile, TechnicalIntake, ChatContext, WebhookEvent
from app.registro import registrar, respuesta_simple, datos_tecnicos, texto_tecnico, guardar_datos_urgentes, contexto_tecnico
from app.knowledge.service import buscar_documentos, normalizar, referencias, _modelos_consulta, _tema, _SERIES
from app.openai_client import ErrorConfiguracionOpenAI
from app.openai_service import ErrorRespuestaOpenAI, responder_openai
from app.schemas import ConsultaChat, FuenteChat, RespuestaChat

log = logging.getLogger("chatbot")
_locks: dict[str, tuple[asyncio.Lock, int]] = {}


@asynccontextmanager
async def _turno(clave):
    lock, usuarios = _locks.get(clave, (asyncio.Lock(), 0))
    _locks[clave] = (lock, usuarios + 1)
    try:
        async with lock:
            yield
    finally:
        lock, usuarios = _locks[clave]
        if usuarios <= 1:
            _locks.pop(clave, None)
        else:
            _locks[clave] = (lock, usuarios - 1)


def _caso_activo(db, conversation_id):
    return db.scalars(select(SupportCase).where(
        SupportCase.conversation_id == conversation_id,
        SupportCase.state.in_(["open", "in_progress"]),
    ).order_by(SupportCase.id.desc())).first()


def _crear_o_buscar(db, consulta, canal, cliente):
    if consulta.conversacion_id:
        conversacion = db.get(Conversation, consulta.conversacion_id)
        if (conversacion is None or conversacion.client_id != cliente
                or conversacion.channel != canal):
            raise HTTPException(404, "Conversacion no encontrada para este cliente.")
        return conversacion
    conversacion = db.scalars(select(Conversation).where(
        Conversation.client_id == cliente, Conversation.channel == canal,
    )).first()
    if conversacion is None:
        conversacion = Conversation(id=str(uuid4()), client_id=cliente, channel=canal, state="bot")
        db.add(conversacion)
        db.flush()
    return conversacion


def _usuarios_del_caso(mensaje, historial):
    usuarios = [m["contenido"] for m in historial if m["rol"] == "user"] + [mensaje]
    inicio = 0
    # Un codigo de bateria no es un cambio de inversor. Conserva los datos
    # anteriores, salvo que el cliente declare un cambio de equipo.
    for i, texto in enumerate(usuarios):
        if any(p in normalizar(texto) for p in ("otro equipo", "otro inversor", "cambie de equipo", "cambie de inversor")):
            inicio = i
    return usuarios[inicio:]


def _consulta_para_fuentes(mensaje, historial):
    return " ".join(_usuarios_del_caso(mensaje, historial))[-8000:]


def _tema_para_fuentes(mensaje, historial):
    usuarios = _usuarios_del_caso(mensaje, historial)
    actual = normalizar(mensaje)
    # Una peticion de procedimiento sin tema propio retoma la alarma o consulta anterior.
    if not _tema(mensaje)[0] and re.search(r"\b(?:proceso|procedimiento|solucion|solucionar|resolver|que hago|que debo|pasos|seguir|corregir|arreglar|como|cual)\b", actual):
        for anterior in reversed(usuarios[:-1]):
            if _tema(anterior)[0]:
                return anterior + " " + mensaje
    for texto in reversed(usuarios):
        norm = normalizar(texto)
        if re.search(r"\b(?:cuant[oa]s?|cual(?:es)?|como|que significa|configur\w*|conect\w*|dimension\w*|limite\w*|admite|no carga|no enciende|error|alarma|falla)\b", norm):
            return texto
    for texto in reversed(usuarios):
        if _tema(texto)[0]:
            return texto
    return usuarios[-1]


def _serie_confirmada(mensaje, historial):
    # Solo una confirmacion afirmativa a una pregunta inmediatamente anterior
    # sobre una unica serie conocida. No convertir un si a una consulta de red,
    # una confirmacion de solucion o una lista de opciones en un modelo.
    if normalizar(mensaje).strip(' .!¡?¿') not in {'si', 'si es', 'si correcto', 'correcto', 'asi es', 'exacto', 'si ese', 'si esa'}:
        return None
    if not historial or historial[-1]['rol'] != 'assistant':
        return None
    pregunta = normalizar(historial[-1]['contenido'])
    if '?' not in pregunta or not re.search(r'\b(?:es|pertenece|corresponde)\s+(?:de\s+|a\s+)?(?:la\s+)?serie\s+', pregunta):
        return None
    if re.search(r'\b(?:bateria|bms|resolvi\w*|funciono)\b', pregunta):
        return None
    series = set(re.findall(r'\b[a-z][a-z0-9]*\b', pregunta)) & _SERIES
    if len(series) != 1:
        return None
    serie = next(iter(series))
    if not re.search(r'\bserie\s+' + re.escape(serie) + r'\b', pregunta):
        return None
    return serie.upper()


def _prioridad_local(consulta, modo):
    texto = normalizar(consulta.mensaje)
    if any(p in texto for p in ("humo", "incendio", "chispas", "olor a quemado", "huele a quemado", "bateria hinchada", "descarga electrica")):
        return RespuestaChat(
            respuesta="Deja de usar el equipo y mantente alejado si hay humo, chispas o daño visible. No lo abras ni manipules conexiones energizadas. Este caso requiere atención de un técnico.",
            modo=modo, requiere_escalamiento=True,
        )
    if re.search(r"\b(?:hablar|comunicarme|contactar)\s+(?:con\s+)?(?:un |una |el )?(?:tecnico|asesor|persona|humano|soporte)\b|\b(?:necesito|quiero|solicito)\s+(?:un |una )?(?:tecnico|asesor|persona|humano)\b|\b(?:no me sirvio|no se soluciono)\b", texto):
        return RespuestaChat(respuesta="Tu solicitud requiere atención del equipo de soporte.", modo=modo, requiere_escalamiento=True)
    return None


def _respuesta_local(consulta, historial, documentos, modo, consulta_fuentes):
    texto = normalizar(consulta.mensaje)
    prioridad = _prioridad_local(consulta, modo)
    if prioridad:
        return prioridad
    simple = respuesta_simple(consulta.mensaje)
    if simple:
        return RespuestaChat(respuesta=simple, modo=modo, requiere_escalamiento=False)
    # En modo real, la IA conversa incluso si no hay documentos.
    # Las alertas de seguridad y solicitudes humanas anteriores siguen siendo locales.
    if modo == "openai":
        return None
    if not documentos:
        solicitudes = sum(m["rol"] == "assistant" and m["contenido"].startswith("Indicame la marca") for m in historial)
        if not referencias(consulta_fuentes) and solicitudes < 2:
            return RespuestaChat(
                respuesta="Indicame la marca, serie y potencia que conozcas del equipo, y el mensaje de alarma o comportamiento que observas. No necesitas saber el codigo completo.",
                modo=modo, requiere_escalamiento=False,
            )
        return RespuestaChat(
            respuesta="No encontre documentacion suficiente para responder este caso con respaldo. Se requiere una revision del equipo de soporte.",
            modo=modo, requiere_escalamiento=True,
        )
    if modo == "simulado":
        doc = documentos[0]
        return RespuestaChat(
            respuesta="MODO DE PRUEBA, sin OpenAI. Este es un fragmento de la documentacion encontrada; no es un diagnostico automatico:\n\n" + doc["texto"][:1100],
            modo="simulado", requiere_escalamiento=False,
            fuentes=[FuenteChat(id=doc["id"], documento=doc["documento"], pagina=doc.get("pagina"), fragmento=doc["texto"][:500])],
        )
    return None


async def responder_conversacion(
    consulta: ConsultaChat,
    canal: str = "web",
    cliente_id: str | None = None,
    external_id: str | None = None,
    mode: str | None = None,
) -> RespuestaChat:
    modo = mode or settings.CHAT_MODE
    if modo not in {"simulado", "openai"}:
        raise HTTPException(503, "CHAT_MODE debe ser simulado u openai.")
    if consulta.conversacion_id and not (cliente_id or consulta.cliente_id):
        raise HTTPException(422, "Incluye cliente_id para continuar una conversacion.")
    cliente = cliente_id or consulta.cliente_id or str(uuid4())
    async with _turno(f"{canal}:{cliente}"):
        with SessionLocal() as db:
            conv = _crear_o_buscar(db, consulta, canal, cliente)
            conv_id = conv.id
            if external_id:
                anterior = db.scalars(select(Message).where(Message.external_id == f"reply:{external_id}")).first()
                if anterior and anterior.conversation_id == conv_id and anterior.response_json:
                    return RespuestaChat.model_validate_json(anterior.response_json)
                entrante = db.scalars(select(Message).where(Message.external_id == external_id)).first()
                if entrante and entrante.conversation_id != conv_id:
                    raise HTTPException(409, "Identificador de mensaje duplicado.")
            else:
                entrante = None
            # Use arrival time, not generation time, for delayed WhatsApp messages.
            event = db.get(WebhookEvent, external_id) if external_id else None
            received = event.created_at if event else utcnow()
            context = db.get(ChatContext, conv_id)
            if context is None:
                previous = db.scalar(select(Message).where(Message.conversation_id == conv_id, Message.role == "user").order_by(Message.id.desc()).limit(1))
                context = ChatContext(conversation_id=conv_id, start_after_id=0, last_inbound_at=previous.created_at if previous else None)
                db.add(context)
            if entrante is None:
                if (conv.state != "human" and context.last_inbound_at is not None
                        and received - context.last_inbound_at >= timedelta(hours=settings.CHAT_RESET_HOURS)):
                    last = db.scalar(select(Message.id).where(Message.conversation_id == conv_id).order_by(Message.id.desc()).limit(1))
                    context.start_after_id = last or 0
                    for model in (ClientProfile, TechnicalIntake):
                        row = db.get(model, conv_id)
                        if row is not None: db.delete(row)
                    db.flush()
                context.last_inbound_at = max(received, context.last_inbound_at or received)
                entrante = Message(conversation_id=conv_id, role="user", content=consulta.mensaje, external_id=external_id)
                db.add(entrante)
                db.flush()
            input_id = entrante.id
            conv.updated_at = utcnow()
            atendiendo = conv.state == "human"
            consulta_ia = consulta
            resultado_previo = None
            ficha_tecnica = {}
            perfil = db.get(ClientProfile, conv_id)
            if not atendiendo:
                resultado_previo = _prioridad_local(consulta, modo)
                # Only an explicit confirmation to the previous resolution question closes a case.
                previous_reply = db.scalar(select(Message).where(Message.conversation_id==conv_id, Message.id<input_id, Message.id>context.start_after_id, Message.role=='assistant').order_by(Message.id.desc()).limit(1))
                if resultado_previo is None and previous_reply:
                    question = normalizar(previous_reply.content)
                    answer = normalizar(consulta.mensaje).strip(' !?.¿¡')
                    asked = bool(re.search(r'(?:resolv|resolver|solucion|funcion)[^?]{0,100}\?', question))
                    yes = answer in {'si','si gracias','si funciono','si se soluciono','ya funciona','solucionado','ya se soluciono','ya quedo'}
                    no = answer in {'no','no funciono','no se soluciono','sigue igual','no me sirvio','no funciona'}
                    if asked and yes:
                        resultado_previo=RespuestaChat(respuesta='¡Gracias por confirmar! Nos alegra que tu consulta se haya solucionado.',modo=modo,requiere_escalamiento=False,resuelto_por_bot=True)
                    elif asked and no:
                        resultado_previo=RespuestaChat(respuesta='Voy a transferir tu caso a un técnico de soporte.',modo=modo,requiere_escalamiento=True)
                if resultado_previo is not None:
                    perfil = guardar_datos_urgentes(db, conv_id, consulta.mensaje)
                if resultado_previo is None:
                    perfil, texto_local, pregunta = await registrar(db, conv_id, consulta.mensaje, input_id, modo=modo)
                    if texto_local:
                        resultado_previo = RespuestaChat(respuesta=texto_local, modo=modo, requiere_escalamiento=False)
                    elif pregunta:
                        db.flush()
                        ficha_tecnica = datos_tecnicos(db, conv_id)
                        contexto = json.dumps({"nombre_cliente": perfil.name or perfil.company,
                                                "equipo_y_consulta": {k:v for k,v in contexto_tecnico(ficha_tecnica).items() if k not in {"name", "company", "serial", "initial_query"}}}, ensure_ascii=False)
                        # Evita reenviar nombre/empresa/serial dentro del texto libre de registro.
                        for dato in (perfil.name, perfil.company, perfil.serial):
                            if dato and len(dato) >= 3:
                                pregunta = re.sub(r"(?<!\w)" + re.escape(dato) + r"(?!\w)", "[dato reservado]", pregunta, flags=re.I)
                        consulta_ia = consulta.model_copy(update={"mensaje": pregunta, "contexto": contexto})
                        resultado_previo = _prioridad_local(consulta_ia, modo)
                        if resultado_previo is None:
                            simple = respuesta_simple(pregunta)
                            if simple:
                                resultado_previo = RespuestaChat(respuesta=simple, modo=modo, requiere_escalamiento=False)
            filtro = [Message.conversation_id == conv_id, Message.id < input_id, Message.id > context.start_after_id,
                      Message.role.in_(["user", "assistant", "operator"])]
            if perfil is not None and perfil.registration_end_id is not None:
                filtro.append(Message.id > perfil.registration_end_id)
            mensajes = list(db.scalars(select(Message).where(*filtro)
                .order_by(Message.id.desc()).limit(settings.MAX_HISTORY_MESSAGES)))
            historial = [{"rol": m.role, "contenido": m.content[:4000]} for m in reversed(mensajes)]
            # El registro bruto (nombre, empresa y serial) no se manda a OpenAI.
            # La consulta tecnica inicial se conserva sin duplicarla en el primer turno.
            if (perfil is not None and perfil.registration_end_id is not None
                    and perfil.registration_end_id < input_id and perfil.initial_query
                    and len(historial) < settings.MAX_HISTORY_MESSAGES):
                inicial = perfil.initial_query
                for dato in (perfil.name, perfil.company, perfil.serial):
                    if dato and len(dato) >= 3:
                        inicial = re.sub(r"(?<!\w)" + re.escape(dato) + r"(?!\w)", "[dato reservado]", inicial, flags=re.I)
                historial.insert(0, {"rol": "user", "contenido": inicial})
            if not atendiendo and resultado_previo is None and ficha_tecnica:
                serie = _serie_confirmada(consulta.mensaje, historial)
                if serie:
                    ficha_tecnica['serie'] = serie
                    fila = db.get(TechnicalIntake, conv_id)
                    if fila is not None:
                        fila.payload = json.dumps(ficha_tecnica, ensure_ascii=False)
                    contexto = json.loads(consulta_ia.contexto or '{}')
                    contexto.setdefault('equipo_y_consulta', {})['serie'] = serie
                    consulta_ia = consulta_ia.model_copy(update={'contexto': json.dumps(contexto, ensure_ascii=False)})
                    log.info('Chisbot: serie confirmada por el cliente: %s', serie)
            db.commit()

        if atendiendo:
            resultado = RespuestaChat(
                respuesta="Tu mensaje se agrego al caso que esta en la bandeja de soporte.",
                modo=modo, requiere_escalamiento=True, estado="human", enviar_respuesta=canal != "whatsapp",
            )
        elif resultado_previo is not None:
            resultado = resultado_previo
            log.info("Chisbot: respuesta local (sin OpenAI)")
        else:
            # Cuando aparece una referencia nueva, evita mezclarla con el equipo anterior.
            consulta_fuentes = _consulta_para_fuentes(consulta_ia.mensaje, historial)
            # Evita contaminar el buscador con un equipo anterior si el usuario cambia de equipo.
            if ficha_tecnica and not any(p in normalizar(consulta_fuentes) for p in ("otro equipo", "otro inversor", "cambie de equipo", "cambie de inversor")):
                consulta_fuentes = texto_tecnico(ficha_tecnica) + "\n" + consulta_fuentes
            documentos = await asyncio.to_thread(
                buscar_documentos, consulta_fuentes, limite=8, tema=_tema_para_fuentes(consulta_ia.mensaje, historial)
            )
            log.info("Fuentes recuperadas: %s", [(d["documento"], d.get("pagina")) for d in documentos])
            resultado = _respuesta_local(consulta_ia, historial, documentos, modo, consulta_fuentes)
            if resultado is None:
                try:
                    resultado = await responder_openai(consulta_ia, historial=historial, documentos=documentos)
                except (APIError, ErrorRespuestaOpenAI, ErrorConfiguracionOpenAI, ValidationError) as error:
                    log.warning("Fallo de respuesta IA: %s", type(error).__name__)
                    resultado = RespuestaChat(
                        respuesta="No fue posible generar una respuesta en este momento. El caso requiere una revision del equipo de soporte.",
                        modo=modo, requiere_escalamiento=True,
                    )

        with SessionLocal() as db:
            conv = db.get(Conversation, conv_id)
            if conv.state == "human" and not atendiendo:
                resultado = RespuestaChat(
                    respuesta="Tu mensaje se agrego al caso que esta en la bandeja de soporte.",
                    modo=modo, requiere_escalamiento=True, estado="human", enviar_respuesta=canal != "whatsapp",
                )
                atendiendo = True
            caso = _caso_activo(db, conv_id)
            if resultado.requiere_escalamiento:
                if caso is None:
                    resumen = "\n".join([m["contenido"][:400] for m in historial if m["rol"] == "user"][-5:] + [consulta.mensaje[:1000]])
                    caso = SupportCase(conversation_id=conv_id, state="open", reason=resultado.respuesta[:1000], summary=resumen[:3500])
                    db.add(caso)
                    db.flush()
                    resultado.respuesta = resultado.respuesta[:3400] + ("\n\nCaso registrado en la bandeja de soporte." if settings.SUPPORT_INTEGRATION and canal=="whatsapp" else f"\n\nCaso #{caso.id} registrado en la bandeja de soporte.")
                    resultado.enviar_respuesta = True
                conv.state = "human"
                resultado.caso_id = caso.id
                resultado.estado = "human"
            resultado.conversacion_id = conv_id
            resultado.cliente_id = cliente
            conv.updated_at = utcnow()
            db.add(Message(
                conversation_id=conv_id,
                role="assistant" if resultado.enviar_respuesta else "system",
                content=resultado.respuesta,
                sources=json.dumps([f.model_dump() for f in resultado.fuentes], ensure_ascii=False),
                external_id=f"reply:{external_id}" if external_id else None,
                response_json=resultado.model_dump_json(),
            ))
            db.commit()
        return resultado


def obtener_historial(conversacion_id: str, cliente_id: str):
    with SessionLocal() as db:
        conv = db.get(Conversation, conversacion_id)
        if conv is None or conv.client_id != cliente_id or conv.channel != "web":
            raise HTTPException(404, "Conversacion no encontrada para este cliente.")
        mensajes = list(db.scalars(select(Message).where(
            Message.conversation_id == conversacion_id, Message.role != "system",
        ).order_by(Message.id.desc()).limit(100)))
        caso = _caso_activo(db, conversacion_id)
        return {
            "conversacion_id": conv.id, "estado": conv.state, "caso_id": caso.id if caso else None,
            "mensajes": [{"id": m.id, "rol": m.role, "contenido": m.content,
                          "fuentes": json.loads(m.sources or "[]"), "fecha": m.created_at.isoformat() + "Z"}
                         for m in reversed(mensajes)],
        }
