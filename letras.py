"""Letras para Musiquita: YTMusic exacto por videoId -> Navidrome (DB / OpenSubsonic) -> YTMusic por
busqueda -> LRCLIB, con cache sqlite. Sincronizada gana siempre a plana."""
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import unicodedata

import requests

import config

DB_CACHE = str(config.STATE_DIR / "letras.db")
NAVIDROME_DB = config.navidrome_ro_uri()
NAVIDROME_HTTP = config.SUBSONIC_URL
LRCLIB = "https://lrclib.net/api"
MUSIC_ROOT = str(config.MUSIC_DIR)   # MusicFolder de Navidrome (media_file.path es relativa)
INDEX_TSV = str(config.STATE_DIR / "index.tsv")   # videoId \t ruta absoluta (la ultima linea gana)
CV = "v2:"                                        # prefijo de cache: las claves viejas dejan de servirse
_VID_RE = re.compile(r"[A-Za-z0-9_-]{11}")
UA = {"User-Agent": "musiquita/1.0"}
TIMEOUT = 6
TTL_POS = 30 * 86400
TTL_NEG = 7 * 86400
MAX_LEN = 200
TOL_DUR = 5
TOL_DUR_YTM = 7
# Ajuste de tiempos: las letras van temporizadas para la pista del disco (ATV). Si el fichero
# se bajó del videoclip (OMV), suele llevar intro o cortes: se alinea su audio con la pista
# oficial y se desplaza la letra. Cálculo en segundo plano, una vez por videoId.
YTDLP = config.YTDLP_BIN
TTL_AJUSTE = 180 * 86400
TTL_AJUSTE_ERROR = 3600
TTL_AJUSTE_SIN_PISTA = 7 * 86400      # YTM puede tardar en tener la pista o fallar la búsqueda

_lock = threading.Lock()
_ytm_lock = threading.Lock()
_ytm_anon = None
_idx_lock = threading.Lock()
_idx_cache = {"sig": None, "map": {}}

_LRC = re.compile(r"\[(\d+):(\d{1,2})(?:[.:](\d{1,3}))?\]")
_RUIDO = re.compile(
    r"\s*[\(\[][^)\]]*(official|video|vídeo|lyric|letra|audio|remaster|live|visualizer|"
    r"explicit|hd|4k|mv)[^)\]]*[\)\]]", re.I)
_REMASTER = re.compile(r"\s+-\s+(?:\d{4}\s+)?(remaster(ed)?|single version|radio edit|"
                       r"mono|stereo|live)\b.*$", re.I)
_FEAT = re.compile(r"\s*[\(\[]?\s*(feat\.?|ft\.?|featuring)\s+[^)\]]*[\)\]]?\s*$", re.I)
_VERSION_PAREN = re.compile(
    r"\s*[\(\[][^)\]]*(versi[oó]n|version|acoustic|ac[uú]stic[oa]|en vivo|unplugged|"
    r"directo|edit|mix|remix|radio|session|sesi[oó]n|demo|deluxe|bonus)[^)\]]*[\)\]]", re.I)
_VERSION_DASH = re.compile(
    r"\s+-\s+(?:versi[oó]n|version|acoustic|ac[uú]stic[oa]|en vivo|unplugged|directo|remix|edit)\b.*$", re.I)


def vacio():
    return {"fuente": "ninguna", "sincronizada": False, "lineas": [], "plano": ""}


def limpiar_titulo(t):
    t = t or ""
    for _ in range(3):
        n = _RUIDO.sub("", t)
        n = _REMASTER.sub("", n)
        n = _FEAT.sub("", n)
        if n == t:
            break
        t = n
    return t.strip()


def titulo_base(t):
    """Versión sin sufijos de versión/acústico para búsquedas de respaldo."""
    t = limpiar_titulo(t)
    for _ in range(3):
        n = _VERSION_PAREN.sub("", t)
        n = _VERSION_DASH.sub("", n)
        if n == t:
            break
        t = n
    return t.strip()


def limpiar_artista(a):
    a = (a or "").split("•")[0]
    a = re.split(r"\s+(?:feat\.?|ft\.?|featuring)\s+", a, flags=re.I)[0]
    return a.strip()


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").lower()
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join("".join(c if c.isalnum() else " " for c in s).split())


def parse_lrc(texto):
    """Devuelve lista [{t:ms|None, texto}] y bool sincronizada."""
    lineas, sinc = [], False
    for raw in (texto or "").splitlines():
        marcas = list(_LRC.finditer(raw))
        cuerpo = _LRC.sub("", raw).strip()
        if marcas:
            for m in marcas:
                frac = m.group(3) or "0"
                ms = int(frac.ljust(3, "0")[:3])
                t = (int(m.group(1)) * 60 + int(m.group(2))) * 1000 + ms
                lineas.append({"t": t, "texto": cuerpo})
                sinc = True
        elif re.match(r"^\[[a-z]+:.*\]$", raw.strip(), re.I):
            continue  # metadatos [ar:..]
        else:
            lineas.append({"t": None, "texto": raw.strip()})
    if sinc:
        lineas = sorted((l for l in lineas if l["t"] is not None), key=lambda l: l["t"])
    return lineas, sinc


def _resultado(fuente, lineas, sinc):
    plano = "\n".join(l["texto"] for l in lineas).strip()
    if not plano:
        return vacio()
    return {"fuente": fuente, "sincronizada": bool(sinc), "lineas": lineas, "plano": plano}


def _de_estructurado(blob):
    """Lyrics de Navidrome (JSON [{lang,synced?,line:[{start,value}]}])."""
    try:
        data = json.loads(blob)
    except Exception:
        return None
    mejor = None
    for blq in data if isinstance(data, list) else []:
        ls = [{"t": (int(l["start"]) if l.get("start") is not None else None),
               "texto": str(l.get("value", ""))} for l in blq.get("line", [])]
        sinc = bool(ls) and all(l["t"] is not None for l in ls)
        if sinc:
            ls.sort(key=lambda l: l["t"])
        if ls and (mejor is None or (sinc and not mejor[1])):
            mejor = (ls, sinc)
    return _resultado("navidrome", *mejor) if mejor else None


def de_navidrome_db(id_, artista, titulo):
    if not config.has_navidrome_db(NAVIDROME_DB):
        return None
    try:
        con = sqlite3.connect(NAVIDROME_DB, uri=True, timeout=3)
        try:
            filas = []
            if id_:
                filas = con.execute("SELECT lyrics FROM media_file WHERE id=?", (id_,)).fetchall()
            if not filas and artista and titulo:
                na, nt = norm(artista), norm(titulo)
                filas = [(l,) for (a, t, l) in con.execute(
                    "SELECT artist,title,lyrics FROM media_file WHERE title LIKE ? ESCAPE '\\' "
                    "AND lyrics IS NOT NULL AND lyrics NOT IN ('','[]') LIMIT 50",
                    ("%" + re.sub(r"([%_\\])", r"\\\1", titulo[:60]) + "%",)) if norm(t) == nt and na in norm(a)]
        finally:
            con.close()
    except Exception:
        return None
    for (blob,) in filas:
        if blob and blob not in ("[]",):
            r = _de_estructurado(blob)
            if r:
                return r
    return None


def de_navidrome_http(id_, artista, titulo, auth):
    """OpenSubsonic con las credenciales que traiga la propia petición (u,t,s,p,apiKey...)."""
    if not auth:
        return None
    base = dict(auth, f="json", v="1.16.1", c="musiquita")
    if id_:
        try:
            r = requests.get(f"{NAVIDROME_HTTP}/rest/getLyricsBySongId", params=dict(base, id=id_),
                             headers=UA, timeout=TIMEOUT)
            if r.ok:
                ll = r.json().get("subsonic-response", {}).get("lyricsList", {}).get("structuredLyrics", [])
                for blq in sorted(ll, key=lambda b: not b.get("synced")):
                    ls = [{"t": l.get("start"), "texto": l.get("value", "")} for l in blq.get("line", [])]
                    res = _resultado("navidrome", ls, bool(blq.get("synced")))
                    if res["lineas"]:
                        return res
        except Exception:
            pass
    if artista and titulo:
        try:
            r = requests.get(f"{NAVIDROME_HTTP}/rest/getLyrics",
                             params=dict(base, artist=artista, title=titulo), headers=UA, timeout=TIMEOUT)
            if r.ok:
                v = r.json().get("subsonic-response", {}).get("lyrics", {}).get("value", "")
                if v:
                    ls, sinc = parse_lrc(v)
                    return _resultado("navidrome", ls, sinc)
        except Exception:
            pass
    return None


def sincronizada_sana(res, dur):
    """False si la sincronizada no encaja con la duracion (ultima marca > dur+10 s o primera > 60%)."""
    if not res or not res.get("sincronizada") or not dur:
        return True
    ts = [l["t"] for l in res["lineas"] if l.get("t") is not None]
    if not ts:
        return True
    ms = float(dur) * 1000
    return not (max(ts) > ms + 10000 or min(ts) > 0.6 * ms)


def _saneada(res, dur):
    return res if sincronizada_sana(res, dur) else None


def _lrclib_compatible(it, titulos, artista):
    """trackName/artistName del item de LRCLIB deben cuadrar con lo pedido (si los trae)."""
    raw_tn = it.get("trackName") or ""
    tn, an = norm(raw_tn), norm(it.get("artistName") or "")
    # "Tema - Remaster 2011" cuadra con "Tema": se compara tambien el titulo base del item
    pedidos = {norm(t) for t in titulos if t and norm(t)}
    del_item = {x for x in (tn, norm(titulo_base(raw_tn) or "")) if x}
    if tn and not (del_item & pedidos):
        return False
    na = norm(artista)
    if an and na and f" {na} " not in f" {an} " and f" {an} " not in f" {na} ":
        return False
    return True


def _de_lrclib_item(it, duracion=None):
    if not isinstance(it, dict):
        return None
    if it.get("syncedLyrics"):
        ls, sinc = parse_lrc(it["syncedLyrics"])
        r = _resultado("lrclib", ls, sinc)
        if r["lineas"] and sincronizada_sana(r, duracion):
            return r
    if it.get("plainLyrics"):
        ls, _ = parse_lrc(it["plainLyrics"])
        return _resultado("lrclib", [dict(l, t=None) for l in ls], False)
    return None


def _buscar_lrclib_search(artista, titulo_q, duracion):
    r = requests.get(f"{LRCLIB}/search", params={"track_name": titulo_q, "artist_name": artista},
                     headers=UA, timeout=TIMEOUT)
    if r.status_code != 200:
        if r.status_code == 404:
            return None
        raise RuntimeError(f"lrclib search {r.status_code}")
    items = [i for i in r.json() if isinstance(i, dict) and not i.get("instrumental")
             and _lrclib_compatible(i, [titulo_q], artista)]
    if duracion:
        items = [i for i in items if i.get("duration") is not None
                 and abs(float(i["duration"]) - duracion) <= TOL_DUR]
    items.sort(key=lambda i: (
        0 if i.get("syncedLyrics") else 1,
        abs(float(i["duration"]) - duracion) if duracion and i.get("duration") is not None else 0))
    for it in items:
        res = _de_lrclib_item(it, duracion)
        if res:
            return res
    return None


def de_lrclib(artista, titulo, album, duracion):
    """None = nada encontrado; lanza si hay error de red (para no cachear negativo)."""
    p = {"artist_name": artista, "track_name": titulo}
    if album:
        p["album_name"] = album
    if duracion:
        p["duration"] = int(round(duracion))
    mejor_plano = None
    r = requests.get(f"{LRCLIB}/get", params=p, headers=UA, timeout=TIMEOUT)
    if r.status_code == 200:
        j = r.json()
        res = _de_lrclib_item(j, duracion) if isinstance(j, dict) and \
            _lrclib_compatible(j, [titulo, titulo_base(titulo)], artista) else None
        if res and res["lineas"]:
            if res["sincronizada"]:
                return res
            mejor_plano = res
    elif r.status_code != 404:
        raise RuntimeError(f"lrclib {r.status_code}")
    try:
        res = _buscar_lrclib_search(artista, titulo, duracion)
        if res and res["sincronizada"]:
            return res
        if not mejor_plano and res:
            mejor_plano = res
        base = titulo_base(titulo)
        if base and base != titulo:
            res_base = _buscar_lrclib_search(artista, base, duracion)
            if res_base and res_base["sincronizada"]:
                return res_base
            if not mejor_plano and res_base:
                mejor_plano = res_base
    except Exception:
        if mejor_plano:
            return dict(mejor_plano, _parcial=True)
        raise
    return mejor_plano


def _get_ytm_anon():
    """Cliente YTMusic sin cookies: auth.json provoca HTTP 400 en get_lyrics(timestamps=True)."""
    global _ytm_anon
    with _ytm_lock:
        if _ytm_anon is None:
            from ytmusicapi import YTMusic
            _ytm_anon = YTMusic()
        return _ytm_anon


def _buscar_ytm_candidato(yt, artista, titulo_q, duracion, exacto=True):
    na = norm(artista)
    nt = norm(titulo_q if exacto else (titulo_base(titulo_q) or titulo_q))
    if not na or not nt:
        return None
    resultados = yt.search(f"{artista} {titulo_q}", filter="songs", limit=5) or []
    for cand in resultados:
        vid = cand.get("videoId")
        if not vid:
            continue
        raw_tit = cand.get("title") or ""
        cand_tit = norm(limpiar_titulo(raw_tit) if exacto else (titulo_base(raw_tit) or raw_tit))
        if not cand_tit or cand_tit != nt:
            continue
        arts = [norm(limpiar_artista(a.get("name", ""))) for a in (cand.get("artists") or []) if isinstance(a, dict)]
        if na not in arts:
            continue
        cdur = cand.get("duration_seconds")
        if duracion and (cdur is None or abs(float(cdur) - duracion) > TOL_DUR_YTM):
            continue
        return vid
    return None


def de_ytmusic_vid(vid):
    """Letra de YouTube Music para un videoId exacto (None si no hay; lanza ante error de red/API)."""
    if not vid:
        return None
    yt = _get_ytm_anon()
    wp = yt.get_watch_playlist(videoId=vid, limit=1) or {}
    bid = wp.get("lyrics")
    if not bid:
        return None
    try:
        ly = yt.get_lyrics(bid, timestamps=True)
    except KeyError:   # ytmusicapi revienta (cueRange) con algunas letras con tiempos: al menos la plana
        ly = yt.get_lyrics(bid)
    if not ly:
        return None
    if ly.get("hasTimestamps") and isinstance(ly.get("lyrics"), list):
        lineas = [
            {"t": int(l.start_time), "texto": str(l.text or "").strip()}
            for l in ly["lyrics"]
            if getattr(l, "start_time", None) is not None
        ]
        lineas.sort(key=lambda x: x["t"])
        res = _resultado("ytmusic", lineas, True)
        if res["lineas"]:
            return res
    elif isinstance(ly.get("lyrics"), str):
        ls, _ = parse_lrc(ly["lyrics"])
        res = _resultado("ytmusic", [dict(l, t=None) for l in ls], False)
        if res["lineas"]:
            return res
    return None


def de_ytmusic(artista, titulo, duracion=None):
    """Busca letra (preferiblemente sincronizada) en YouTube Music anonimo, localizando el tema por busqueda."""
    if not artista or not titulo:
        return None
    yt = _get_ytm_anon()
    vid = _buscar_ytm_candidato(yt, artista, titulo, duracion, exacto=True)
    if not vid:
        base = titulo_base(titulo)
        if base and base != titulo:
            vid = _buscar_ytm_candidato(yt, artista, base, duracion, exacto=False)
    if not vid:
        return None
    return de_ytmusic_vid(vid)


def _indice_vids():
    """ruta absoluta (NFC) -> videoId desde index.tsv, cacheado por mtime/tamano. La ultima linea gana."""
    try:
        st = os.stat(INDEX_TSV)
    except OSError:
        return {}
    sig = (st.st_mtime_ns, st.st_size)
    with _idx_lock:
        if _idx_cache["sig"] == sig:
            return _idx_cache["map"]
        m = {}
        try:
            with open(INDEX_TSV, encoding="utf-8", errors="replace") as fh:
                for linea in fh:
                    partes = linea.rstrip("\n").split("\t")
                    if len(partes) == 2 and _VID_RE.fullmatch(partes[0]):
                        m[unicodedata.normalize("NFC", partes[1])] = partes[0]
        except OSError:
            return {}
        _idx_cache["sig"], _idx_cache["map"] = sig, m
        return m


def vid_por_id(id_):
    """id de Navidrome -> videoId (via media_file.path y el indice de ytm-import), o None."""
    if not id_ or not config.has_navidrome_db(NAVIDROME_DB):
        return None
    try:
        con = sqlite3.connect(NAVIDROME_DB, uri=True, timeout=3)
        try:
            f = con.execute("SELECT path FROM media_file WHERE id=?", (id_,)).fetchone()
        finally:
            con.close()
    except Exception:
        return None
    if not f or not f[0]:
        return None
    ruta = unicodedata.normalize("NFC", f[0] if os.path.isabs(f[0]) else os.path.join(MUSIC_ROOT, f[0]))
    return _indice_vids().get(ruta)


def ruta_por_id(id_):
    """id de Navidrome -> ruta absoluta del fichero, o None."""
    if not config.has_navidrome_db(NAVIDROME_DB):
        return None
    try:
        con = sqlite3.connect(NAVIDROME_DB, uri=True, timeout=3)
        try:
            f = con.execute("SELECT path FROM media_file WHERE id=?", (id_,)).fetchone()
        finally:
            con.close()
    except Exception:
        return None
    if not f or not f[0]:
        return None
    return f[0] if os.path.isabs(f[0]) else os.path.join(MUSIC_ROOT, f[0])


# ---- ajuste de tiempos (fichero bajado del videoclip) ----
_aj_lock = threading.Lock()
_aj_cola = []            # [(clave, vid, ruta, artista, titulo)]
_aj_en_curso = set()                  # claves que el hilo está calculando
_aj_hilo = {"t": None}


def _aj_get(clave):
    try:
        with _lock:
            con = _con()
            try:
                f = con.execute("SELECT ts,json FROM letras WHERE k=?", (f"{CV}aj:{clave}",)).fetchone()
            finally:
                con.close()
        if not f:
            return None
        d = json.loads(f[1])
        ttl = (TTL_AJUSTE_ERROR if d.get("estado") == "error"
               else TTL_AJUSTE_SIN_PISTA if d.get("motivo") == "sin pista oficial" else TTL_AJUSTE)
        return d if time.time() - f[0] < ttl else None
    except Exception:
        return None


def _aj_put(clave, d):
    cache_put(f"{CV}aj:{clave}", d)


def _pistas_oficiales(yt, artista, titulo, dur_video):
    """videoIds de pistas del disco (ATV) con ese título y artista: las exactas primero."""
    import videoclip
    t, a = videoclip._norm(titulo), videoclip._norm(limpiar_artista(artista))
    if not t:
        return []
    puntuadas = []
    for i, r in enumerate(yt.search(f"{artista} {titulo}", filter="songs", limit=8) or []):
        if r.get("videoType") != "MUSIC_VIDEO_TYPE_ATV" or not r.get("videoId"):
            continue
        rt = videoclip._norm(r.get("title"))
        artistas = " ".join(videoclip._norm(x.get("name")) for x in r.get("artists") or [])
        if not rt or (t not in rt and rt not in t):
            continue
        if a and a.split()[0] not in artistas:
            continue
        d = r.get("duration_seconds")
        if dur_video and d and abs(d - dur_video) > 60:
            continue
        # título idéntico (con lo que va entre paréntesis: "En Directo", "Remix"...) y artista entero
        exacto = norm(r.get("title")) == norm(titulo)
        puntuadas.append((-exacto - (bool(a) and a in artistas), i, r["videoId"]))
    return [v for *_, v in sorted(puntuadas)]


def calcular_ajuste(vid, ruta, artista, titulo):
    """-> {"estado": "ok", "ms": desplazamiento, "ref": atv|None}. Lanza ante error de red
    o respuesta incompleta, para que el resultado caduque pronto y se reintente."""
    import tempfile
    import videoclip
    yt = _get_ytm_anon()
    tr = ((yt.get_watch_playlist(videoId=vid, limit=1) or {}).get("tracks") or [{}])[0]
    tipo = tr.get("videoType")
    if not tipo:
        raise RuntimeError("YouTube Music no dice el tipo de vídeo")
    if tipo != "MUSIC_VIDEO_TYPE_OMV":
        return {"estado": "ok", "ms": 0, "ref": None, "motivo": "no es videoclip"}
    env_fichero = videoclip.envolvente(videoclip.pcm_de(ruta))
    atvs = _pistas_oficiales(yt, artista, titulo, len(env_fichero) / videoclip.HZ)
    if not atvs:
        return {"estado": "ok", "ms": 0, "ref": None, "motivo": "sin pista oficial"}
    motivo, fallo = "", None
    for atv in atvs[:2]:
        try:
            with tempfile.TemporaryDirectory(prefix="letra-ajuste-") as d:
                env_pista = videoclip.envolvente(videoclip.pcm_de(videoclip.bajar_audio(YTDLP, atv, d)))
        except Exception as exc:          # p. ej. no disponible en la región: probar la siguiente
            fallo = exc
            continue
        # alinear verifica toda la pista por ventanas: con cortes o bloques desplazados no da "ok"
        r = videoclip.alinear(env_pista, env_fichero)
        if r.get("estado") == "ok":
            return {"estado": "ok", "ms": int(round(r["desfase"] * 1000)), "ref": atv}
        motivo = f"no alinea: {r.get('motivo', r.get('estado'))}"
    if fallo:                             # alguna no se pudo evaluar: reintentar pronto
        raise fallo
    return {"estado": "ok", "ms": 0, "ref": atvs[0], "motivo": motivo}


def _aj_trabajar():
    while True:
        with _aj_lock:
            if not _aj_cola:
                _aj_hilo["t"] = None
                return
            clave, vid, ruta, artista, titulo = _aj_cola.pop()   # el último pedido: el que suena
            _aj_en_curso.add(clave)
        try:
            if _aj_get(clave) is None:
                try:
                    d = calcular_ajuste(vid, ruta, artista, titulo)
                except Exception as exc:
                    d = {"estado": "error", "ms": 0, "motivo": str(exc)[:200]}
                _aj_put(clave, d)
        except Exception:
            pass                       # sin caché se recalcula en la próxima petición
        finally:
            with _aj_lock:
                _aj_en_curso.discard(clave)


def ajuste(vid, ruta, artista, titulo):
    """-> (ms, estado): estado None si el desfase es definitivo, "pendiente" mientras se calcula
    y "error" si falló hace poco (se reintenta al caducar). Sin vid o sin fichero no hay ajuste."""
    if not vid or not ruta:
        return 0, None
    try:
        st = os.stat(ruta)
    except OSError:
        return 0, None
    clave = f"{vid}:{st.st_size}:{st.st_mtime_ns}"   # fichero bajado otra vez/recortado: otro desfase
    d = _aj_get(clave)
    if d is not None:
        return int(d.get("ms") or 0), ("error" if d.get("estado") == "error" else None)
    with _aj_lock:
        if clave not in _aj_en_curso:
            _aj_cola[:] = [x for x in _aj_cola if x[0] != clave]   # al final: es la que suena
            if len(_aj_cola) >= 50:
                _aj_cola.pop(0)
            _aj_cola.append((clave, vid, ruta, artista, titulo))
        t = _aj_hilo["t"]
        if t is None or not t.is_alive():
            _aj_hilo["t"] = threading.Thread(target=_aj_trabajar, daemon=True, name="letras-ajuste")
            _aj_hilo["t"].start()
    return 0, "pendiente"


def ajustada(res, ms, estado):
    """Copia de la respuesta con los tiempos desplazados `ms` (sin tocar la caché)."""
    if not res or not res.get("sincronizada"):
        return res
    out = dict(res)
    if ms:
        out["lineas"] = [dict(l, t=max(0, l["t"] + ms)) if l.get("t") is not None else l
                         for l in res.get("lineas") or []]
        out["ajuste_ms"] = ms
    if estado:
        out["ajuste"] = estado
    return out


# ---- letra incrustada ya desplazada ----
# ytm-import, al bajar un videoclip sin pista del disco utilizable, puede escribir la letra
# YA desplazada para que Navidrome/la APK la lean bien. La marca "<ms>:<huella de la letra>" evita
# que la web la desplace otra vez; si alguien reescribe la letra la huella deja de cuadrar y la
# marca se ignora (la letra nueva vuelve a venir temporizada para la pista del disco).
MARCA_AJUSTE = "MUSIKITA_LRC_AJUSTE"
_TS_LRC = re.compile(r"\[(\d+):(\d{1,2})(?:[.:](\d{1,3}))?\]")


def huella_letra(texto):
    limpio = "\n".join(l.strip() for l in (texto or "").strip().splitlines())
    return hashlib.sha1(limpio.encode("utf-8")).hexdigest()[:12]


def desplazar_lrc(texto, ms):
    """Texto LRC con todas las marcas de tiempo movidas `ms` (nunca por debajo de 0)."""
    def uno(m):
        ms_frac = int((m.group(3) or "0").ljust(3, "0")[:3])
        total = max(0, (int(m.group(1)) * 60 + int(m.group(2))) * 1000 + ms_frac + int(ms))
        mm, resto = divmod(total, 60000)
        ss, mil = divmod(resto, 1000)
        return f"[{mm:02d}:{ss:02d}.{mil // 10:02d}]"
    return _TS_LRC.sub(uno, texto or "")


def _valor_texto(v):
    if hasattr(v, "text"):
        v = v.text
    if isinstance(v, (list, tuple)):
        v = v[0] if v else ""
    if isinstance(v, bytes):
        v = v.decode("utf-8", "replace")
    return str(v or "")


def _letra_de(audio):
    """Letra incrustada de un fichero mutagen (misma regla que ytm-import._leer_letra_actual)."""
    if not audio or not audio.tags:
        return ""
    usl = [k for k in audio.tags.keys() if str(k).startswith("USLT")]
    if usl:
        k = next((k for k in usl if getattr(audio.tags[k], "desc", "") == ""), usl[0])
        return _valor_texto(audio.tags[k])
    for k, v in audio.tags.items():
        kl = str(k).lower()
        if kl == "lyrics" or kl == "\xa9lyr" or kl.startswith("lyrics"):
            return _valor_texto(v)
    return ""


def escribir_marca_ajuste(ruta, ms):
    """Anota en el fichero que su letra incrustada ya lleva `ms` de desplazamiento. Llamar DESPUES
    de escribir la letra: la huella es la de la letra que hay ahora."""
    import mutagen
    from mutagen.aac import AAC
    from mutagen.id3 import ID3, TXXX
    from mutagen.mp3 import MP3
    from mutagen.mp4 import MP4, MP4FreeForm
    audio = mutagen.File(str(ruta))
    if audio is None:
        return False
    valor = f"{int(ms)}:{huella_letra(_letra_de(audio))}"
    if isinstance(audio, MP4):
        audio["----:com.apple.iTunes:" + MARCA_AJUSTE] = [MP4FreeForm(valor.encode())]
    elif isinstance(audio, MP3) or isinstance(audio.tags, ID3):
        if audio.tags is None:
            audio.add_tags()
        audio.tags.delall("TXXX:" + MARCA_AJUSTE)
        audio.tags.add(TXXX(encoding=3, desc=MARCA_AJUSTE, text=valor))
    elif isinstance(audio, AAC) or audio.tags is None:
        return False                       # AAC suelto: no admite etiquetas
    else:
        audio[MARCA_AJUSTE] = valor        # vorbis (opus, ogg, flac)
    audio.save()
    return True


def _tiempos_lrc(texto):
    return sorted((int(m.group(1)) * 60 + int(m.group(2))) * 1000 + int((m.group(3) or "0").ljust(3, "0")[:3])
                  for m in _TS_LRC.finditer(texto or ""))


def es_la_incrustada(res, ruta):
    """True si la letra sincronizada `res` es la que lleva el fichero (mismos tiempos que su LRC):
    una copia en cache o en la DB de Navidrome anterior a reescribirla no lo es."""
    try:
        import mutagen
        emb = _tiempos_lrc(_letra_de(mutagen.File(str(ruta))))
        srv = sorted(l["t"] for l in (res.get("lineas") or []) if l.get("t") is not None)
        if not emb or not srv:
            return False
        if len(emb) == len(srv):                       # mismos tiempos uno a uno
            return all(abs(a - b) <= 20 for a, b in zip(emb, srv))
        # el parser descarto/fusiono lineas: extremos iguales y cada tiempo servido casa, EN ORDEN, con uno
        # distinto del fichero (una LRC de otra fuente casa a lo sumo en los extremos); no puede faltar casi todo
        if len(srv) * 2 < len(emb) or abs(emb[0] - srv[0]) > 20 or abs(emb[-1] - srv[-1]) > 20:
            return False
        i = 0
        for t in srv:
            while i < len(emb) and emb[i] < t - 20:
                i += 1
            if i >= len(emb) or abs(emb[i] - t) > 20:
                return False
            i += 1
        return True
    except Exception:
        return False


def marca_ajuste(ruta):
    """ms ya aplicados a la letra incrustada de `ruta` (0 si no hay marca o ya no corresponde a la letra)."""
    try:
        import mutagen
        audio = mutagen.File(str(ruta))
        if audio is None or not audio.tags:
            return 0
        valor = ""
        for k, v in audio.tags.items():
            if MARCA_AJUSTE.lower() in str(k).lower():
                valor = _valor_texto(v)
                break
        ms, _, huella = valor.partition(":")
        if not huella or huella != huella_letra(_letra_de(audio)):
            return 0
        return int(ms)
    except Exception:
        return 0


# ---- cache ----
def _con():
    con = sqlite3.connect(DB_CACHE, timeout=5)
    con.execute("CREATE TABLE IF NOT EXISTS letras (k TEXT PRIMARY KEY, ts REAL, json TEXT)")
    return con


def cache_get(k):
    try:
        with _lock:
            con = _con()
            try:
                f = con.execute("SELECT ts,json FROM letras WHERE k=?", (k,)).fetchone()
            finally:
                con.close()
    except Exception:
        return None
    if not f:
        return None
    try:
        d = json.loads(f[1])
        ttl = TTL_POS if d.get("sincronizada") else TTL_NEG
    except Exception:
        return None
    return d if time.time() - f[0] < ttl else None


def cache_put(k, d):
    try:
        with _lock:
            con = _con()
            try:
                con.execute("INSERT OR REPLACE INTO letras VALUES (?,?,?)",
                            (k, time.time(), json.dumps(d, ensure_ascii=False)))
                con.commit()
            finally:
                con.close()
    except Exception:
        pass


def validar(args):
    """-> (params dict, error str|None). Longitudes y tipos."""
    out = {}
    for campo, tope in (("id", 64), ("artista", MAX_LEN), ("titulo", MAX_LEN), ("album", MAX_LEN)):
        v = (args.get(campo) or "").strip()
        if len(v) > tope:
            return None, f"{campo} demasiado largo"
        out[campo] = v
    if out["id"] and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", out["id"]):
        return None, "id invalido"
    vid = (args.get("vid") or "").strip()
    if vid and not _VID_RE.fullmatch(vid):
        return None, "vid invalido"
    out["vid"] = vid
    d = args.get("duracion")
    try:
        out["duracion"] = float(d) if d not in (None, "") else None
        if out["duracion"] is not None and not (0 < out["duracion"] < 36000):
            return None, "duracion invalida"
    except ValueError:
        return None, "duracion invalida"
    if not out["id"] and not (out["artista"] and out["titulo"]):
        return None, "falta id o artista+titulo"
    fuente = args.get("fuente", "auto")
    if fuente not in ("auto", "lrclib", "ytmusic", "navidrome"):
        return None, "fuente no válida"
    if fuente in ("lrclib", "ytmusic") and not (out["artista"] and out["titulo"]):
        return None, "Esta fuente necesita artista y título"
    if fuente != "auto":
        out["fuente"] = fuente
    return out, None


def meta_por_id(id_):
    if not config.has_navidrome_db(NAVIDROME_DB):
        return None
    try:
        con = sqlite3.connect(NAVIDROME_DB, uri=True, timeout=3)
        try:
            return con.execute("SELECT artist,title,album,duration FROM media_file WHERE id=?",
                               (id_,)).fetchone()
        finally:
            con.close()
    except Exception:
        return None


def buscar(p, auth=None):
    fuente = p.get("fuente", "auto")
    if fuente == "auto":
        res, _ = _buscar(p, auth)
    else:
        # Las selecciones manuales no deben contaminar la caché automática.
        artista, titulo = p["artista"], p["titulo"]
        try:
            if fuente == "navidrome":
                res = de_navidrome_http(p["id"], artista, titulo, auth)
            elif not artista or not titulo:
                return vacio()
            elif fuente == "lrclib":
                res = de_lrclib(artista, titulo, p["album"], p["duracion"])
            else:
                res = de_ytmusic(artista, titulo, p["duracion"])
        except (requests.RequestException, ValueError, KeyError, TypeError):
            return vacio()
        if not res:
            return vacio()
    # Todas las fuentes (YTM, LRCLIB y la incrustada, que pone ytm-import desde ellas) vienen
    # temporizadas para la pista del disco; si el fichero salió del videoclip, se desplazan.
    # El vid es solo el del índice del fichero: el que mande el cliente no fija el desfase.
    vid = vid_por_id(p["id"]) if p["id"] else ""
    if not res.get("sincronizada") or not vid:
        return res
    m = meta_por_id(p["id"])          # los de Navidrome: el desfase se guarda por fichero
    artista, titulo = ((m[0], m[1]) if m and m[0] and m[1] else (p["artista"], p["titulo"]))
    ruta = ruta_por_id(p["id"])
    ms, estado = ajuste(vid, ruta, artista, titulo)
    if res.get("fuente") == "navidrome" and ruta:
        # la letra incrustada puede venir ya desplazada por ytm-import: no se desplaza dos veces
        ya = marca_ajuste(ruta) if vid and res.get("sincronizada") and es_la_incrustada(res, ruta) else 0
        if ya:
            ms = (ms - ya) if estado is None else 0
    return ajustada(res, ms, estado)


def _buscar(p, auth=None):
    """-> (resultado, videoId del fichero o "")."""
    id_ = p["id"]
    if id_ and not (p["artista"] and p["titulo"]):
        m = meta_por_id(id_)
        if m:
            p = dict(p, artista=p["artista"] or m[0] or "", titulo=p["titulo"] or m[1] or "",
                     album=p["album"] or m[2] or "", duracion=p["duracion"] or m[3])
    vid = p.get("vid") or (vid_por_id(id_) if id_ else None) or ""
    artista, titulo = limpiar_artista(p["artista"]), limpiar_titulo(p["titulo"])
    album, dur = p["album"], p["duracion"]
    km = f"{CV}t:{norm(artista)}|{norm(titulo)}|{int((dur or 0) // 5)}"
    kvid = f"{CV}vid:{vid}" if vid else None
    for kk in ([kvid] if kvid else ([f"{CV}id:{id_}"] if id_ else []) + [km]):
        c = cache_get(kk)
        if c:
            return c, vid

    mejor, kid, error = None, None, False

    def tomar(r, k=None):
        """Registra candidato; True si es sincronizada (definitiva). Plana: gana la primera en orden."""
        nonlocal mejor, kid
        if not r:
            return False
        if r["sincronizada"]:
            mejor, kid = r, k
            return True
        if mejor is None:
            mejor, kid = r, k
        return False

    hecho, err_vid = False, False
    if vid:   # (a) YouTube Music exacto por videoId (sin filtro de sanidad: es la fuente de referencia)
        try:
            hecho = tomar(de_ytmusic_vid(vid))
        except Exception:
            error = err_vid = True
    if not hecho:   # (b) Navidrome (incrustada)
        nav = de_navidrome_db(id_, None, None) if id_ else None   # solo por id: segura bajo su id
        k = f"{CV}id:{id_}" if nav else None
        if not nav:
            nav = de_navidrome_db(None, artista or p["artista"], titulo or p["titulo"]) \
                or de_navidrome_http(id_, artista, titulo, auth)
        hecho = tomar(_saneada(nav, dur), k)
    if not hecho and artista and titulo:   # (c) YouTube Music por busqueda
        try:
            hecho = tomar(_saneada(de_ytmusic(artista, titulo, dur), dur))
        except Exception:
            error = True
    if not hecho and artista and titulo:   # (d) LRCLIB
        try:
            lr = de_lrclib(artista, titulo, album, dur)
            if lr and lr.pop("_parcial", False):
                error = True
            hecho = tomar(_saneada(lr, dur))
        except Exception:
            error = True

    if mejor:
        if not (error and not mejor["sincronizada"]):
            for kk in ([kvid] if kvid and not err_vid else []) + [kid or km]:
                cache_put(kk, mejor)
        return mejor, vid
    if not error:
        for kk in ([kvid] if kvid else []) + [km]:
            cache_put(kk, vacio())
    return vacio(), vid
