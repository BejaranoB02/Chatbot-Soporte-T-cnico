"""Acceso a las APIs y límite local de solicitudes de chat."""

from collections import OrderedDict, deque
import hmac
import ipaddress
import math
from threading import Lock
import time

from fastapi import HTTPException, Request

from app.core.config import settings


_WINDOW_SECONDS = 60.0
_MAX_CLIENTS = 4096
_rate_limits: OrderedDict[str, tuple[float, deque[float]]] = OrderedDict()
_rate_lock = Lock()


def _bearer_matches(request: Request, expected: str) -> bool:
    scheme, separator, token = request.headers.get("authorization", "").partition(" ")
    if not separator or scheme.lower() != "bearer" or not token.strip():
        return False
    return hmac.compare_digest(token.strip().encode("utf-8"), expected.encode("utf-8"))


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Se requiere un token de acceso válido.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_admin(request: Request) -> None:
    if not settings.ADMIN_API_TOKEN:
        raise HTTPException(status_code=503, detail="Configura ADMIN_API_TOKEN para usar soporte.")
    if not _bearer_matches(request, settings.ADMIN_API_TOKEN):
        raise _unauthorized()


def _local_direct_request(request: Request) -> bool:
    if settings.APP_ENV != "local" or request.client is None:
        return False
    for name in request.headers:
        lower = name.lower()
        if lower == "forwarded" or lower.startswith("x-forwarded-") or lower in {
            "x-real-ip", "cf-connecting-ip", "true-client-ip", "client-ip"
        }:
            return False
    try:
        return ipaddress.ip_address(request.client.host).is_loopback
    except ValueError:
        return False


def _check_rate_limit(request: Request) -> None:
    now = time.monotonic()
    cutoff = now - _WINDOW_SECONDS
    client = request.client.host if request.client is not None else "desconocido"
    with _rate_lock:
        # La cola global se mantiene por última actividad para limpiar entradas
        # vencidas sin recorrer todas las direcciones en cada petición.
        while _rate_limits:
            key, (last_seen, _) = next(iter(_rate_limits.items()))
            if last_seen > cutoff:
                break
            _rate_limits.pop(key, None)
        if client not in _rate_limits:
            if len(_rate_limits) >= _MAX_CLIENTS:
                _rate_limits.popitem(last=False)
            bucket: deque[float] = deque()
        else:
            _, bucket = _rate_limits.pop(client)
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        _rate_limits[client] = (now, bucket)
        if len(bucket) >= settings.RATE_LIMIT_PER_MINUTE:
            retry_after = max(1, math.ceil(_WINDOW_SECONDS - (now - bucket[0])))
            raise HTTPException(
                status_code=429,
                detail="Demasiadas consultas. Espera un momento antes de continuar.",
                headers={"Retry-After": str(retry_after)},
            )
        bucket.append(now)


def require_chat_access(request: Request) -> None:
    if not _local_direct_request(request):
        if not settings.CHAT_API_TOKEN:
            raise HTTPException(status_code=503, detail="Configura CHAT_API_TOKEN para acceder al chat.")
        if not _bearer_matches(request, settings.CHAT_API_TOKEN):
            raise _unauthorized()
    _check_rate_limit(request)
