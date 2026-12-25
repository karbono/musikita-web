"""Cuentas de YouTube Music por usuario.

- Cookies de navegador: <CONFIG_DIR>/auth.json (admin) y <CONFIG_DIR>/auth-<usuario>.json (enlace
  <CONFIG_DIR>/cuentas/<usuario>.json). Es la sesion "de navegador" que usan la API principal y el resto.
- Tokens OAuth (device flow): <CONFIG_DIR>/oauth/<usuario>.json (600, dir 700), tambien el admin.
  Google bloqueo el OAuth tipo TV para la API interna de YouTube Music (ytmusicapi #813), pero el
  token sirve para la YouTube Data API v3: `abrir_import` da un adaptador con la misma forma de
  datos que ytmusicapi para las importaciones. Hacen falta GOOGLE_CLIENT_ID/SECRET en el entorno o
  en <CONFIG_DIR>/google-oauth.env.
- Compartido por web.py, ytm-import y ytm-recomendar.
"""
import json
import os
import re
import shutil
import time
from pathlib import Path

import requests

import config

ETC = config.CONFIG_DIR
GOOGLE_ENV = ETC / "google-oauth.env"
USUARIO_CUENTA_RE = re.compile(r"[a-z0-9_-]{1,32}")     # el mismo que acepta `ytm-import --cuenta`
_CLAVES_TOKEN = ("scope", "token_type", "access_token", "refresh_token", "expires_at", "expires_in")


class _Sesion(requests.Session):
    def request(self, *a, **k):
        k.setdefault("timeout", 10)
        return super().request(*a, **k)


def sesion_yt(pool=32):
    """Sesion HTTP con pool amplio para no descartar conexiones TLS hacia music.youtube.com."""
    from requests.adapters import HTTPAdapter
    s = _Sesion()
    ad = HTTPAdapter(pool_connections=16, pool_maxsize=pool)
    s.mount("https://", ad)
    s.mount("http://", ad)
    return s


def ampliar_pool(yt, pool=32):
    """Amplia el pool de conexiones HTTPS del cliente YTMusic real sin alterar su firma de llamada."""
    from requests.adapters import HTTPAdapter
    ses = getattr(yt, "_session", None)
    if isinstance(ses, requests.Session):
        ad = HTTPAdapter(pool_connections=16, pool_maxsize=pool)
        ses.mount("https://", ad)
        ses.mount("http://", ad)
    return yt


def credenciales_google():
    """(client_id, client_secret) del entorno o de google-oauth.env, o None si falta o esta vacio."""
    cid = os.environ.get("GOOGLE_CLIENT_ID", "").strip().strip("\"'")
    sec = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip().strip("\"'")
    if cid and sec:
        return (cid, sec)
    try:
        env = dict(l.split("=", 1) for l in GOOGLE_ENV.read_text().splitlines()
                   if "=" in l and not l.lstrip().startswith("#"))
    except OSError:
        return None
    cid = env.get("GOOGLE_CLIENT_ID", "").strip().strip("\"'")
    sec = env.get("GOOGLE_CLIENT_SECRET", "").strip().strip("\"'")
    return (cid, sec) if cid and sec else None


def es_oauth(ruta):
    try:
        d = json.loads(Path(ruta).read_text())
    except (OSError, ValueError):
        return False
    return isinstance(d, dict) and "refresh_token" in d and "access_token" in d


def _oauth(cred):
    from ytmusicapi.auth.oauth import OAuthCredentials
    return OAuthCredentials(cred[0], cred[1], session=_Sesion())


def abrir(ruta):
    """Cliente con ese fichero de sesion. Cookies: YTMusic. Token OAuth: adaptador de la
    YouTube Data API (ytmusicapi ya no acepta OAuth), que delega lo demas en un YTMusic anonimo."""
    from ytmusicapi import YTMusic
    if es_oauth(ruta):
        if not credenciales_google():
            raise RuntimeError(f"falta {GOOGLE_ENV} o GOOGLE_CLIENT_ID/SECRET para usar la sesion OAuth")
        return YTDataAPI(ruta)
    return ampliar_pool(YTMusic(str(ruta)))


def ruta_cuenta(usuario):
    return ETC / f"auth-{usuario}.json"


def ruta_oauth(usuario):
    return ETC / "oauth" / f"{usuario}.json"


def ruta_cookies(usuario):
    """Fichero de cookies de navegador del usuario (admin: auth.json) si existe, si no None."""
    if usuario == "admin":
        cands = [ETC / "auth.json"]
    else:
        cands = [ETC / "cuentas" / f"{usuario}.json", ruta_cuenta(usuario)]
    return next((r for r in cands if r.exists() and not es_oauth(r)), None)


def tiene_cuenta(usuario):
    """Conectada: token OAuth guardado o cookies de navegador."""
    return ruta_oauth(usuario).exists() or ruta_cookies(usuario) is not None


def _iso_segundos(texto):
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", texto or "")
    if not m:
        return None
    d, h, mi, se = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + se


class YTDataAPI:
    """Imita los metodos de YTMusic que usa la importacion (get_library_playlists, get_playlist,
    get_liked_songs) sobre la YouTube Data API v3 con el token OAuth del usuario. Lo demas va
    a un YTMusic() anonimo."""
    API = "https://www.googleapis.com/youtube/v3"
    TOKEN_URL = "https://oauth2.googleapis.com/token"

    def __init__(self, ruta, sesion=None):
        self.ruta = Path(ruta)
        self.http = sesion or sesion_yt()
        self._anon = None
        self._token = None   # access_token cacheado: (valor, caduca)

    def __getattr__(self, nombre):
        if nombre.startswith("_"):
            raise AttributeError(nombre)
        if self._anon is None:
            from ytmusicapi import YTMusic
            self._anon = ampliar_pool(YTMusic())
        return getattr(self._anon, nombre)

    def _access_token(self, forzar=False):
        if self._token and not forzar and time.time() < self._token[1] - 60:
            return self._token[0]
        d = json.loads(self.ruta.read_text())
        if not forzar and d.get("access_token") and float(d.get("expires_at") or 0) > time.time() + 60:
            self._token = (d["access_token"], float(d["expires_at"]))
            return self._token[0]
        cred = credenciales_google()
        if not cred or not d.get("refresh_token"):
            raise RuntimeError("falta google-oauth.env o refresh_token para renovar el token")
        r = self.http.post(self.TOKEN_URL, data={
            "client_id": cred[0], "client_secret": cred[1],
            "refresh_token": d["refresh_token"], "grant_type": "refresh_token"})
        if r.status_code != 200:
            raise RuntimeError(f"Google no renueva el token (HTTP {r.status_code})")
        nuevo = r.json()
        if not nuevo.get("access_token"):
            raise RuntimeError("Google no dio access_token")
        exp = int(nuevo.get("expires_in") or 3600)
        self._token = (nuevo["access_token"], time.time() + exp)
        return self._token[0]

    def _get(self, recurso, **params):
        for intento in (0, 1):
            r = self.http.get(f"{self.API}/{recurso}", params=params,
                              headers={"Authorization": f"Bearer {self._access_token(forzar=intento == 1)}"})
            if r.status_code == 401 and intento == 0:
                continue
            if r.status_code != 200:
                raise RuntimeError(f"YouTube Data API {recurso}: HTTP {r.status_code}")
            return r.json()

    def _paginas(self, recurso, limite=None, **params):
        token, n = None, 0
        while True:
            p = dict(params, maxResults=50)
            if token:
                p["pageToken"] = token
            datos = self._get(recurso, **p)
            for it in datos.get("items") or []:
                yield it
                n += 1
                if limite and n >= limite:
                    return
            token = datos.get("nextPageToken")
            if not token:
                return

    def get_library_playlists(self, limit=None):
        return [{"playlistId": it["id"], "title": (it.get("snippet") or {}).get("title") or "",
                 "count": (it.get("contentDetails") or {}).get("itemCount"),
                 "thumbnails": []}
                for it in self._paginas("playlists", limit, part="snippet,contentDetails", mine="true")]

    def _duraciones(self, ids):
        out = {}
        for i in range(0, len(ids), 50):
            lote = ids[i:i + 50]
            datos = self._get("videos", part="contentDetails", id=",".join(lote), maxResults=50)
            for v in datos.get("items") or []:
                seg = _iso_segundos((v.get("contentDetails") or {}).get("duration"))
                if seg is not None:
                    out[v["id"]] = seg
        return out

    def get_playlist(self, playlistId, limit=100, related=False, suggestions_limit=0):
        pid = re.sub(r"^VL", "", playlistId)
        titulo = pid
        if pid not in ("LL", "LM"):
            info = self._get("playlists", part="snippet", id=pid).get("items") or []
            titulo = (info[0].get("snippet") or {}).get("title") if info else pid
        else:
            titulo = "Me gusta"
        pistas = []
        for it in self._paginas("playlistItems", limite=limit, part="snippet,contentDetails", playlistId=pid):
            sn = it.get("snippet") or {}
            vid = (it.get("contentDetails") or {}).get("videoId") or (sn.get("resourceId") or {}).get("videoId")
            if not vid or sn.get("title") in ("Private video", "Deleted video"):
                continue
            canal = re.sub(r"\s+-\s+Topic$", "", sn.get("videoOwnerChannelTitle") or "").strip()
            pistas.append({"videoId": vid, "title": sn.get("title") or "",
                           "artists": [{"name": canal, "id": sn.get("videoOwnerChannelId")}] if canal else [],
                           "album": None, "year": None, "duration": None, "duration_seconds": None,
                           "setVideoId": it.get("id"), "isAvailable": True})
        durs = self._duraciones([t["videoId"] for t in pistas])
        for t in pistas:
            seg = durs.get(t["videoId"])
            if seg is not None:
                t["duration_seconds"] = seg
                t["duration"] = f"{seg // 60}:{seg % 60:02d}"
        return {"id": pid, "title": titulo, "tracks": pistas, "trackCount": len(pistas)}

    def get_liked_songs(self, limit=100):
        return self.get_playlist("LL", limit=limit)


def iniciar_flujo():
    """Pide a Google un codigo de dispositivo. Devuelve el dict de Google
    (device_code, user_code, verification_url, expires_in, interval). Lanza RuntimeError."""
    cred = credenciales_google()
    if not cred:
        raise RuntimeError("sin credenciales de Google")
    try:
        datos = _oauth(cred).get_code()
    except Exception as exc:
        raise RuntimeError(f"Google no responde: {str(exc)[:100]}")
    if not isinstance(datos, dict) or not datos.get("device_code") or not datos.get("user_code"):
        raise RuntimeError("Google no ha dado un codigo valido")
    return datos


def consultar_flujo(device_code):
    """('ok', token_dict) | ('esperando', None) | ('lento', None) | ('denegado', None)
    | ('caducado', None) | ('error', mensaje)."""
    cred = credenciales_google()
    if not cred:
        return "error", "sin credenciales de Google"
    try:
        raw = _oauth(cred).token_from_code(device_code)
    except Exception as exc:
        return "error", str(exc)[:100]
    if not isinstance(raw, dict):
        return "error", "respuesta rara de Google"
    err = raw.get("error")
    if err == "authorization_pending":
        return "esperando", None
    if err == "slow_down":
        return "lento", None
    if err == "access_denied":
        return "denegado", None
    if err in ("expired_token", "invalid_grant"):
        return "caducado", None
    if err or not raw.get("access_token") or not raw.get("refresh_token"):
        return "error", str(err or "sin token")[:100]
    exp = int(raw.get("expires_in") or 3600)
    token = {"scope": raw.get("scope", ""), "token_type": raw.get("token_type", "Bearer"),
             "access_token": raw["access_token"], "refresh_token": raw["refresh_token"],
             "expires_at": int(time.time()) + exp, "expires_in": exp}
    return "ok", {k: token[k] for k in _CLAVES_TOKEN}


def guardar_cuenta(usuario, token):
    """Escribe el token OAuth (600, atomico) en <CONFIG_DIR>/oauth/<u>.json (dir 700), tambien el admin.
    Si ya habia token lo copia a <u>.json.bak-<ts>. No toca las cookies (auth.json / auth-<u>.json).
    Devuelve la ruta de la copia o ''."""
    if not USUARIO_CUENTA_RE.fullmatch(usuario):
        raise ValueError("usuario no valido para enlazar cuenta")
    destino = ruta_oauth(usuario)
    destino.parent.mkdir(mode=0o700, exist_ok=True)
    copia = ""
    if destino.exists():
        copia = f"{destino}.bak-{int(time.time())}"
        shutil.copy2(destino, copia)
    tmp = destino.with_name(destino.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(token, fh)
    tmp.replace(destino)
    return copia


def abrir_import(cuenta="admin"):
    """Cliente para las importaciones de esa cuenta: si hay <CONFIG_DIR>/oauth/<cuenta>.json, el
    adaptador de la Data API; si no, sus cookies de navegador (YTMusic); sin nada, YTMusic anonimo."""
    cuenta = cuenta or "admin"
    if ruta_oauth(cuenta).exists() and credenciales_google():
        return YTDataAPI(ruta_oauth(cuenta))
    from ytmusicapi import YTMusic
    ruta = ruta_cookies(cuenta)
    return ampliar_pool(YTMusic(str(ruta)) if ruta else YTMusic())


def guardar_navidrome(usuario, url, user, salt, token):
    """<CONFIG_DIR>/navidrome-<u>.env (600) con las credenciales Subsonic ya verificadas del usuario:
    es lo que usa `ytm-import --cuenta` para crear sus playlists como ese usuario."""
    for v in (url, user, salt, token):
        if not re.fullmatch(r"[\w.@+:/-]{1,200}", v or ""):
            raise ValueError("credenciales de Navidrome no validas")
    destino = ETC / f"navidrome-{usuario}.env"
    tmp = destino.with_name(destino.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(f"NAVIDROME_URL={url}\nNAVIDROME_USER={user}\nNAVIDROME_SALT={salt}\nNAVIDROME_TOKEN={token}\n")
    tmp.replace(destino)
