"""Prepara una instalación local sin claves externas y sin borrar datos.

Ejecutar con Python desde cualquier carpeta. Solo utiliza la biblioteca estándar.
Guarda una copia del .env previo, conserva credenciales existentes y elige
explícitamente CHAT_MODE=simulado con SQLite para esta prueba local.
"""

from datetime import datetime, timezone
import os
from pathlib import Path
import re
import secrets
import shutil


ROOT_DIR = Path(__file__).resolve().parent
ASSIGNMENT = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")


def _decode_value(raw: str) -> str:
    value = raw.strip()
    if not value:
        return ""
    if value[0] not in {"'", '"'}:
        # En .env el # solo inicia un comentario si está precedido por espacio.
        return re.sub(r"\s+#.*$", "", value).rstrip()
    quote = value[0]
    pattern = r"'((?:\\.|[^'])*)'" if quote == "'" else r'"((?:\\.|[^"])*)"'
    match = re.match(pattern, value)
    if match is None:
        raise ValueError("Hay un valor entrecomillado sin cerrar en .env. Corrígelo antes de preparar el modo local.")
    content = match.group(1)
    escapes = {"\\": "\\", "'": "'"}
    if quote == '"':
        escapes.update({'"': '"', "a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"})
    return re.sub(r"\\(.)", lambda m: escapes.get(m.group(1), m.group(0)), content)


def _read_values(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        match = ASSIGNMENT.match(line)
        if match:
            values[match.group(1)] = _decode_value(match.group(2))
    return values


def _placeholder(value: str) -> bool:
    lowered = value.strip().lower()
    return (
        not lowered
        or lowered in {"changeme", "change-me", "replace-me", "example", "placeholder"}
        or lowered.startswith(("tu_", "tu-", "your_", "your-", "reemplaza", "coloca_", "pega_"))
        or (lowered.startswith("<") and lowered.endswith(">"))
        or (len(lowered) > 2 and set(lowered) == {"x"})
    )


def _existing(values: dict[str, str], name: str, default: str = "", aliases: tuple[str, ...] = ()) -> str:
    for key in (name, *aliases):
        value = values.get(key, "")
        if not _placeholder(value):
            return value
    return default


def _integer(values: dict[str, str], name: str, default: int) -> str:
    value = values.get(name, "")
    try:
        return str(int(value)) if int(value) > 0 else str(default)
    except ValueError:
        return str(default)


def _configuration(values: dict[str, str]) -> dict[str, str]:
    return {
        "APP_NAME": _existing(values, "APP_NAME", "Chatbot Soporte Técnico CoSostenible"),
        "APP_ENV": "local",
        "CHAT_MODE": "simulado",
        "DATABASE_URL": f"sqlite:///{(ROOT_DIR / 'data' / 'chatbot.db').as_posix()}",
        "OPENAI_API_KEY": _existing(values, "OPENAI_API_KEY"),
        "OPENAI_MODEL": _existing(values, "OPENAI_MODEL"),
        "MAX_HISTORY_MESSAGES": _integer(values, "MAX_HISTORY_MESSAGES", 12),
        "MAX_OUTPUT_TOKENS": _integer(values, "MAX_OUTPUT_TOKENS", 700),
        "KNOWLEDGE_DIR": _existing(values, "KNOWLEDGE_DIR", "knowledge/documentos"),
        "ADMIN_API_TOKEN": _existing(values, "ADMIN_API_TOKEN") or secrets.token_urlsafe(32),
        "CHAT_API_TOKEN": _existing(values, "CHAT_API_TOKEN") or secrets.token_urlsafe(32),
        "RATE_LIMIT_PER_MINUTE": _integer(values, "RATE_LIMIT_PER_MINUTE", 20),
        "WHATSAPP_TOKEN": _existing(values, "WHATSAPP_TOKEN", aliases=("WHATSAPP_ACCESS_TOKEN",)),
        "WHATSAPP_VERIFY_TOKEN": _existing(values, "WHATSAPP_VERIFY_TOKEN", aliases=("VERIFY_TOKEN",)),
        # APP_SECRET puede tener otra finalidad; nunca se considera secreto Meta.
        "META_APP_SECRET": _existing(values, "META_APP_SECRET", aliases=("WHATSAPP_APP_SECRET",)),
        "GRAPH_API_VERSION": _existing(
            values, "GRAPH_API_VERSION", "v25.0", aliases=("WHATSAPP_API_VERSION", "GRAPH_VERSION")
        ),
        "WHATSAPP_PHONE_NUMBER_ID": _existing(values, "WHATSAPP_PHONE_NUMBER_ID"),
        "WHATSAPP_BUSINESS_ACCOUNT_ID": _existing(values, "WHATSAPP_BUSINESS_ACCOUNT_ID"),
        "MAX_QUEUE_ATTEMPTS": _integer(values, "MAX_QUEUE_ATTEMPTS", 3),
    }


def _quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
    return f'"{escaped}"'


def _render(template: str, values: dict[str, str]) -> str:
    written: set[str] = set()
    lines: list[str] = []
    for line in template.splitlines():
        match = ASSIGNMENT.match(line)
        if match and match.group(1) in values:
            name = match.group(1)
            if name not in written:
                lines.append(f"{name}={_quote(values[name])}")
                written.add(name)
        else:
            # Las variables ajenas al chatbot se conservan, incluido APP_SECRET.
            lines.append(line)
    missing = [name for name in values if name not in written]
    if missing:
        lines.extend(["", "# Configuración local agregada por preparar_local.py"])
        lines.extend(f"{name}={_quote(values[name])}" for name in missing)
    return "\n".join(lines).rstrip() + "\n"


def _private_write(path: Path, text: str) -> None:
    temporary = path.with_name(path.name + ".tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            try:
                os.chmod(temporary, 0o600)
            except OSError:
                pass
            handle.write(text)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def main() -> None:
    env_path = ROOT_DIR / ".env"
    example_path = ROOT_DIR / ".env.example"
    old_text = env_path.read_text(encoding="utf-8-sig") if env_path.exists() else ""
    values = _configuration(_read_values(old_text))
    template = old_text or (example_path.read_text(encoding="utf-8-sig") if example_path.exists() else "")

    if env_path.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        backup = ROOT_DIR / f".env.backup-{stamp}-{secrets.token_hex(3)}"
        shutil.copy2(env_path, backup)
        try:
            os.chmod(backup, 0o600)
        except OSError:
            pass
        print(f"Copia de la configuración anterior: {backup.name}")

    data_dir = ROOT_DIR / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    _private_write(env_path, _render(template, values))
    access_path = data_dir / "acceso_soporte.txt"
    _private_write(
        access_path,
        "Acceso local al chatbot CoSostenible\n"
        "==================================\n"
        "Chat: http://127.0.0.1:8000/\n"
        "Soporte: http://127.0.0.1:8000/soporte\n\n"
        "Pega el token de administración en el campo del panel de soporte.\n"
        f"ADMIN_API_TOKEN={values['ADMIN_API_TOKEN']}\n\n"
        "El chat local directo no requiere token. Para el acceso autorizado\n"
        "desde otro equipo o a través de un proxy usa el token de chat.\n"
        f"CHAT_API_TOKEN={values['CHAT_API_TOKEN']}\n\n"
        "Este archivo contiene credenciales locales: no lo subas a Git ni lo compartas.\n",
    )
    print("Configuración preparada: modo simulado y base SQLite local.")
    print("Las credenciales existentes se conservaron; no se borró la base de datos.")
    print(f"Accesos del panel guardados en: {access_path}")
    print("Siguiente paso: python -m uvicorn app.main:app --host 127.0.0.1 --port 8000")


if __name__ == "__main__":
    main()
