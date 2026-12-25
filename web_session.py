"""Sesiones de la SPA en el único proceso de Waitress con varios hilos."""
import gzip
import hashlib
import re
import secrets
import threading
import time
from collections import deque
from functools import lru_cache

from flask import abort, g, jsonify, request, Response, send_from_directory

import config
import porusuario

COOKIE = "__Host-musikita"
COOKIE_INSECURE = "musikita_session"
HOST = config.PUBLIC_HOST
SCHEME = config.PUBLIC_SCHEME
TRUSTED_PROXIES = tuple(config.TRUSTED_PROXIES)
LIFETIME = 7 * 86400
PER_USER = 12
MAX_SESSIONS = 512
VERSION = "v56"
LOCK = threading.Lock()
SESSIONS = {}
ATTEMPTS = deque(maxlen=4096)
LOGIN_WINDOW = 60
# Las rutas de escritura de Subsonic también admiten GET: siempre exigimos
# cabecera propia, salvo para los recursos usados por img, audio y video.
READ_MEDIA = {"stream.view", "getCoverArt.view"}
REST = READ_MEDIA | {name + ".view" for name in (
    "ping", "getAlbumList2", "getAlbum", "getArtists", "getArtist", "getSong",
    "getPlaylists", "getPlaylist", "getStarred2", "search3", "createPlaylist",
    "updatePlaylist", "deletePlaylist", "star", "unstar", "scrobble",
)}


def _from_trusted_proxy():
    return config.is_trusted_proxy(request.remote_addr, TRUSTED_PROXIES)


def _effective_scheme():
    if HOST:
        return SCHEME
    if request.is_secure:
        return "https"
    if _from_trusted_proxy():
        proto = request.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower()
        if proto in ("http", "https"):
            return proto
    return "http"


def cookie_secure():
    return _effective_scheme() == "https"


def cookie_name(secure_name=COOKIE, insecure_name=COOKIE_INSECURE):
    return secure_name if cookie_secure() else insecure_name


def client_ip():
    if _from_trusted_proxy():
        return request.headers.get("X-Real-IP") or request.remote_addr
    return request.remote_addr


def browser_request(media=False):
    if HOST:
        # Proxy HTTPS estricto (Waitress puede omitir X-Forwarded-Proto).
        if request.host != HOST or not _from_trusted_proxy():
            abort(403)
        if request.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
            abort(403)
        if request.headers.get("Origin", f"{SCHEME}://{HOST}") != f"{SCHEME}://{HOST}":
            abort(403)
    else:
        # Modo directo (HTTP local/LAN/Docker o proxy sin HOST fijado).
        if request.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
            abort(403)
        origin = request.headers.get("Origin")
        if origin is not None and origin != f"{_effective_scheme()}://{request.host}":
            abort(403)
    if not media and request.headers.get("X-MusiKita") != "web":
        abort(403)


def _lookup():
    key = request.cookies.get(cookie_name(), "")
    with LOCK:
        item = SESSIONS.get(key)
        if item and item["expires"] <= time.monotonic():
            SESSIONS.pop(key, None)
            return None
        return item


def _login_check(auth, ping):
    """Cuenta fallos y peticiones en curso, sin retener credenciales."""
    address = client_ip()
    owner = porusuario.canon(auth["u"]).casefold()
    with LOCK:
        now = time.monotonic()
        while ATTEMPTS and ATTEMPTS[0][0] <= now - LOGIN_WINDOW:
            ATTEMPTS.popleft()
        by_source = sum(ip == address for _, ip, _, _ in ATTEMPTS)
        by_user = sum(user == owner for _, _, user, _ in ATTEMPTS)
        if by_source >= 30 or by_user >= 15:
            return 429
        token = (now, address, owner, object())
        ATTEMPTS.append(token)
    valid = None
    try:
        valid = ping(auth)
    finally:
        if valid is not False:
            with LOCK:
                if token in ATTEMPTS:
                    ATTEMPTS.remove(token)
    return 503 if valid is None else 200 if valid else 401


# Credenciales Subsonic que llegan en cada petición (app, clientes Subsonic). Se recuerda un
# minuto el resultado, por su huella: sin ping repetido y sin contar dos veces el mismo fallo.
VALID = {}
REJECTED = {}
FAILURES = deque(maxlen=4096)
CREDENTIAL_KEYS = ("u", "t", "s", "p", "apiKey")
MAX_FAILURES = 30


def check_credentials(auth, ping):
    """200, 401, 429 (demasiados fallos desde esa dirección) o 503."""
    digest = hashlib.sha256("\0".join(auth.get(k, "") for k in CREDENTIAL_KEYS).encode()).digest()
    address = client_ip()
    with LOCK:
        now = time.monotonic()
        for store in (VALID, REJECTED):
            if len(store) > 1024:
                store.clear()
        if VALID.get(digest, 0) > now:
            return 200
        if REJECTED.get(digest, 0) > now:
            return 401
        while FAILURES and FAILURES[0][0] <= now - LOGIN_WINDOW:
            FAILURES.popleft()
        if sum(ip == address for _, ip in FAILURES) >= MAX_FAILURES:
            return 429
    valid = ping(auth)
    if valid is None:
        return 503
    with LOCK:
        now = time.monotonic()
        if valid:
            VALID[digest] = now + LOGIN_WINDOW
        else:
            REJECTED[digest] = now + LOGIN_WINDOW
            FAILURES.append((now, address))
    return 200 if valid else 401


def _expired():
    return jsonify(error="Sesión caducada"), 401, {"X-MusiKita-Session": "expired"}


def _public(item):
    return jsonify(user=item["auth"]["u"], view=item["view"])


def _issue(auth, old):
    # Una sola operación incluso cuando entran a la vez varios navegadores.
    # El dict conserva el orden de alta. Solo rotamos sesiones de la misma
    # cuenta y la cookie sustituida por el propio navegador.
    owner = porusuario.canon(auth["u"]).casefold()
    key = secrets.token_urlsafe(32)
    with LOCK:
        now = time.monotonic()
        for k in [k for k, v in SESSIONS.items() if v["expires"] <= now or k == old]:
            del SESSIONS[k]
        own = [k for k, v in SESSIONS.items() if v["owner"] == owner]
        if len(own) >= PER_USER or (own and len(SESSIONS) >= MAX_SESSIONS):
            del SESSIONS[own[0]]
        if len(SESSIONS) >= MAX_SESSIONS:
            abort(503)
        # view es público. Evita aplicar una orden de otra pestaña a la
        # cuenta nueva cuando cambia la cookie de este navegador.
        item = {"auth": auth, "owner": owner, "view": secrets.token_hex(8),
                "verified": now, "expires": now + LIFETIME}
        SESSIONS[key] = item
        return key, item


def _verify(item, ping):
    now = time.monotonic()
    if now - item["verified"] > 60:
        valid = ping(item["auth"])
        if valid is None:
            abort(503)
        key = request.cookies.get(cookie_name(), "")
        with LOCK:
            if SESSIONS.get(key) is not item:
                return False
            if not valid or item["expires"] <= time.monotonic():
                del SESSIONS[key]
                return False
            item["verified"] = now
    return True


def register(app, static, ping):
    @app.route("/sesion", methods=["GET", "POST", "DELETE"])
    def session():
        browser_request()
        if request.method in ("GET", "HEAD"):
            item = _lookup()
            if item and _verify(item, ping):
                return _public(item)
            return jsonify(user=None)
        cname = cookie_name()
        csec = cookie_secure()
        old = request.cookies.get(cname, "")
        if request.method == "DELETE":
            with LOCK:
                active = SESSIONS.get(old)
                if active and active["view"] != request.args.get("mk"):
                    return _expired()
                SESSIONS.pop(old, None)
            res = jsonify(ok=True)
            res.delete_cookie(cname, secure=csec, httponly=True, samesite="Strict")
            return res
        request.max_content_length = 2048
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not isinstance(data.get("u"), str) or not porusuario.USUARIO_RE.fullmatch(data["u"]):
            return jsonify(error="Revisa el nombre de usuario"), 400
        if not all(
            isinstance(data.get(k), str) and re.fullmatch(pattern, data[k])
            for k, pattern in (("s", "[a-f0-9]{32}"), ("t", "[a-f0-9]{32}"))
        ):
            abort(400)
        auth = {k: data[k] for k in ("u", "s", "t")}
        result = _login_check(auth, ping)
        if result == 429:
            return jsonify(error="Espera un minuto para volver a entrar"), 429, {"Retry-After": str(LOGIN_WINDOW)}
        if result == 503:
            abort(503)
        if result != 200:
            return jsonify(error="Usuario o contraseña incorrectos"), 401
        key, item = _issue(auth, old)
        res = _public(item)
        res.set_cookie(cname, key, max_age=LIFETIME, secure=csec, httponly=True, samesite="Strict")
        return res

    @app.before_request
    def from_browser():
        if not request.path.startswith(("/api/", "/rest/")):
            return
        if "mk" not in request.args:
            # La APK sigue enviando u/t/s. Las rutas nuevas son solo de la SPA.
            if request.path.startswith("/api/web/"):
                return _expired()
            return
        is_rest = request.path.startswith("/rest/")
        endpoint = request.path[6:]
        if is_rest and (endpoint not in REST or request.method != "GET"):
            abort(403)
        media = request.method == "GET" and (
            (is_rest and endpoint in READ_MEDIA) or request.path.startswith(("/api/oir/", "/api/ver/"))
        )
        browser_request(media)
        if any(k.lower() in {"u", "s", "t", "p", "apikey"} for k in request.args):
            abort(400)
        item = _lookup()
        if not item or request.args["mk"] != item["view"] or not _verify(item, ping):
            return _expired()
        g.web_auth = item["auth"]
        g._usuario_verificado = item["auth"]["u"]

    @app.get("/static/" + VERSION + "/<name>")
    def versioned(name):
        if not re.fullmatch(r"[a-z0-9-]+\.(js|css)", name) or name == "sw.js":
            abort(404)
        return send_from_directory(static, name)

    @lru_cache(maxsize=48)
    def compressed(path, stamp):
        return gzip.compress(path.read_bytes(), compresslevel=6, mtime=0)

    @app.after_request
    def policy(res):
        # Detrás del proxy HTTPS Flask se cree en http: una redirección absoluta (p. ej. /rest//ping) mandaría
        # la petición, con su usuario y su token, en claro. Relativa conserva el esquema del cliente.
        propio = request.host_url
        if res.location and res.location.startswith(propio):
            res.location = "/" + res.location[len(propio):].lstrip("/")
        if request.path == "/sesion" or request.path.startswith(("/api/web/", "/fiesta/")) or "mk" in request.args:
            res.headers["Cache-Control"] = "private, no-store"
            if request.path == "/rest/getCoverArt.view" and res.status_code == 200 and res.mimetype.startswith("image/"):
                res.headers["Cache-Control"] = "private, max-age=1800"
        if request.path in ("/", "/static/index.html", "/sw.js"):
            res.headers["Cache-Control"] = "no-cache"
            res.headers["Referrer-Policy"] = "same-origin"
            res.headers["X-Frame-Options"] = "DENY"
        if request.endpoint not in ("static", "versioned", "ui_sw", "ui_index"):
            return res
        if request.endpoint == "versioned" and res.status_code in (200, 304):
            res.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        if res.mimetype not in ("text/html", "text/css", "text/javascript", "application/javascript"):
            return res
        res.vary.add("Accept-Encoding")
        if res.status_code != 200 or request.method != "GET" or "Range" in request.headers:
            return res
        if not request.accept_encodings["gzip"] or "gzip" not in request.accept_encodings:
            return res
        # Solo los recursos de primer nivel. Nunca sustituir un fichero de
        # otra carpeta por su homónimo en la raíz al generar la variante gzip.
        args = request.view_args or {}
        name = {"ui_index": "index.html", "ui_sw": "sw.js"}.get(request.endpoint)
        name = name or args.get("filename") or args.get("name", "")
        if not re.fullmatch(r"[\w-]+\.(?:js|css|html)", name):
            return res
        path = static / name
        if not path.is_file():
            return res
        data = compressed(path, path.stat().st_mtime_ns)
        res.close()
        out = Response(data, mimetype=res.mimetype)
        out.headers["Content-Encoding"] = "gzip"
        for k in ("Vary", "Cache-Control", "X-Frame-Options", "Referrer-Policy"):
            if k in res.headers:
                out.headers[k] = res.headers[k]
        out.add_etag()
        return out.make_conditional(request)
