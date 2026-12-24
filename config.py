"""Configuración centralizada de MusiKita Web.

Lee variables de entorno y, opcionalmente, un fichero `musikita.env`
(MUSIKITA_ENV_FILE, ./musikita.env o /etc/musikita/musikita.env).
Las variables ya definidas en el entorno siempre prevalecen sobre el fichero.
"""
from __future__ import annotations

import ipaddress
import os
import shutil
import sys
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

APP_DIR = Path(__file__).resolve().parent


def _parse_env_file(path: Path) -> None:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        os.environ.setdefault(key, value)


def _load_env_file() -> None:
    explicit = os.environ.get("MUSIKITA_ENV_FILE")
    if explicit is not None:
        if explicit.strip():
            _parse_env_file(Path(explicit.strip()))
        return
    for candidate in (APP_DIR / "musikita.env", Path("/etc/musikita/musikita.env")):
        if candidate.is_file():
            _parse_env_file(candidate)
            return


_load_env_file()


def env(*names: str, default: str = "") -> str:
    for name in names:
        val = os.environ.get(name)
        if val is not None and val != "":
            return val
    return default


def _parse_aliases(raw: str) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for entry in (raw or "").split(","):
        entry = entry.strip()
        if ":" not in entry:
            continue
        src, dst = entry.split(":", 1)
        src = src.strip().lower()
        dst = dst.strip().lower()
        if src and dst:
            aliases[src] = dst
    return aliases


def _parse_list(raw: str) -> list[str]:
    return [item.strip() for item in (raw or "").split(",") if item.strip()]


def _find_bin(name: str) -> str:
    # En venvs Linux, sys.executable suele ser symlink a /usr/bin/python3.x;
    # probar primero la carpeta del ejecutable sin resolve() y sys.prefix/bin.
    candidates = (
        Path(sys.executable).absolute().parent / name,
        Path(sys.prefix) / "bin" / name,
        Path(sys.executable).resolve().parent / name,
    )
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    found = shutil.which(name)
    return found or name


def _find_tool(name: str) -> str:
    local = APP_DIR / "bin" / name
    if local.is_file():
        return str(local)
    found = shutil.which(name)
    return found or str(local)


def _default_navidrome_db() -> str:
    for key in ("MUSIKITA_NAVIDROME_DB", "NAVIDROME_DB"):
        if key in os.environ:
            return os.environ[key].strip()
    candidate = Path("/var/lib/navidrome/navidrome.db")
    return str(candidate) if candidate.is_file() else ""


def navidrome_ro_uri(path: str | Path | None = None) -> str:
    raw = str(NAVIDROME_DB_PATH if path is None else path).strip()
    if not raw:
        return ""
    if raw.startswith("file:"):
        return raw
    return f"file:{raw}?mode=ro"


def has_navidrome_db(uri_or_path: str | Path | None) -> bool:
    raw = str(uri_or_path or "").strip()
    if not raw:
        return False
    if raw == ":memory:" or "mode=memory" in raw:
        return True
    clean = raw[5:] if raw.startswith("file:") else raw
    clean = clean.split("?", 1)[0]
    return bool(clean) and Path(clean).is_file()


def is_trusted_proxy(addr: str | None, proxies: list[str] | tuple[str, ...] | None = None) -> bool:
    if not addr:
        return False
    allowed = TRUSTED_PROXIES if proxies is None else proxies
    if "*" in allowed:
        return True
    try:
        ip = ipaddress.ip_address(addr.strip())
    except ValueError:
        return addr.strip() in allowed
    for item in allowed:
        item = item.strip()
        if not item:
            continue
        try:
            if "/" in item:
                if ip in ipaddress.ip_network(item, strict=False):
                    return True
            elif ip == ipaddress.ip_address(item):
                return True
        except ValueError:
            if addr.strip() == item:
                return True
    return False


def _parse_int(raw: str, default: int) -> int:
    try:
        value = int(raw)
        return value if value > 0 else default
    except (TypeError, ValueError):
        return default


CONFIG_DIR = Path(env("MUSIKITA_CONFIG_DIR", "YTM_ETC", default="/etc/musikita"))
STATE_DIR = Path(env("MUSIKITA_STATE_DIR", "YTM_STATE_DIR", default="/var/lib/musikita"))
MUSIC_ROOT = Path(env("MUSIKITA_MUSIC_ROOT", default="/music"))
MUSIC_DIR = Path(env("MUSIKITA_MUSIC_DIR", default=str(MUSIC_ROOT)))
TRASH_DIR = Path(env("MUSIKITA_TRASH_DIR", default=str(MUSIC_ROOT / ".papelera")))
STAGING_DIR = Path(env("MUSIKITA_STAGING_DIR", default=str(MUSIC_ROOT / ".ytm-staging")))
# Videoclips ya vistos. Vacío = no se guardan. La carpeta tiene que existir.
VIDEO_CACHE_DIR = env("MUSIKITA_VIDEO_CACHE_DIR", default="").strip()
VIDEO_CACHE_GB = _parse_int(env("MUSIKITA_VIDEO_CACHE_GB", default="20"), 20)

SUBSONIC_URL = env("MUSIKITA_SUBSONIC_URL", "NAVIDROME_URL", default="http://127.0.0.1:4533").rstrip("/")
NAVIDROME_DB_PATH = _default_navidrome_db()

LISTEN_ADDR = env("MUSIKITA_LISTEN", default="0.0.0.0:8088")
WAITRESS_THREADS = _parse_int(env("MUSIKITA_THREADS", default="24"), 24)
PUBLIC_HOST = env("MUSIKITA_PUBLIC_HOST", default="").strip()
PUBLIC_SCHEME = env("MUSIKITA_PUBLIC_SCHEME", default="https").strip().lower() or "https"
TRUSTED_PROXIES = _parse_list(env("MUSIKITA_TRUSTED_PROXIES", default="127.0.0.1,::1"))

ADMIN_USER = env("MUSIKITA_ADMIN_USER", default="admin").strip().lower() or "admin"
USER_ALIASES = _parse_aliases(env("MUSIKITA_USER_ALIASES", default=""))
IGNORE_USERS = frozenset(u.lower() for u in _parse_list(env("MUSIKITA_IGNORE_USERS", default="")))
ADMIN_LIBRARY_PATH = env("MUSIKITA_ADMIN_LIBRARY_PATH", default="").strip()
ADMIN_MUSIC_FOLDER_ID = env("MUSIKITA_ADMIN_MUSIC_FOLDER_ID", default="").strip()
# Quién puede descargar, seguir, importar y borrar música. Vacío: todas las cuentas.
EDITORS = frozenset(u.lower() for u in _parse_list(env("MUSIKITA_USUARIOS_DESCARGAS", default="")))
AUTH_STRICT = env("MUSIKITA_AUTH_ESTRICTA", default="1").strip() != "0"

TZ_NAME = env("TZ", "MUSIKITA_TZ", default="UTC")


def local_tz() -> ZoneInfo:
    try:
        return ZoneInfo(TZ_NAME)
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


YTDLP_BIN = env("MUSIKITA_YTDLP", default="") or _find_bin("yt-dlp")
YTM_IMPORT_BIN = env("MUSIKITA_IMPORT_BIN", default="") or _find_tool("ytm-import")
YTM_RECOMENDAR_BIN = env("MUSIKITA_RECOMENDAR_BIN", default="") or _find_tool("ytm-recomendar")
NAVIDROME_SYSTEMD_UNIT = env("MUSIKITA_NAVIDROME_UNIT", default="navidrome")
