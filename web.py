#!/usr/bin/env python3
"""Buscador web de YouTube Music que descarga a la biblioteca de Navidrome / OpenSubsonic.

Busca con ytmusicapi, muestra caratula + titulo + artista, y al pulsar "Bajar" encola
un trabajo que ejecuta `ytm-import` (album o tema). Las descargas van de una en una en
un hilo aparte para no saturar el LXC ni pisarse entre ellas.
"""
import shutil
import hashlib
import json
import queue
import os
import sqlite3
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from flask import Flask, g, jsonify, request, Response, stream_with_context, send_from_directory
import requests
from ytmusicapi import YTMusic

import config
import actualizar
import videoclip

import cache_video
import web_session
import catalogo
import fiesta
import porusuario
import cuentayt

AUTH = config.CONFIG_DIR / "auth.json"
INDEX = config.STATE_DIR / "index.tsv"
ESCUCHAS = config.STATE_DIR / "escuchas.db"
NAVIDROME = config.navidrome_ro_uri()
YTM_IMPORT = config.YTM_IMPORT_BIN
YTM_RECOMENDAR = config.YTM_RECOMENDAR_BIN


def _cmd_tool(tool, *args):
    """Ejecuta scripts propios de ./bin/ con el mismo intérprete Python (venv) que web.py."""
    try:
        resolved = Path(tool).resolve()
        if resolved.parent == (config.APP_DIR / "bin").resolve():
            return [sys.executable, str(resolved), *args]
    except OSError:
        pass
    return [tool, *args]
YTDLP = config.YTDLP_BIN
# m4a primero: el opus en webm no lo tragan iOS ni Safari, el AAC lo toca todo el mundo
FORMATO = "bestaudio[ext=m4a]/bestaudio"
VIDA_URL = 2 * 3600     # las URLs de googlevideo caducan; se piden de nuevo pasado esto
MAX_HISTORIAL = 40
ADMIN_LIBRARY_PATH = config.ADMIN_LIBRARY_PATH

STATIC_DIR = Path(os.environ.get("YTM_STATIC_DIR") or Path(__file__).resolve().parent / "static")
NAVIDROME_HTTP = config.SUBSONIC_URL

app = Flask(__name__, static_folder=str(STATIC_DIR), static_url_path="/static")
trabajos = []            # los mas nuevos primero
trabajos_lock = threading.Lock()
cola = queue.Queue()


_api = {"yt": None, "t": 0.0}
_api_lock = threading.Lock()


def api():
    # crear el cliente con sesion iniciada cuesta mas de un segundo (pide datos de la cuenta):
    # se reutiliza media hora en vez de montarlo en cada peticion
    with _api_lock:
        if _api["yt"] is None or time.time() - _api["t"] > 1800:
            _api["yt"] = cuentayt.abrir(AUTH) if AUTH.exists() else cuentayt.ampliar_pool(YTMusic())
            _api["t"] = time.time()
        return _api["yt"]


def usuario_ligero():
    """Usuario de la peticion SIN verificarlo (solo para filtrar lo que se muestra, no para
    autorizar nada): `u` de Subsonic con alias, o admin si no hay peticion/credenciales."""
    from flask import has_request_context
    if not has_request_context():
        return porusuario.ADMIN
    return porusuario.canon(auth_peticion().get("u"))


def filtro_bibliotecas(user, col="library_id"):
    """(sql, params) que limita una consulta a las bibliotecas de Navidrome que ve el usuario.
    Si MUSIKITA_ADMIN_LIBRARY_PATH esta definido, limita al admin a esa biblioteca; por defecto
    el admin ve todas las suyas. El resto de usuarios ve solo las asignadas en user_library."""
    if (user or porusuario.ADMIN) == porusuario.ADMIN:
        if ADMIN_LIBRARY_PATH:
            return f" AND {col} IN (SELECT id FROM library WHERE path = ?)", (str(ADMIN_LIBRARY_PATH),)
        return "", ()
    return (f" AND {col} IN (SELECT ul.library_id FROM user_library ul JOIN user u ON u.id = ul.user_id"
            " WHERE lower(u.user_name) = ?)", (user,))


def ids_descargados(user=None):
    """videoIds que ya estan en la biblioteca, para marcar los resultados. Cada cuenta
    tiene su indice (index-<usuario>.tsv) ademas del comun."""
    user = user or usuario_ligero()
    ficheros = [INDEX]
    if user != porusuario.ADMIN and re.fullmatch(r"[a-z0-9_-]{1,32}", user or ""):
        ficheros.append(INDEX.with_name(f"index-{user}.tsv"))
    ids = set()
    for fichero in ficheros:
        if fichero.exists():
            ids |= {l.split("\t")[0] for l in fichero.read_text().splitlines() if "\t" in l}
    return ids


def portada(obj, ancho=160):
    # get_watch_playlist (la mezcla/radio) usa "thumbnail" en singular; la busqueda
    # normal usa "thumbnails" en plural
    thumbs = obj.get("thumbnails") or obj.get("thumbnail") or []
    if not thumbs:
        return ""
    url = thumbs[-1]["url"]
    # las miniaturas de Google aceptan el tamano en la propia URL: pedimos una chica
    return re.sub(r"=w\d+-h\d+", f"=w{ancho}-h{ancho}", url)


def normalizar(nombre):
    plano = unicodedata.normalize("NFKD", nombre or "")
    plano = "".join(c for c in plano if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", plano.lower())


def albumes_en_biblioteca(user=None):
    """{artista|album} normalizado, para marcar lo que ya esta bajado. Desde un hilo sin
    contexto de peticion hay que pasar `user` (usuario_ligero daria siempre admin)."""
    if not config.has_navidrome_db(NAVIDROME):
        return set()
    try:
        nav = sqlite3.connect(NAVIDROME, uri=True)
        sql_b, par_b = filtro_bibliotecas(user or usuario_ligero())
        claves = {normalizar(a) + "|" + normalizar(b)
                  for a, b in nav.execute("SELECT album_artist, name FROM album WHERE 1=1" + sql_b, par_b)}
        nav.close()
        return claves
    except sqlite3.Error:
        return set()


def canciones_en_biblioteca(user=None):
    """{artista|titulo} normalizado. Un sencillo ya bajado vive en el album "Sencillos",
    asi que por nombre de album no se le reconoce: hay que mirar el titulo del tema."""
    if not config.has_navidrome_db(NAVIDROME):
        return set()
    try:
        nav = sqlite3.connect(NAVIDROME, uri=True)
        sql_b, par_b = filtro_bibliotecas(user or usuario_ligero())
        claves = {normalizar(a) + "|" + normalizar(b)
                  for a, b in nav.execute(
                      "SELECT artist, title FROM media_file WHERE missing=0" + sql_b, par_b)}
        nav.close()
        return claves
    except sqlite3.Error:
        return set()


def esta(claves, artista, titulo):
    """Mira artista|titulo en un conjunto de la biblioteca; con varios artistas prueba
    tambien solo el primero, que es como suele quedar etiquetado."""
    t = normalizar(titulo)
    if not t:
        return False
    primero = (artista or "").split(",")[0]
    return (normalizar(artista) + "|" + t in claves) or (normalizar(primero) + "|" + t in claves)


def nombres(obj):
    return ", ".join(a["name"] for a in (obj.get("artists") or []) if a.get("name"))


def ficha_album(yt, bid):
    """Ficha de un disco de YouTube Music, recordada: su lista de temas no cambia."""
    if bid not in _fichas:
        ficha = yt.get_album(bid)
        if len(_fichas) > 2000:
            _fichas.clear()
        _fichas[bid] = ficha
    return _fichas[bid]


def faltan_del_album(ficha, ya, canciones):
    """Cuantos temas del disco no estan en la biblioteca, con el mismo criterio que
    /api/temas. Que exista un album con ese nombre no basta para darlo por bajado: con un
    solo tema suelto bajado ya existe, y el disco salia como completo."""
    return sum(1 for t in (ficha.get("tracks") or [])
               if t.get("videoId") and t["videoId"] not in ya
               and not esta(canciones, nombres(t) or nombres(ficha), t.get("title")))


_TOTAL_RE = re.compile(r"^>> '.*': (\d+) temas")
_FILA_SIN_TEMA = re.compile(r"^\s*(\? no encontrado|! error de red)")
TOPE_INFORME = 300      # nombres por lista que se devuelven a la UI


def leer_informe(ruta):
    """Informe JSON que deja ytm-import al acabar (encontrados / dudosos / no encontrados)."""
    if not ruta:
        return None
    try:
        datos = json.loads(Path(ruta).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(datos, dict):
        return None
    out = {}
    for clave in ("encontrados", "dudosos", "no_encontrados", "errores", "fallidos"):
        lista = datos.get(clave)
        lista = lista if isinstance(lista, list) else []
        out[clave] = lista[:TOPE_INFORME]
        out["n_" + clave] = len(lista)
    return out


def recortar_historial():
    """Con trabajos_lock. El límite solo afecta a los trabajos ya terminados.

    Los dos tipos de alta consultan esta misma lista para evitar duplicados.
    También se usa para contar las importaciones pendientes y ver su progreso.
    """
    if len(trabajos) <= MAX_HISTORIAL:
        return
    # Mantener el orden de alta de la interfaz, pero dar a una importación lenta
    # la misma ventana para consultar su resultado que a las descargas rápidas.
    terminados = [t for t in trabajos if t["estado"] in ("listo", "error")]
    if len(terminados) > MAX_HISTORIAL:
        terminados.sort(key=lambda t: t.get("fin_cola", 0), reverse=True)
        antiguos = {id(t) for t in terminados[MAX_HISTORIAL:]}
        trabajos[:] = [t for t in trabajos if id(t) not in antiguos]


def trabajador():
    """Hilo que consume la cola. Corren TRABAJADORES a la vez (el LXC tiene 2 cores)."""
    while True:
        trabajo = cola.get()
        with trabajos_lock:
            trabajo["estado"] = "bajando"
            trabajo["arranque"] = time.time()
        cmd = _cmd_tool(YTM_IMPORT, *trabajo["cmd"]) if trabajo.get("cmd") else \
            _cmd_tool(YTM_IMPORT, trabajo["modo"], trabajo["ref"], *trabajo.get("extra", []))
        try:
            entorno = dict(os.environ, PYTHONUNBUFFERED="1")
            if trabajo.get("silencio"):
                entorno["YTM_SILENCIO"] = "1"
            if trabajo.get("informe_ruta"):
                entorno["YTM_INFORME"] = trabajo["informe_ruta"]
            entorno.update(trabajo.get("env") or {})
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, bufsize=1, env=entorno)
            for linea in proc.stdout:
                linea = linea.rstrip()
                if not linea:
                    continue
                with trabajos_lock:
                    trabajo["ultima"] = linea[:120]
                    if linea.lstrip().startswith(("+", "~", "=")):
                        trabajo["hechos"] += 1
                    elif trabajo.get("importar") and _FILA_SIN_TEMA.match(linea):
                        # no encontrado / error reintentable: no llegara un "+": cuenta aqui.
                        # (un "? dudoso" NO cuenta: su tema se descarga y ya cuenta como "+")
                        trabajo["hechos"] += 1
                    if trabajo.get("total"):
                        trabajo["hechos"] = min(trabajo["hechos"], trabajo["total"])
                    m = _TOTAL_RE.match(linea)
                    if m and not trabajo.get("sin_total"):     # varias listas: ese total no es del trabajo
                        trabajo["total"] = int(m.group(1))
            proc.wait()
            informe = leer_informe(trabajo.get("informe_ruta"))
            with trabajos_lock:
                if informe:
                    trabajo["informe"] = informe
                trabajo["estado"] = "listo" if proc.returncode == 0 else "error"
                if proc.returncode != 0:
                    trabajo["ultima"] = f"ytm-import salio con codigo {proc.returncode}"
                trabajo["fin_cola"] = time.monotonic_ns()
                recortar_historial()
        except Exception as exc:
            with trabajos_lock:
                trabajo["estado"] = "error"
                trabajo["ultima"] = str(exc)[:160]
                trabajo["fin_cola"] = time.monotonic_ns()
                recortar_historial()
        finally:
            for ruta in (trabajo.pop("temporal", None), trabajo.get("informe_ruta")):
                if ruta:
                    try:
                        os.unlink(ruta)
                    except OSError:
                        pass
            cola.task_done()


TRABAJADORES = 2
for _ in range(TRABAJADORES):
    threading.Thread(target=trabajador, daemon=True).start()


PAG_TEMAS = 20
PAG_ALBUMES = 10
VIDA_BUSQUEDA = 600      # s que se guarda una busqueda para servir las paginas siguientes
TOPE_BUSQUEDA = 500
_busquedas = {}          # (filtro, consulta) -> {"t", "items", "limite"}
_busquedas_lock = threading.Lock()
_busquedas_cerrojos = {}
_fichas = {}             # browseId -> ficha del sencillo


def resultados(filtro, consulta, hacen_falta):
    """Resultados crudos de YouTube Music, sin repetidos, con al menos `hacen_falta` si los
    hay. ytmusicapi no sabe pedir "la pagina N": solo "dame al menos tantos", asi que se
    guarda la lista y, si se queda corta, se vuelve a pedir mas honda. Devuelve
    (items, agotado)."""
    clave = (filtro, consulta.lower())
    campo = "videoId" if filtro == "songs" else "browseId"   # discos y artistas: browseId

    def guardado():
        c = _busquedas.get(clave)
        if c and time.time() - c["t"] < VIDA_BUSQUEDA:
            agotado = len(c["items"]) < c["limite"] or c["limite"] >= TOPE_BUSQUEDA
            if len(c["items"]) >= hacen_falta or agotado:
                return c["items"], agotado, c["limite"]
            return None, False, c["limite"]
        return None, False, 0

    with _busquedas_lock:
        items, agotado, limite = guardado()
        if items is not None:
            return items, agotado
        cerrojo = _busquedas_cerrojos.setdefault(clave, threading.Lock())
    with cerrojo:        # que dos peticiones iguales no pregunten dos veces a YouTube
        with _busquedas_lock:
            items, agotado, limite = guardado()
            if items is not None:
                return items, agotado
        # limit=10 es una sola peticion (trae ~20); mas hondo, una peticion por cada ~20
        nuevo_limite = 10 if not limite and hacen_falta <= PAG_TEMAS + 1 else \
            min(TOPE_BUSQUEDA, max(100, limite * 2, hacen_falta))
        vistos, items = set(), []
        for r in api().search(consulta, filter=filtro, limit=nuevo_limite):
            k = r.get(campo)
            if k and k not in vistos:
                vistos.add(k)
                items.append(r)
        with _busquedas_lock:
            _busquedas[clave] = {"t": time.time(), "items": items, "limite": nuevo_limite}
            if len(_busquedas) > 80:
                for vieja in sorted(_busquedas, key=lambda k: _busquedas[k]["t"])[:20]:
                    _busquedas.pop(vieja, None)
                    _busquedas_cerrojos.pop(vieja, None)
        return items, len(items) < nuevo_limite or nuevo_limite >= TOPE_BUSQUEDA


def adelantar(filtro, consulta, hacen_falta):
    """Deja pedida la tanda siguiente en segundo plano: asi "cargar mas" sale al instante."""
    def tarea():
        try:
            resultados(filtro, consulta, hacen_falta)
        except Exception:
            pass
    # con retraso: el LXC tiene 2 nucleos y, si arranca ya, le quita tiempo a la respuesta
    # que el usuario esta esperando
    hilo = threading.Timer(1.5, tarea)
    hilo.daemon = True
    hilo.start()


def anio_de(item):
    """Año aproximado que trae YouTube Music. 0 y vacío no se enseñan."""
    if not isinstance(item, dict):
        return ""
    y = item.get("year")
    if y in (None, "", 0, "0"):
        return ""
    return str(y)


def pagina_temas(consulta, pagina, ya, user=None):
    desde, hasta = pagina * PAG_TEMAS, (pagina + 1) * PAG_TEMAS
    items, agotado = resultados("songs", consulta, hasta + 1)
    canciones = canciones_en_biblioteca(user)
    temas = [{
        "id": s["videoId"], "titulo": s.get("title") or "", "artista": nombres(s),
        "album": (s.get("album") or {}).get("name") if isinstance(s.get("album"), dict) else "",
        "duracion": s.get("duration") or "", "portada": portada(s), "anio": anio_de(s),
        "ya": s["videoId"] in ya or esta(canciones, nombres(s), s.get("title")),
    } for s in items[desde:hasta]]
    mas = len(items) > hasta or not agotado
    if not agotado:
        adelantar("songs", consulta, hasta + PAG_TEMAS * 4 + 1)
    return temas, mas


def pagina_albumes(consulta, pagina, ya, user=None):
    desde, hasta = pagina * PAG_ALBUMES, (pagina + 1) * PAG_ALBUMES
    items, agotado = resultados("albums", consulta, hasta + 1)
    crudos = items[desde:hasta]
    if not agotado:
        adelantar("albums", consulta, hasta + PAG_ALBUMES * 4 + 1)
    yt = api()
    # YouTube Music mete los sencillos entre los albumes. Los marca con type="Single", pero
    # para bajarlos como tema hace falta el videoId, que solo viene en la ficha: se pide
    # solo la de los sencillos (la de un disco entero es lo que mas tarda en leerse) y se
    # recuerda, que al cargar mas o repetir busqueda salen los mismos.
    # Tambien se pide la de los discos que ya suenan a bajados, para comprobar que estan
    # enteros (son pocos por busqueda).
    discos, canciones = albumes_en_biblioteca(user), canciones_en_biblioteca(user)

    def ficha(a):
        if a.get("type") != "Single" and not esta(discos, nombres(a), a.get("title")):
            return None
        try:
            return ficha_album(yt, a["browseId"])
        except Exception:
            return None
    with ThreadPoolExecutor(max_workers=10) as ex:
        fichas = list(ex.map(ficha, crudos))

    albumes, sueltos = [], []
    for a, detalle in zip(crudos, fichas):
        temas_alb = (detalle or {}).get("tracks") or []
        if (a.get("type") == "Single" and detalle is not None and len(temas_alb) == 1
                and temas_alb[0].get("videoId")):
            pista = temas_alb[0]
            sueltos.append({
                "id": pista["videoId"],
                "titulo": pista.get("title") or a.get("title") or "",
                "artista": nombres(a) or nombres(pista),
                "album": "", "duracion": pista.get("duration") or "",
                "portada": portada(a), "anio": anio_de(pista) or anio_de(a),
                "ya": pista["videoId"] in ya,
            })
            continue
        albumes.append({
            "id": a["browseId"], "titulo": a.get("title") or "", "artista": nombres(a),
            "anio": a.get("year") or "", "portada": portada(a),
            "temas": len(temas_alb) or None,
            "ya": (esta(discos, nombres(a), a.get("title"))
                   and (detalle is None or faltan_del_album(detalle, ya, canciones) == 0)),
        })
    return albumes, sueltos, len(items) > hasta or not agotado


def artistas_de(consulta):
    try:
        items, _ = resultados("artists", consulta, 1)
    except Exception:
        return []
    return [{"id": a["browseId"], "nombre": a.get("artist") or "", "portada": portada(a)}
            for a in items[:3] if a.get("artist")]


artistas_cache = {}      # channelId -> (cuando, ficha)
artistas_nombre_cache = {}  # nombre normalizado -> (cuando, channelId)
_CID_RE = re.compile(r"[A-Za-z0-9_-]{8,64}")


def _resolver_canal_por_nombre(nombre):
    """Resuelve el channelId de YouTube Music a partir del nombre del artista."""
    nombre = (nombre or "").strip()
    if not nombre or len(nombre) > 200:
        return None
    clave = normalizar(nombre)
    if not clave:
        return None
    try:
        subs = json.loads(SUSCRIPCIONES.read_text()) if SUSCRIPCIONES.exists() else []
    except ValueError:
        subs = []
    for s in subs:
        if s.get("tipo") == "artista" and normalizar(s.get("nombre") or "") == clave:
            sid = (s.get("id") or "").strip()
            if _CID_RE.fullmatch(sid):
                return sid
    guardado = artistas_nombre_cache.get(clave)
    if guardado and time.time() - guardado[0] < 86400:
        return guardado[1]
    candidatos = artistas_de(nombre)
    if not candidatos:
        return None
    elegido = next((a for a in candidatos if normalizar(a.get("nombre") or "") == clave), None)
    if not elegido:
        return None
    cid = (elegido.get("id") or "").strip()
    if not _CID_RE.fullmatch(cid):
        return None
    artistas_nombre_cache[clave] = (time.time(), cid)
    if len(artistas_nombre_cache) > 500:
        artistas_nombre_cache.clear()
    return cid


@app.get("/api/artista")
def artista():
    """Discografia entera de un artista: la busqueda de discos de YouTube Music da unos
    veinte y mezclados; por aqui salen todos los suyos."""
    cid = (request.args.get("id") or "").strip()
    nombre = (request.args.get("nombre") or "").strip()
    if not cid and nombre:
        cid = _resolver_canal_por_nombre(nombre)
        if not cid:
            return jsonify({"error": "artista no encontrado"}), 404
    elif not _CID_RE.fullmatch(cid):
        return jsonify({"error": "id no valido"}), 400
    guardada = artistas_cache.get(cid)
    if guardada and time.time() - guardada[0] < 3600:
        ficha = guardada[1]
    else:
        try:
            yt = api()
            art = yt.get_artist(cid)

            def todos(seccion):
                sec = art.get(seccion) or {}
                lista = sec.get("results") or []
                if sec.get("browseId") and sec.get("params"):
                    try:
                        lista = yt.get_artist_albums(sec["browseId"], sec["params"]) or lista
                    except Exception:
                        pass
                return [{"id": a["browseId"], "titulo": a.get("title") or "",
                         "anio": a.get("year") or "", "portada": portada(a)}
                        for a in lista if a.get("browseId")]
            with ThreadPoolExecutor(max_workers=2) as ex:
                f_a, f_s = ex.submit(todos, "albums"), ex.submit(todos, "singles")
                ficha = {"id": cid, "nombre": art.get("name") or "",
                         "portada": portada(art, 320),
                         "albumes": f_a.result(), "sencillos": f_s.result()}
        except Exception as exc:
            return jsonify({"error": str(exc)[:160]}), 502
        artistas_cache[cid] = (time.time(), ficha)
        if len(artistas_cache) > 200:
            artistas_cache.clear()
    discos, canciones, ya = albumes_en_biblioteca(), canciones_en_biblioteca(), ids_descargados()
    yt = api()

    def uno(a):
        """Un disco solo cuenta como bajado si estan todos sus temas."""
        if not esta(discos, ficha["nombre"], a["titulo"]):
            return dict(a, artista=ficha["nombre"], temas=None, ya=False)
        try:
            det = ficha_album(yt, a["id"])
        except Exception:
            return dict(a, artista=ficha["nombre"], temas=None, ya=True)
        n = sum(1 for t in (det.get("tracks") or []) if t.get("videoId"))
        return dict(a, artista=ficha["nombre"], temas=n or None,
                    ya=faltan_del_album(det, ya, canciones) == 0)

    def marcar(lista):
        with ThreadPoolExecutor(max_workers=8) as ex:
            return list(ex.map(uno, lista))
    return jsonify(dict(ficha, albumes=marcar(ficha["albumes"]),
                        sencillos=marcar(ficha["sencillos"])))


visual_cache = {}  # nombre normalizado -> (cuando, datos)
_VISUAL_HOSTS = {"lh3.googleusercontent.com", "i.ytimg.com", "yt3.ggpht.com",
                 "yt3.googleusercontent.com"}
_VISUAL_SPLIT = re.compile(r"\s*(?:,|&|\bfeat\.?|\bft\.?|\bx\b|\by\b)\s*", re.I)


def _url_visual_ok(url):
    try:
        u = urlparse(url or "")
    except ValueError:
        return False
    return u.scheme == "https" and u.hostname in _VISUAL_HOSTS


def _visual_vacio(nombre):
    return {"artista": nombre, "fotos": [], "portadas": []}


@app.get("/api/visual")
def visual():
    """Imagenes del artista (banner + miniaturas de videos) y portadas de sus discos,
    para el fondo de escena de la web. Solo URLs https de hosts de Google/YouTube."""
    nombre = (request.args.get("artista") or "").strip()
    canal = request.args.get("canal")
    if canal is not None and not _CID_RE.fullmatch(canal):
        return jsonify({"error": "canal inválido"}), 400
    clave = ("canal", canal) if canal else normalizar(nombre)
    if not canal and (not nombre or len(nombre) > 200 or not clave):
        return jsonify({"error": "artista requerido"}), 400
    guardada = visual_cache.get(clave)
    if guardada and time.time() - guardada[0] < 6 * 3600:
        return jsonify(guardada[1])
    candidatos = [nombre]
    for parte in _VISUAL_SPLIT.split(nombre):
        parte = parte.strip()
        if parte and parte not in candidatos:
            candidatos.append(parte)
    cid = canal
    for c in ([] if canal else candidatos[:3]):
        cid = _resolver_canal_por_nombre(c)
        if cid:
            break
    if not cid:
        vacio = _visual_vacio(nombre)
        # Empty lookups expire in 10 min so transient errors don't stick for 6h.
        visual_cache[clave] = (time.time() - (6 * 3600 - 600), vacio)
        return jsonify(vacio)
    try:
        art = api().get_artist(cid)
    except Exception:
        return jsonify(_visual_vacio(nombre))
    if not art:
        return jsonify(_visual_vacio(nombre))
    fotos, portadas = [], []

    def anadir(lista, url, tope):
        if url and _url_visual_ok(url) and url not in fotos and url not in portadas \
                and len(lista) < tope:
            lista.append(url)

    thumbs = art.get("thumbnails") or []
    if thumbs and thumbs[-1].get("url"):
        anadir(fotos, re.sub(r"=w\d+-h\d+", "=w1920-h800", thumbs[-1]["url"]), 7)
    for v in ((art.get("videos") or {}).get("results") or [])[:6]:
        vt = v.get("thumbnails") or []
        if vt:
            anadir(fotos, vt[-1].get("url"), 7)
    for seccion in ("albums", "singles"):
        for a in ((art.get(seccion) or {}).get("results") or []):
            if len(portadas) >= 6:
                break
            anadir(portadas, portada(a, 544), 6)
    data = {"artista": art.get("name") or nombre, "fotos": fotos, "portadas": portadas}
    if thumbs:
        url = thumbs[-1].get("url")
        if url and _url_visual_ok(url):
            data["avatar"] = re.sub(r"=w\d+-h\d+", "=w160-h160", url)
    visual_cache[clave] = (time.time(), data)
    while len(visual_cache) > 500:
        oldest = next(iter(visual_cache), None)
        if oldest is None:
            break
        visual_cache.pop(oldest, None)
    return jsonify(data)


@app.get("/api/buscar")
def buscar():
    """?q=texto [&tipo=temas|albumes] [&pagina=N]. Sin `tipo` van las dos cosas (primera
    tanda); con `tipo` solo esa lista, para ir cargando mas de una sin repetir la otra."""
    consulta = (request.args.get("q") or "").strip()
    tipo = request.args.get("tipo") or ""
    try:
        pagina = max(0, min(int(request.args.get("pagina") or 0), 50))
    except ValueError:
        pagina = 0
    if not consulta:
        return jsonify({"albumes": [], "temas": [], "mas_albumes": False, "mas_temas": False})
    ya = ids_descargados()
    user = usuario_ligero()      # los hilos de abajo no tienen contexto de peticion
    try:
        # los discos y los temas son dos busquedas distintas: a la vez, no una tras otra
        with ThreadPoolExecutor(max_workers=3) as ex:
            f_art = ex.submit(artistas_de, consulta) if not tipo and pagina == 0 else None
            f_alb = ex.submit(pagina_albumes, consulta, pagina, ya, user) if tipo != "temas" else None
            f_tem = ex.submit(pagina_temas, consulta, pagina, ya, user) if tipo != "albumes" else None
            albumes, sueltos, mas_albumes = f_alb.result() if f_alb else ([], [], False)
            temas, mas_temas = f_tem.result() if f_tem else ([], False)
            artistas = f_art.result() if f_art else []
        vistos = {t["id"] for t in temas}
        temas = [x for x in sueltos if x["id"] not in vistos] + temas
    except Exception as exc:
        return jsonify({"error": f"la busqueda fallo: {exc}"}), 502
    return jsonify({"albumes": albumes, "temas": temas, "artistas": artistas,
                    "mas_albumes": mas_albumes, "mas_temas": mas_temas})


@app.post("/api/bajar")
def bajar():
    datos = request.get_json(force=True, silent=True) or {}
    modo = "album" if datos.get("tipo") == "album" else "tema"
    ref = (datos.get("id") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", ref):
        return jsonify({"error": "id no valido"}), 400
    trabajo = {
        "id": ref, "modo": modo, "ref": ref,
        "titulo": (datos.get("titulo") or ref)[:120],
        "artista": (datos.get("artista") or "")[:120],
        "portada": (datos.get("portada") or "")[:400],
        "estado": "en cola", "hechos": 0, "ultima": "", "creado": time.time(),
        "silencio": bool(datos.get("silencio")),
    }
    with trabajos_lock:
        if any(t["ref"] == ref and t["estado"] in ("en cola", "bajando") for t in trabajos):
            return jsonify({"ok": True, "duplicado": True})
        trabajos.insert(0, trabajo)
    cola.put(trabajo)
    return jsonify({"ok": True})


def escuchas_db():
    """Solo lectura: el que escribe es ytm-recomendar desde su timer."""
    return porusuario.abrir_escuchas(ESCUCHAS, solo_lectura=True)


_AUTH_KEYS = ("u", "t", "s", "p", "apiKey")


def auth_peticion():
    if "web_auth" in g:
        return g.web_auth
    return {k: request.args[k] for k in _AUTH_KEYS if request.args.get(k)}


def cabeceras_cliente():
    """Navidrome bloquea por IP y usuario tras varios fallos. Sin la IP real, todos llegarían desde
    MusiKita y quien fallase a propósito con un usuario lo dejaría fuera a él también."""
    from flask import has_request_context
    return {"X-Real-IP": web_session.client_ip() or ""} if has_request_context() else {}


def ping_navidrome(auth):
    try:
        r = requests.get(f"{NAVIDROME_HTTP}/rest/ping.view",
                         params=dict(auth, f="json", v="1.16.1", c="musiquita-web"), timeout=8,
                         headers=cabeceras_cliente(),
                         allow_redirects=False)
        return r.json().get("subsonic-response", {}).get("status") == "ok"
    except (requests.RequestException, ValueError, AttributeError):
        return None


web_session.register(app, STATIC_DIR, lambda auth: ping_navidrome(auth))


# --- Autenticacion obligatoria en /api/* ---
# Exige credenciales Subsonic validas en todo /api/* por defecto.
# MUSIKITA_AUTH_ESTRICTA=0 permite modo compatible sin auth en acceso directo local (no recomendado).
AUTH_ESTRICTA = config.AUTH_STRICT


# Endpoints que solo usa la web: exigen auth también en directo.
SOLO_WEB = ("/api/videoclip", "/api/ver/", "/api/importar", "/api/visual")


def _via_proxy():
    return bool(request.headers.get("X-Real-IP") or request.headers.get("X-Forwarded-For"))


@app.before_request
def exigir_auth_api():
    if not request.path.startswith("/api/"):
        return None
    if not (AUTH_ESTRICTA or _via_proxy() or request.path.startswith(SOLO_WEB)):
        return None
    if "_usuario_verificado" not in g:
        auth = auth_peticion()
        valido = auth and porusuario.USUARIO_RE.fullmatch(auth.get("u", ""))
        codigo = web_session.check_credentials(auth, lambda a: ping_navidrome(a)) if valido else 401
        if codigo == 429:
            return jsonify({"error": "demasiados intentos, espera un minuto"}), 429, {"Retry-After": "60"}
        if codigo == 503:
            return jsonify({"error": "Navidrome no responde"}), 503
        g._usuario_verificado = auth["u"] if codigo == 200 else None
    if g._usuario_verificado is None:
        return jsonify({"error": "autenticacion requerida"}), 401
    return None


# Cambian la biblioteca o gastan disco y ancho de banda en el servidor.
SOLO_EDITORES = {"/api/bajar", "/api/bajar-url", "/api/borrar", "/api/importar", "/api/seguir",
                 "/api/dejar", "/api/cuenta-yt/iniciar", "/api/cuenta-yt/importar"}


@app.before_request
def exigir_editor():
    """Con MUSIKITA_USUARIOS_DESCARGAS, el resto de cuentas solo escucha."""
    if request.method != "POST" or request.path.rstrip("/") not in SOLO_EDITORES or not config.EDITORS:
        return None
    user = usuario_peticion()
    if user is None or user not in config.EDITORS | {porusuario.ADMIN}:
        return jsonify({"error": "Tu cuenta es solo para escuchar: pide permiso al administrador"}), 403
    return None


def usuario_peticion(escribe=False):
    """Usuario Subsonic de la peticion, ya en minusculas y con alias configurados.

    Sin credenciales Subsonic: admin (solo alcanzable con MUSIKITA_AUTH_ESTRICTA=0). Con
    credenciales que no valen: None (el llamador decide; en escrituras se responde 401)."""
    if not auth_peticion():
        return porusuario.ADMIN
    user = usuario_verificado()
    return porusuario.canon(user) if user else None


def usuario_o_401(escribe=True):
    """(usuario, respuesta_de_error). Lecturas con credenciales malas caen a admin."""
    user = usuario_peticion()
    if user is None:
        if escribe:
            return None, (jsonify({"error": "usuario no valido"}), 401)
        user = porusuario.ADMIN
    return user, None


_lanzadas = {}   # usuario -> cuando se pidio calcularle las recomendaciones


def calcular_recomendaciones(user):
    """Un usuario nuevo no tiene filas hasta el timer de las 04:20: se le calculan en
    segundo plano, como mucho una vez cada 6 h."""
    ahora = time.time()
    if ahora - _lanzadas.get(user, 0) < 6 * 3600 or not porusuario.USUARIO_RE.fullmatch(user):
        return
    _lanzadas[user] = ahora
    try:
        subprocess.Popen(_cmd_tool(YTM_RECOMENDAR, "similares", user),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError:
        pass


def faltantes_novedades(filas, user):
    """Una consulta local por cuenta. Nunca mezclar pistas de ediciones distintas."""
    from contextlib import closing
    filas = list(filas)
    if not filas:
        return []
    buscados = {normalizar(f[1]) for f in filas}
    fichas = {f[3]: temas_cache.get(f[3], {}).get("temas", []) for f in filas}
    canciones, discos = set(), {}
    sql, params = filtro_bibliotecas(user)
    if not config.has_navidrome_db(NAVIDROME):
        return []
    try:
        with closing(sqlite3.connect(NAVIDROME, uri=True)) as nav:
            for artista, titulo, grupo, album, aid, disco_n, pista in nav.execute(
                    "SELECT artist,title,album_artist,album,album_id,disc_number,track_number FROM media_file"
                    " WHERE missing=0" + sql, params):
                tema, disco = normalizar(titulo), normalizar(album)
                if not tema:
                    continue
                if tema in buscados:
                    canciones.update((normalizar(a), tema) for a in (artista or "").split(" • "))
                if disco in buscados and aid:
                    for nombre in (grupo or "").split(" • "):
                        clave = (normalizar(nombre), disco)
                        pos = (disco_n or 1, pista) if pista else (None, tema)
                        discos.setdefault(clave, {}).setdefault(aid, {})[pos] = tema
    except sqlite3.Error:
        return filas  # sin inventario fiable, conservar las sugerencias
    salida = []
    for fila in filas:
        artista, titulo, _, bid, _, tipo, total, _ = fila
        clave = (normalizar(artista), normalizar(titulo))
        if all(clave):
            if (tipo == "cancion" or total == 1) and clave in canciones:
                continue
            # Solo contar posiciones del mismo disco. Si conocemos la lista,
            # comprobar también los títulos, incluidas las repeticiones.
            temas = fichas[bid]
            esperado = total or len(temas)
            if esperado and any(
                len(pistas) == esperado and (
                    not temas or sorted(pistas.values()) == sorted(normalizar(t["titulo"]) for t in temas)
                ) for pistas in discos.get(clave, {}).values()
            ):
                continue
        salida.append(fila)
    return salida


@app.get("/api/descubrir")
def descubrir():
    user, _ = usuario_o_401(escribe=False)
    if not ESCUCHAS.exists():
        return jsonify({"similares": [], "novedades": [], "aviso": "Aún no hay historial"})
    con = escuchas_db()
    try:
        por_usuario = "usuario" in porusuario.columnas(con, "recomendaciones")
        if por_usuario:
            filas = con.execute(
                "SELECT clave, nombre, motivo, url, genero, portada"
                " FROM recomendaciones WHERE usuario=? ORDER BY score DESC LIMIT 30", (user,)).fetchall()
        else:   # BD sin migrar todavia: las de siempre (son de admin)
            filas = con.execute(
                "SELECT clave, nombre, motivo, url, genero, portada"
                " FROM recomendaciones ORDER BY score DESC LIMIT 30").fetchall()
        similares = [{"clave": c, "nombre": n, "motivo": m, "url": u,
                      "genero": g or "otros", "foto": f or ""}
                     for c, n, m, u, g, f in filas]
        novedades = [{"artista": a, "album": al, "anio": an, "id": b, "portada": p,
                      "tipo": "canción" if t == "cancion" else "álbum",
                      "temas": n if (n or 0) > 1 else None,
                      "genero": g or "otros",
                      "ya": False}
                     for a, al, an, b, p, t, n, g in faltantes_novedades(con.execute(
                         "SELECT artista,album,anio,browseid,portada,tipo,temas,genero"
                         " FROM novedades ORDER BY (genero='otros'),"
                         # los generos con mas novedades van arriba; dentro de cada uno,
                         # los discos antes que las canciones sueltas y lo mas nuevo primero
                         " COUNT(*) OVER (PARTITION BY genero) DESC,"
                         " genero, (tipo='album') DESC, anio DESC, artista"), user)]
        # novedades es global: los artistas que este usuario escucha o tiene en favoritos
        # van primero (orden estable, el resto queda como estaba)
        try:
            nav = sqlite3.connect(NAVIDROME, uri=True)
            try:
                mios = porusuario.artistas_del_usuario(con, nav, user)
                afin = porusuario.mapa_afinidad(con, nav, user)
            finally:
                nav.close()
        except sqlite3.Error:
            mios, afin = set(), {}
        for n in novedades:
            n["tuyo"] = normalizar(n["artista"]) in mios
        gusta, rechazados = artistas_con(user, "like"), artistas_con(user, "dislike")
        novedades = [n for n in novedades if not de_artista(n["artista"], rechazados)]
        similares = [s for s in similares if not de_artista(s["nombre"], rechazados)]
        similares.sort(key=lambda s: not de_artista(s["nombre"], gusta))
        novedades.sort(key=lambda n: (not de_artista(n["artista"], gusta), not n["tuyo"],
                                      -afin.get(normalizar(n["artista"]), 0.0)))
        novedades = novedades[:100]      # el corte va DESPUES de priorizar los artistas del usuario
        sql, params = porusuario.filtro_escuchas(con, user)
        escuchados = con.execute(f"SELECT COUNT(*) FROM escuchas WHERE {sql}", params).fetchone()[0]
    except sqlite3.OperationalError as exc:
        return jsonify({"similares": [], "novedades": [], "aviso": str(exc)})
    finally:
        con.close()
    if not similares and por_usuario:
        calcular_recomendaciones(user)
    aviso = "" if similares else ("sin recomendaciones todavia: falta la clave de Last.fm"
                                  " o aun no hay historial suficiente")
    return jsonify({"similares": similares, "novedades": novedades, "usuario": user,
                    "escuchados": escuchados, "aviso": aviso})


urls_audio = {}          # videoId -> (url, cuando)
pistas_cache = {}        # "album:<id>" | "artista:<nombre>" -> ficha del tema
temas_cache = {}         # browseId de disco -> sus temas
audio_lock = threading.Lock()


# Pista de imagen (sin sonido) del videoclip. El navegador elige códec: Chrome/Firefox/Edge,
# AV1 o VP9 (YouTube da 720p/1080p sobre todo en AV1, y pesa menos); Safari, H.264 (avc1).
VIDEO_CODECS = {
    "av1vp9": ("[vcodec~='^(av01|vp0?9)']",),   # yt-dlp elige el de más resolución
    "vp9": ("[vcodec^=vp9]", "[vcodec^=vp09]", "[ext=webm]"),
    "avc1": ("[vcodec^=avc1]", "[ext=mp4]"),
}
VIDEO_ALTOS = (360, 480, 720, 1080)   # 480 para la APK (carga antes); 1080 solo a pantalla completa o en pantallas de alta densidad


def formato_video(codec, alto):
    return "/".join(f"bestvideo[height<={alto}]{f}" for f in VIDEO_CODECS[codec])


urls_video = {}          # (codec, alto, videoId) -> (url, cuando)
ytdlp_video_sem = threading.BoundedSemaphore(2)   # yt-dlp simultáneos para /api/ver
_video_cerrojos = {}     # clave -> Lock: el navegador pide 2 rangos a la vez al empezar


def _vigente(guardada):
    """La URL trae su caducidad (~6 h). Si no se puede leer, vale VIDA_URL."""
    if not guardada:
        return False
    caduca = re.search(r"[?&]expire=(\d{9,11})(?:&|$)", guardada[0])
    if caduca:
        return time.time() < int(caduca[1]) - 900
    return time.time() - guardada[1] < VIDA_URL


def _esperar_disponible(url, desde):
    """YouTube entrega la URL unos segundos antes de activarla (`available_at`) y hasta entonces
    responde 403. Pedir otra URL reinicia la espera, así que se espera a que esta valga."""
    limite = min(desde + 0.5, time.time() + 12)
    while time.time() < limite:
        try:
            with requests.get(url, headers={"Range": "bytes=0-0"}, stream=True, timeout=5) as r:
                if r.status_code != 403:
                    return
        except requests.RequestException:
            pass
        time.sleep(max(0, min(0.5, limite - time.time())))


def _extraer_urls(video_id, formato):
    """[(es_video, url, disponible_desde)] con una sola llamada a yt-dlp."""
    proc = subprocess.run(
        [YTDLP, "-f", formato, "--no-warnings", "-O", "%(available_at|0)s %(vcodec|none)s %(url)s",
         f"https://music.youtube.com/watch?v={video_id}"],
        capture_output=True, text=True, timeout=90)
    lineas = [l.split(" ", 2) for l in (proc.stdout or "").strip().splitlines()]
    lineas = [l for l in lineas if len(l) == 3 and l[2].startswith("http")]
    if proc.returncode != 0 or not lineas:
        raise RuntimeError((proc.stderr or "yt-dlp no devolvio nada").strip()[:200])
    return [(vcodec != "none", url, float(desde) if desde.replace(".", "", 1).isdigit() else 0)
            for desde, vcodec, url in lineas]


def url_de_video(video_id, codec="avc1", alto=720):
    """Como url_de_audio, pero la pista de imagen (sin sonido) del videoclip."""
    clave = (codec, alto, video_id)
    with audio_lock:
        guardada = urls_video.get(clave)
        if _vigente(guardada):
            return guardada[0]
        cerrojo = _video_cerrojos.setdefault(clave, threading.Lock())
        if len(_video_cerrojos) > 300:       # solo los libres: otro hilo puede esperar en uno
            for k in [k for k, c in _video_cerrojos.items() if k != clave and not c.locked()]:
                del _video_cerrojos[k]
    with cerrojo:
        with audio_lock:     # otro hilo pudo resolverla mientras esperábamos
            guardada = urls_video.get(clave)
            if _vigente(guardada):
                return guardada[0]
        return _resolver_video(clave, video_id, codec, alto)


def _resolver_video(clave, video_id, codec, alto):
    if not ytdlp_video_sem.acquire(timeout=30):
        raise RuntimeError("servidor ocupado, prueba en un momento")
    try:
        _, url, desde = _extraer_urls(video_id, formato_video(codec, alto))[0]
    finally:
        ytdlp_video_sem.release()
    _esperar_disponible(url, desde)
    _guardar_url_video(clave, url)
    return url


def _guardar_url_video(clave, url):
    with audio_lock:
        if len(urls_video) >= 300:
            urls_video.clear()
        urls_video[clave] = (url, time.time())


def url_de_audio(video_id):
    """URL directa del audio. Va atada a la IP que la pide, por eso el servidor hace de
    puente en vez de mandarsela al navegador: si no, por VPN o desde el movil da 403."""
    with audio_lock:
        guardada = urls_audio.get(video_id)
        if _vigente(guardada):
            return guardada[0]
    _, url, desde = _extraer_urls(video_id, FORMATO)[0]
    _esperar_disponible(url, desde)
    with audio_lock:
        urls_audio[video_id] = (url, time.time())
    return url


@app.get("/api/pista")
def pista():
    """Que tema suena al dar al play: el propio, el primero del disco o el mas conocido."""
    video = (request.args.get("video") or "").strip()
    album = (request.args.get("album") or "").strip()
    artista = (request.args.get("artista") or "").strip()
    if video:
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", video):
            return jsonify({"error": "id no valido"}), 400
        return jsonify({"id": video})
    clave = f"album:{album}" if album else f"artista:{artista}"
    if clave in pistas_cache:
        return jsonify(pistas_cache[clave])
    try:
        yt = api()
        if album:
            if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", album):
                return jsonify({"error": "id no valido"}), 400
            temas = (yt.get_album(album).get("tracks") or [])
            elegido = next((t for t in temas if t.get("videoId")), None)
        elif artista:
            res = yt.search(artista, filter="songs", limit=1)
            elegido = res[0] if res else None
        else:
            return jsonify({"error": "falta que escuchar"}), 400
        if not elegido or not elegido.get("videoId"):
            return jsonify({"error": "no encontre ningun tema"}), 404
        ficha = {"id": elegido["videoId"], "titulo": elegido.get("title") or "",
                 "artista": nombres(elegido) or artista, "anio": anio_de(elegido)}
    except Exception as exc:
        return jsonify({"error": str(exc)[:160]}), 502
    pistas_cache[clave] = ficha
    return jsonify(ficha)


def con_ya(ficha):
    """La ficha del disco se guarda; lo de "ya lo tienes" se mira cada vez, que cambia."""
    ya, canciones = ids_descargados(), canciones_en_biblioteca()
    return dict(ficha, temas=[dict(t, ya=t["id"] in ya or esta(canciones, t["artista"], t["titulo"]))
                              for t in ficha["temas"]])


def temas_de_lista(lista):
    """Temas de una lista pública de YouTube Music. Con cliente anónimo a propósito: con la cuenta
    abierta se verían también las privadas. Sin caché: las listas cambian."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", lista):
        return jsonify({"error": "id no valido"}), 400
    try:
        pl = cuentayt.ampliar_pool(YTMusic()).get_playlist(lista, limit=200)
    except Exception as exc:
        print(f"lista {lista}: {exc}", flush=True)
        return jsonify({"error": "no se pudo leer la lista"}), 502
    return jsonify(con_ya({
        "titulo": pl.get("title") or "", "artista": "", "portada": portada(pl, 320),
        "temas": [{"id": t["videoId"], "titulo": t.get("title") or "", "artista": nombres(t),
                   "duracion": t.get("duration") or "", "portada": portada(t, 320), "anio": anio_de(t)}
                  for t in (pl.get("tracks") or []) if t.get("videoId") and t.get("isAvailable", True)],
    }))


@app.get("/api/temas")
def temas():
    """Los temas de un disco, para poder saltar de uno a otro en el reproductor."""
    album = (request.args.get("album") or "").strip()
    lista = (request.args.get("lista") or "").strip()
    if lista and not album:
        return temas_de_lista(lista)
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", album):
        return jsonify({"error": "id no valido"}), 400
    if album in temas_cache:
        return jsonify(con_ya(temas_cache[album]))
    try:
        alb = api().get_album(album)
    except Exception as exc:
        return jsonify({"error": str(exc)[:160]}), 502
    tapa = portada(alb, 320)
    anio = anio_de(alb)
    ficha = {
        "titulo": alb.get("title") or "",
        "artista": nombres(alb),
        "anio": anio,
        "portada": tapa,
        "temas": [{"id": t["videoId"], "titulo": t.get("title") or "",
                   "artista": nombres(t) or nombres(alb), "duracion": t.get("duration") or "",
                   "portada": tapa, "anio": anio_de(t) or anio}
                  for t in (alb.get("tracks") or []) if t.get("videoId")],
    }
    temas_cache[album] = ficha
    return jsonify(con_ya(ficha))


GUSTOS = config.STATE_DIR / "gustos.json"
_gustos_lock = threading.Lock()
_VOTOS = {"like": "LIKE", "dislike": "DISLIKE", "nada": "INDIFFERENT"}


def ruta_gustos(user=porusuario.ADMIN):
    """gustos.json es el de admin; el resto, gustos-<usuario>.json."""
    user = porusuario.canon(user)
    return GUSTOS if user == porusuario.ADMIN else GUSTOS.with_name(f"gustos-{user}.json")


def gustos(user=porusuario.ADMIN):
    """{videoId: {gusto, titulo, artista, t}}: los me gusta / no me gusta marcados en la APK."""
    try:
        return json.loads(ruta_gustos(user).read_text())
    except (OSError, ValueError):
        return {}


# ---- me gusta / no me gusta de artistas (web y app comparten este fichero) ----
def ruta_gustos_artistas(user=porusuario.ADMIN):
    return ruta_gustos(user).with_name(ruta_gustos(user).name.replace("gustos", "gustos-artistas", 1))


def gustos_artistas(user=porusuario.ADMIN):
    """{clave: {nombre, gusto: like|dislike, t}}."""
    try:
        datos = json.loads(ruta_gustos_artistas(user).read_text())
    except (OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def artistas_con(user, que):
    return {c for c, g in gustos_artistas(user).items() if g.get("gusto") == que}


def de_artista(artistas, claves):
    """¿Alguno de los artistas del texto ("A • B") esta en `claves`?"""
    return bool(claves) and (normalizar(artistas) in claves
                             or any(normalizar(a) in claves for a in porusuario.partir_artistas(artistas or "")))


@app.get("/api/gusto-artista")
def listar_gustos_artistas():
    user, error = usuario_o_401()
    if error:
        return error
    return jsonify(gustos_artistas(user))


@app.post("/api/gusto-artista")
def gusto_artista():
    """{artista, gusto: like|dislike|nada}. "dislike" deja de recomendarlo; "like" lo prioriza."""
    user, error = usuario_o_401()
    if error:
        return error
    datos = request.get_json(force=True, silent=True) or {}
    nombre = str(datos.get("artista") or "").strip()[:120]
    que = datos.get("gusto")
    clave = normalizar(nombre)[:120]
    if not clave or que not in _VOTOS:
        return jsonify({"error": "falta artista o gusto no valido"}), 400
    with _gustos_lock:
        todos = gustos_artistas(user)
        if que == "nada":
            todos.pop(clave, None)
        else:
            todos[clave] = {"nombre": nombre, "gusto": que, "t": int(time.time())}
        ruta = ruta_gustos_artistas(user)
        tmp = ruta.with_name(ruta.name + ".tmp")
        tmp.write_text(json.dumps(todos, ensure_ascii=False))
        tmp.replace(ruta)
    return jsonify({"ok": True, "gusto": que})


@app.post("/api/gusto")
def gusto():
    """Me gusta / no me gusta de un tema, del usuario que manda u/t/s. Se guarda aqui (los
    "no me gusta" dejan de salir en SUS mezclas) y se marca tambien en su cuenta de YouTube
    Music si la tiene (admin: auth.json; el resto: auth-<usuario>.json), que es lo que hace
    que su algoritmo afine las radios como en la app oficial."""
    user, error = usuario_o_401()
    if error:
        return error
    datos = request.get_json(force=True, silent=True) or {}
    que = datos.get("gusto")
    if que not in _VOTOS:
        return jsonify({"error": "gusto no valido"}), 400
    video = (datos.get("video") or "").strip()
    titulo = (datos.get("titulo") or "").strip()[:160]
    artista = (datos.get("artista") or "").strip()[:160]
    if video and not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", video):
        return jsonify({"error": "id no valido"}), 400
    if not video:
        if not titulo:
            return jsonify({"error": "falta video o titulo"}), 400
        consulta = f"{titulo} {artista}".strip()
        try:
            hallados = api().search(consulta, filter="songs", limit=1)
        except Exception as exc:
            return jsonify({"error": str(exc)[:160]}), 502
        if not hallados or not hallados[0].get("videoId"):
            return jsonify({"error": f"no encontre '{consulta}' en YouTube Music"}), 404
        video = hallados[0]["videoId"]
    en_youtube = votar_en_youtube(video, que, user)   # True / False (pendiente) / None (sin cuenta)
    with _gustos_lock:
        todos = gustos(user)
        if que == "nada" and en_youtube is not False:
            todos.pop(video, None)
        else:
            # con youtube=False lo reintenta reintentar_gustos() cuando la sesion vuelva;
            # un "nada" pendiente se queda como marca hasta que llegue (no filtra mezclas)
            todos[video] = {"gusto": que, "titulo": titulo, "artista": artista,
                            "t": int(time.time()), "youtube": en_youtube}
        guardar_gustos(todos, user)
    return jsonify({"ok": True, "video": video, "youtube": bool(en_youtube), "usuario": user})


def guardar_gustos(todos, user=porusuario.ADMIN):
    ruta = ruta_gustos(user)
    temporal = ruta.with_suffix(".tmp")
    temporal.write_text(json.dumps(todos, ensure_ascii=False, indent=1))
    temporal.replace(ruta)


_yt_usuarios = {}   # usuario -> (cliente, cuando)


def cliente_youtube(user):
    """Cliente de YouTube Music con la cuenta de ese usuario, o None si no tiene."""
    user = porusuario.canon(user)
    if user == porusuario.ADMIN:
        return api() if AUTH.exists() else False
    ruta = next((r for r in (AUTH.with_name("cuentas") / f"{user}.json",
                             AUTH.with_name(f"auth-{user}.json")) if r.exists()), None)
    if ruta is None:
        return None
    with _api_lock:
        guardado = _yt_usuarios.get(user)
        if not guardado or time.time() - guardado[1] > 1800:
            _yt_usuarios[user] = (
                cuentayt.abrir(ruta) if cuentayt.es_oauth(ruta)
                else cuentayt.ampliar_pool(YTMusic(str(ruta))),
                time.time(),
            )
        return _yt_usuarios[user][0]


def votar_en_youtube(video, que, user=porusuario.ADMIN):
    """True si llego; False si falla la sesion (queda pendiente); None si el usuario no
    tiene cuenta de YouTube Music enlazada (solo se guarda en local)."""
    try:
        yt = cliente_youtube(user)
        if yt is None:
            return None
        if yt is False:
            return False
        from ytmusicapi.models.content.enums import LikeStatus
        yt.rate_song(video, LikeStatus(_VOTOS[que]))
        return True
    except Exception:
        return False  # sesion caducada: queda pendiente


def usuarios_con_gustos():
    ficheros = sorted(GUSTOS.parent.glob(GUSTOS.stem + "-*.json"))
    return [porusuario.ADMIN] + [f.stem[len(GUSTOS.stem) + 1:] for f in ficheros]


def reintentar_gustos():
    """Cada 20 min manda a YouTube Music los gustos que no llegaron (sesion caida), de cada
    usuario con cuenta. Al primer fallo de un usuario pasa al siguiente: si su sesion sigue
    caida, fallarian todos."""
    while True:
        time.sleep(1200)
        for user in usuarios_con_gustos():
            try:
                pendientes = [(v, g) for v, g in gustos(user).items() if g.get("youtube") is False]
                for video, g in pendientes:
                    if not votar_en_youtube(video, g["gusto"], user):
                        break
                    with _gustos_lock:
                        todos = gustos(user)
                        actual = todos.get(video)
                        if actual and actual.get("t") == g.get("t"):  # nadie lo cambio mientras
                            if actual["gusto"] == "nada":
                                todos.pop(video)
                            else:
                                actual["youtube"] = True
                            guardar_gustos(todos, user)
            except Exception:
                pass


threading.Thread(target=reintentar_gustos, daemon=True).start()


_BASURA_RADIO = re.compile(
    r"\b(mashup|dj\s*mix|megamix|karaoke|8d\s*audio|16d\s*audio|ringtone"
    r"|nightcore|sped\s*up|slowed\s*(?:\+|and|&)\s*reverb"
    r"|full\s*album|album\s*completo|hour\s*loop"
    r"|tutorial|podcast|interview|entrevista|reaction|reacci[oó]n"
    r"|backing\s*track|tribute\s*to)\b",
    re.I,
)
_TITULO_EDICION_RE = re.compile(
    r"\s*[\(\[]\s*(?:official(?:\s+music)?\s*(?:video|audio|lyric\s*video)"
    r"|lyric\s*video|lyrics?|audio|visualizer|hd|4k|explicit|clean"
    r"|radio\s*edit|remaster(?:ed)?(?:\s+\d{4})?|\d{4}\s+remaster(?:ed)?)"
    r"\s*[\)\]]",
    re.I,
)
_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
FAMILIAS_COMPATIBLES = {
    "Tranquila": {"Tranquila"},
    "Rap y trap": {"Rap y trap", "Urbano latino"},
    "Urbano latino": {"Urbano latino", "Rap y trap", "Tropical", "Pop"},
    "Tropical": {"Tropical", "Urbano latino", "Pop"},
    "Flamenco y rumba": {"Flamenco y rumba", "Pop", "Urbano latino"},
    "Pop": {"Pop", "Rock", "Electronica", "Urbano latino", "Flamenco y rumba", "Tropical"},
    "Rock": {"Rock", "Pop", "Electronica"},
    "Electronica": {"Electronica", "Pop", "Rock", "Rap y trap"},
}


def _duracion_segundos(texto):
    """Convierte 'M:SS' o 'H:MM:SS' a segundos; None si no viene o es invalido."""
    if not texto:
        return None
    partes = str(texto).strip().split(":")
    if len(partes) not in (2, 3) or not all(p.isdigit() for p in partes):
        return None
    total = 0
    for p in partes:
        total = total * 60 + int(p)
    return total


def _titulo_base(titulo):
    """Normaliza titulo quitando sufijos de edicion/video para deduplicar variantes."""
    limpio = _TITULO_EDICION_RE.sub("", titulo or "").strip()
    return normalizar(limpio or titulo)


def _familias_de_genero(gen):
    if not gen or gen == "otros":
        return set()
    return {f for f, gs in FAMILIAS.items() if gen in gs}


def _genero_artista(artista, generos_norm):
    if not artista or not generos_norm:
        return None
    for cand in (
        principal(artista),
        re.split(r"\s*(?:,|&|\bfeat\.?\b|\bft\.?\b)\s*", principal(artista), maxsplit=1, flags=re.I)[0],
    ):
        g = generos_norm.get(normalizar(cand))
        if g:
            return g
    return None


def _generos_compatibles(gen_a, gen_b):
    """Compatibilidad entre familias; artistas desconocidos ('otros'/None) pasan siempre."""
    fa = _familias_de_genero(gen_a)
    fb = _familias_de_genero(gen_b)
    if not fa or not fb:
        return True
    return any(b in FAMILIAS_COMPATIBLES.get(a, {a}) for a in fa for b in fb)


def _reordenar_sin_seguidos(items):
    """Evita colocar dos temas seguidos del mismo artista principal en la cola de radio."""
    if len(items) <= 2:
        return items
    pendientes = list(items)
    salida = []
    ultimo_art = ""
    while pendientes:
        idx = next(
            (i for i, it in enumerate(pendientes)
             if normalizar(principal(it.get("artista", "").split(",")[0])) != ultimo_art),
            0,
        )
        elegido = pendientes.pop(idx)
        salida.append(elegido)
        ultimo_art = normalizar(principal(elegido.get("artista", "").split(",")[0]))
    return salida


def resolver_video_en_indice(artista, titulo):
    """Busca el videoId real del tema en index.tsv + navidrome.db antes de buscar en YT."""
    t_norm = normalizar(titulo)
    if not t_norm or not INDEX.exists():
        return None
    a_norm = normalizar(principal(artista))
    por_ruta = {}
    user = usuario_ligero()
    ficheros = [INDEX]
    if user != porusuario.ADMIN and re.fullmatch(r"[a-z0-9_-]{1,32}", user or ""):
        ficheros.append(INDEX.with_name(f"index-{user}.tsv"))
    for fichero in ficheros:
        if not fichero.exists():
            continue
        for l in fichero.read_text().splitlines():
            if "\t" in l:
                vid, ruta = l.split("\t", 1)
                por_ruta[ruta] = vid
    if not config.has_navidrome_db(NAVIDROME):
        return None
    try:
        nav = sqlite3.connect(NAVIDROME, uri=True)
        sql_b, par_b = filtro_bibliotecas(user, "m.library_id")
        filas = nav.execute("SELECT l.path || '/' || m.path, m.artist, m.title FROM media_file m"
                            " JOIN library l ON l.id = m.library_id WHERE m.missing=0" + sql_b, par_b).fetchall()
        nav.close()
    except sqlite3.Error:
        return None
    base = ""
    for ruta, art, tit in filas:
        if normalizar(tit) != t_norm:
            continue
        if a_norm and a_norm not in normalizar(art) and normalizar(principal(art)) != a_norm:
            continue
        vid = por_ruta.get(base + ruta)
        if vid:
            return vid
    return None


@app.get("/api/mezcla")
def mezcla():
    """Como "Empezar radio" en YouTube Music: a partir de un tema, el resto de la
    lista la elige el algoritmo de YouTube (genero, artista, sonido parecido...) con
    el mismo get_watch_playlist(radio=True) que ya usa `ytm-import radio`."""
    user, _ = usuario_o_401(escribe=False)
    video = (request.args.get("video") or "").strip()
    titulo = (request.args.get("titulo") or "").strip()
    artista = (request.args.get("artista") or "").strip()
    semilla_artista = (request.args.get("semilla_artista") or "").strip()[:160]
    incluir_semilla = (request.args.get("incluir_semilla") or "1").strip().lower() not in ("0", "false", "no")
    excluir_raw = (request.args.get("excluir") or "").strip()
    excluidos = {
        x for x in (p.strip() for p in excluir_raw.split(","))
        if _VIDEO_ID_RE.fullmatch(x)
    }
    if len(excluidos) > 200:
        excluidos = set(list(excluidos)[:200])
    if video and not _VIDEO_ID_RE.fullmatch(video):
        return jsonify({"error": "id no valido"}), 400
    try:
        n = max(2, min(int(request.args.get("n") or 20), 200))
    except ValueError:
        n = 20
    try:
        if not video:
            if not titulo:
                return jsonify({"error": "falta video o titulo"}), 400
            video = resolver_video_en_indice(artista, titulo)
            if not video:
                art_limpio = (artista or "").replace(" • ", " ")
                consulta = f"{titulo} {art_limpio}".strip()
                hallados = api().search(consulta, filter="songs", limit=5) or []
                a_norm = normalizar(principal(artista))
                elegido = next(
                    (h for h in hallados if h.get("videoId") and a_norm and a_norm in normalizar(nombres(h))),
                    hallados[0] if hallados else None,
                )
                if not elegido or not elegido.get("videoId"):
                    return jsonify({"error": f"no encontre '{consulta}' en YouTube Music"}), 404
                video = elegido["videoId"]
        yt_limit = min(100, max(n + len(excluidos) + 15, n * 2 + 10))
        wp = api().get_watch_playlist(videoId=video, radio=True, limit=yt_limit)
    except Exception as exc:
        return jsonify({"error": str(exc)[:160]}), 502
    ya, canciones = ids_descargados(), canciones_en_biblioteca()
    odiados = {v: g for v, g in gustos(user).items() if g.get("gusto") == "dislike"}
    odiados_claves = {normalizar(g.get("artista")) + "|" + normalizar(g.get("titulo"))
                      for g in odiados.values() if g.get("titulo")}
    try:
        e = escuchas_db()
        generos_norm = {normalizar(k): v for k, v in e.execute("SELECT artista, genero FROM generos")
                        if v and v != "otros"}
        e.close()
    except sqlite3.Error:
        generos_norm = {}
    gen_semilla = _genero_artista(semilla_artista or artista, generos_norm)
    semilla_art_norm = normalizar(principal((semilla_artista or artista).split(",")[0]))
    rechazados = artistas_con(user, "dislike") - {semilla_art_norm}
    max_por_artista = 2 if n <= 15 else 4
    temas = []
    reserva = []
    vistos_ids = set()
    vistos_claves = set()
    conteo_artista = {}
    for idx, t in enumerate(wp.get("tracks") or []):
        vid = t.get("videoId")
        if not vid or vid in vistos_ids:
            continue
        tit_t = t.get("title") or ""
        art_t = nombres(t)
        art_p = normalizar(principal(art_t.split(",")[0]))
        clave_t = f"{art_p}|{_titulo_base(tit_t)}"
        es_semilla = incluir_semilla and idx == 0
        if not es_semilla:
            if not incluir_semilla and vid == video:
                vistos_ids.add(vid)
                continue
            if vid in excluidos or clave_t in vistos_claves:
                continue
            if vid in odiados or esta(odiados_claves, art_t, tit_t) or art_p in rechazados:
                continue
            if _BASURA_RADIO.search(tit_t):
                continue
            dur = _duracion_segundos(t.get("length"))
            if dur is not None:
                max_dur = 1500 if gen_semilla == "clasica" else 900
                if dur < 35 or dur > max_dur:
                    continue
            gen_t = _genero_artista(art_t, generos_norm)
            if not _generos_compatibles(gen_semilla, gen_t):
                continue
        vistos_ids.add(vid)
        if _titulo_base(tit_t):
            vistos_claves.add(clave_t)
        item = {
            "id": vid, "titulo": tit_t, "artista": art_t,
            "duracion": t.get("length") or "", "portada": portada(t),
            "ya": vid in ya or esta(canciones, art_t, tit_t),
        }
        if es_semilla:
            # el cliente no puede reconocerla por el texto: YouTube la escribe a su manera
            item["semilla"] = True
            temas.append(item)
        else:
            limite_art = 5 if (incluir_semilla and art_p and art_p == semilla_art_norm) else max_por_artista
            actual = conteo_artista.get(art_p, 0)
            if art_p and actual >= limite_art:
                reserva.append(item)
                continue
            if art_p:
                conteo_artista[art_p] = actual + 1
            temas.append(item)
        if len(temas) >= n:
            break
    if len(temas) < n and reserva:
        temas.extend(reserva[: n - len(temas)])
    if incluir_semilla and len(temas) > 2:
        temas = [temas[0]] + _reordenar_sin_seguidos(temas[1:])
    elif not incluir_semilla and len(temas) > 1:
        temas = _reordenar_sin_seguidos(temas)
    if not temas:
        if not incluir_semilla:
            return jsonify({"temas": []})
        return jsonify({"error": "YouTube no me dio una mezcla para este tema"}), 502
    return jsonify({"temas": temas})


# Familias de generos que pegan entre si (generos = los de ytm-recomendar). Un mix
# "Mix It Up" coge UNA familia: nada de clasica y luego rap.
FAMILIAS = {
    "Rap y trap":       ["rap", "trap"],
    "Urbano latino":    ["reggaeton", "trap", "latino", "afrobeats", "reggae"],
    "Tropical":         ["salsa", "merengue", "bachata", "cumbia", "latino"],
    "Flamenco y rumba": ["flamenco"],
    "Pop":              ["pop", "indie", "folk", "soul", "jazz"],
    "Rock":             ["rock", "punk", "metal"],
    "Electronica":      ["electronica"],
    "Tranquila":        ["clasica"],
}
MIN_TEMAS_FAMILIA = 40
POR_ARTISTA_MIX = 3


def principal(artista):
    return " ".join((artista or "").split(" \u2022 ")[0].split())


@app.get("/api/mixup")
def mixup():
    """Mezcla aleatoria de la biblioteca, pero de generos parecidos: elige una familia
    (con mas peso lo que mas se escucha el ultimo mes) y devuelve temas de Navidrome
    (id = id de Subsonic) solo de artistas de esa familia. ?familia= para forzar una."""
    import random
    user, _ = usuario_o_401(escribe=False)
    try:
        n = max(5, min(int(request.args.get("n") or 40), 200))
    except ValueError:
        n = 40
    if not config.has_navidrome_db(NAVIDROME):
        return jsonify({"error": "mixup por generos requiere acceso local a navidrome.db"}), 501
    try:
        e = escuchas_db()
        generos = dict(e.execute("SELECT artista, genero FROM generos"))
        desde = int(time.time()) - 30 * 86400
        sql_u, par_u = porusuario.filtro_escuchas(e, user)
        recientes = [principal(a) for (a,) in
                     e.execute(f"SELECT artistas FROM escuchas WHERE ts>? AND {sql_u}",
                               (desde, *par_u))]
        e.close()
        nav = sqlite3.connect(NAVIDROME, uri=True)
        sql_b, par_b = filtro_bibliotecas(user)
        filas = nav.execute("SELECT id, title, artist FROM media_file WHERE missing=0" + sql_b, par_b).fetchall()
        nav.close()
    except sqlite3.Error as exc:
        return jsonify({"error": str(exc)[:160]}), 500
    odiados = {normalizar(g.get("artista")) + "|" + normalizar(g.get("titulo"))
               for g in gustos(user).values() if g.get("gusto") == "dislike" and g.get("titulo")}
    por_familia = {f: [] for f in FAMILIAS}
    rechazados = artistas_con(user, "dislike")
    for id_, titulo, artista in filas:
        genero = generos.get(principal(artista))
        if (not genero or normalizar(artista) + "|" + normalizar(titulo) in odiados
                or de_artista(artista, rechazados)):
            continue
        for f, gs in FAMILIAS.items():
            if genero in gs:
                por_familia[f].append((id_, titulo, artista))
    escuchado = {}
    for a in recientes:
        genero = generos.get(a)
        for f, gs in FAMILIAS.items():
            if genero in gs:
                escuchado[f] = escuchado.get(f, 0) + 1
    validas = {f: t for f, t in por_familia.items() if len(t) >= MIN_TEMAS_FAMILIA}
    if not validas:
        return jsonify({"error": "no hay generos suficientes en la biblioteca"}), 404
    familia = request.args.get("familia")
    if familia in por_familia and por_familia[familia]:
        temas = por_familia[familia][:]
    else:
        nombres_f = list(validas)
        pesos = [len(validas[f]) + 3 * escuchado.get(f, 0) for f in nombres_f]
        familia = random.choices(nombres_f, weights=pesos)[0]
        temas = validas[familia][:]
    random.shuffle(temas)
    cuenta, elegidos = {}, []
    for t in temas:
        a = normalizar(principal(t[2]))
        if cuenta.get(a, 0) >= POR_ARTISTA_MIX:
            continue
        cuenta[a] = cuenta.get(a, 0) + 1
        elegidos.append(t)
        if len(elegidos) >= n:
            break
    # familia pequena: si no llega a n con el tope por artista, se rellena con el resto
    if len(elegidos) < n:
        ya_ids = {t[0] for t in elegidos}
        elegidos += [t for t in temas if t[0] not in ya_ids][:n - len(elegidos)]
    # que no suenen dos seguidos del mismo artista si se puede evitar
    orden = []
    while elegidos:
        i = next((k for k, t in enumerate(elegidos)
                  if not orden or normalizar(principal(t[2])) != normalizar(principal(orden[-1][2]))), 0)
        orden.append(elegidos.pop(i))
    if "web_auth" in g:
        # La SPA recibe la cola lista para reproducir sin 40 viajes a getSong.
        try:
            tracks = catalogo.ordered_tracks(
                NAVIDROME, user, filtro_bibliotecas, [t[0] for t in orden],
                subsonic_url=NAVIDROME_HTTP, auth=auth_peticion(),
            )
        except sqlite3.Error:
            return jsonify(error="No se pudo completar la mezcla"), 503
    else:
        tracks = [{"id": i, "titulo": t, "artista": a} for i, t, a in orden]
    return jsonify({"familia": familia, "generos": FAMILIAS[familia], "temas": tracks})


def fluir(resp, trozo=64 * 1024):
    """Pasa el cuerpo de `resp` al cliente y cierra SIEMPRE la conexión de arriba: si el
    navegador corta (salto, cambio de tema) o el servidor de origen corta a medias."""
    try:
        yield from resp.iter_content(trozo)
    except requests.RequestException:
        return
    finally:
        resp.close()


TROZO_PUENTE = 2 * 1024 * 1024


def _fluir_por_trozos(url, primera, pos, fin, total, renovar):
    """Sirve bytes pos..fin pidiéndolos a googlevideo en rangos cortos. Un rango abierto llega
    estrangulado (~0,2 MB/s) y, si el navegador deja de leer un rato, la conexión se cae y el
    vídeo se queda a medias. Si un trozo falla, se sigue desde el último byte entregado."""
    resp, fallos = primera, 0
    try:
        while pos <= fin:
            try:
                if resp is None:
                    resp = requests.get(url, headers={"Range": f"bytes={pos}-{min(fin, pos + TROZO_PUENTE - 1)}"},
                                        stream=True, timeout=(5, 15))
                if resp.status_code in (403, 410) and renovar and fallos < 2:
                    resp.close()
                    resp = None
                    fallos += 1
                    url = renovar()
                    continue
                rango = resp.headers.get("Content-Range") or ""
                # otro tamaño = otro fichero: mezclarlo con lo ya enviado lo corrompería
                if resp.status_code != 206 or not rango.startswith(f"bytes {pos}-") \
                        or not rango.endswith(f"/{total}"):
                    raise requests.RequestException("trozo inesperado")
                antes = pos
                for datos in resp.iter_content(64 * 1024):
                    datos = datos[:fin + 1 - pos]
                    if datos:
                        pos += len(datos)
                        fallos = 0
                        yield datos
                if pos == antes:
                    raise requests.RequestException("trozo vacío")
            except (requests.RequestException, RuntimeError, subprocess.SubprocessError):
                fallos += 1
                if fallos > 3:
                    return
                time.sleep(0.3 * fallos)
            if resp is not None:
                resp.close()
                resp = None
    finally:
        if resp is not None:
            resp.close()


def puente_googlevideo(url, renovar=None):
    """Hace de puente con googlevideo, pasando el Range para que se pueda ir al minuto."""
    # SIEMPRE se pide un rango: sin cabecera Range googlevideo estrangula la descarga a
    # velocidad de reproduccion (1,2 MB en 40 s) y el navegador se queda sin datos. Con
    # "bytes=0-" manda el fichero entero de una. Si el cliente no pidio rango, su
    # respuesta vuelve a ser un 200 normal.
    rango = request.headers.get("Range")
    simple = re.fullmatch(r"bytes=(\d+)-(\d*)", rango or "bytes=0-")
    if simple and simple[2] and int(simple[2]) < int(simple[1]):
        simple = None                        # rango imposible: que conteste googlevideo
    pedido = rango
    if simple:
        ini = int(simple[1])
        ultimo = int(simple[2]) if simple[2] else None
        tope = ini + TROZO_PUENTE - 1
        pedido = f"bytes={ini}-{tope if ultimo is None else min(tope, ultimo)}"
    try:
        arriba = requests.get(url, headers={"Range": pedido}, stream=True, timeout=25)
        # URL caducada o bloqueada antes de VIDA_URL: se pide otra una vez
        if arriba.status_code in (403, 410) and renovar:
            arriba.close()
            url = renovar()
            arriba = requests.get(url, headers={"Range": pedido}, stream=True, timeout=25)
    except Exception as exc:
        return jsonify({"error": str(exc)[:160]}), 502
    pasar = ("content-type", "content-length", "content-range", "accept-ranges")
    salida = {k: v for k, v in arriba.headers.items() if k.lower() in pasar}
    estado = arriba.status_code
    entrega = re.fullmatch(r"bytes (\d+)-\d+/(\d+)", arriba.headers.get("Content-Range") or "")
    if simple and estado == 206 and entrega and int(entrega[1]) == ini:
        total = int(entrega[2])
        fin = total - 1 if ultimo is None else min(ultimo, total - 1)
        salida = {k: v for k, v in salida.items() if k.lower() not in ("content-length", "content-range")}
        salida.update({"Content-Length": str(fin - ini + 1), "Accept-Ranges": "bytes", "Cache-Control": "no-store"})
        if rango:
            salida["Content-Range"] = f"bytes {ini}-{fin}/{total}"
        cuerpo = _fluir_por_trozos(url, arriba, ini, fin, total, renovar)
        resp = Response(stream_with_context(cuerpo), status=206 if rango else 200, headers=salida)
        resp.call_on_close(arriba.close)     # también si el cliente corta antes del primer trozo
        return resp
    if not rango and estado == 206:
        estado = 200
        entero = (arriba.headers.get("Content-Range") or "").rsplit("/", 1)
        salida.pop("Content-Range", None)
        if len(entero) == 2 and entero[1].isdigit():
            salida["Content-Length"] = entero[1]
    salida["Accept-Ranges"] = "bytes"
    salida["Cache-Control"] = "no-store"
    resp = Response(stream_with_context(fluir(arriba)), status=estado, headers=salida)
    resp.call_on_close(arriba.close)     # también si el cliente corta antes del primer trozo
    return resp


@app.get("/api/oir/<video_id>")
def oir(video_id):
    """Hace de puente con googlevideo, pasando el Range para que se pueda ir al minuto."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", video_id):
        return jsonify({"error": "id no valido"}), 400
    try:
        url = url_de_audio(video_id)
    except Exception as exc:
        return jsonify({"error": f"no pude preparar el audio: {exc}"}), 502

    def renovar():
        with audio_lock:
            urls_audio.pop(video_id, None)
        return url_de_audio(video_id)
    return puente_googlevideo(url, renovar)


@app.get("/api/ver/<video_id>")
def ver(video_id):
    """Imagen del videoclip (sin sonido), para «Ahora suena» en modo vídeo."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", video_id):
        return jsonify({"error": "id no valido"}), 400
    codec = request.args.get("codec", "avc1")
    if codec not in VIDEO_CODECS:
        return jsonify({"error": "codec no valido"}), 400
    try:
        alto = int(request.args.get("alto", "720"))
    except ValueError:
        alto = 0
    if alto not in VIDEO_ALTOS:
        return jsonify({"error": "alto no valido"}), 400
    if not videoclips().conocido(video_id):
        return jsonify({"error": "video desconocido"}), 404
    clave = (codec, alto, video_id)
    guardado = cache_videos.abrir(clave)
    if guardado:
        return servir_guardado(*guardado)
    try:
        url = url_de_video(video_id, codec, alto)
    except Exception as exc:
        return jsonify({"error": f"no pude preparar el video: {exc}"}), 502

    def renovar():
        with audio_lock:
            urls_video.pop((codec, alto, video_id), None)
        return url_de_video(video_id, codec, alto)
    resp = puente_googlevideo(url, renovar)
    if getattr(resp, "status_code", 0) in (200, 206):      # los errores llegan como (json, 502)
        cache_videos.guardar(clave, lambda: bajar_video(clave, renovar))
    return resp


cache_videos = cache_video.CacheVideo(config.VIDEO_CACHE_DIR, config.VIDEO_CACHE_GB * cache_video.GB)


def bajar_video(clave, renovar):
    """(tipo, total, trozos) del vídeo entero, para guardarlo."""
    codec, alto, video_id = clave
    url = url_de_video(video_id, codec, alto)
    fin = TROZO_PUENTE - 1
    primera = requests.get(url, headers={"Range": f"bytes=0-{fin}"}, stream=True, timeout=(5, 15))
    entrega = re.fullmatch(r"bytes 0-\d+/(\d+)", primera.headers.get("Content-Range") or "")
    if primera.status_code != 206 or not entrega:
        primera.close()
        raise RuntimeError(f"HTTP {primera.status_code}")
    total = int(entrega[1])
    return (primera.headers.get("Content-Type"), total,
            _fluir_por_trozos(url, primera, 0, total - 1, total, renovar))


def servir_guardado(f, total, tipo):
    """Fichero de la caché, con rangos (el navegador salta al punto del tema)."""
    rango = request.headers.get("Range")
    pedido = re.fullmatch(r"bytes=(\d+)-(\d*)", rango or "")
    ini, fin = (int(pedido[1]), int(pedido[2] or total - 1)) if pedido else (0, total - 1)
    fin = min(fin, total - 1)
    cabeceras = {"Content-Type": tipo, "Accept-Ranges": "bytes", "Cache-Control": "no-store"}
    if ini > fin:
        f.close()
        return Response(status=416, headers={**cabeceras, "Content-Range": f"bytes */{total}"})

    def leer():
        queda = fin - ini + 1
        with f:
            f.seek(ini)
            while queda > 0 and (datos := f.read(min(256 * 1024, queda))):
                queda -= len(datos)
                yield datos
    cabeceras["Content-Length"] = str(fin - ini + 1)
    if pedido:
        cabeceras["Content-Range"] = f"bytes {ini}-{fin}/{total}"
    resp = Response(leer(), status=206 if pedido else 200, headers=cabeceras)
    resp.call_on_close(f.close)
    return resp


# --- Videoclips: buscar el vídeo oficial y su desfase (ver videoclip.py) ---
VIDEOCLIPS = config.STATE_DIR / "videoclips.json"
_videoclips = {}
_videoclips_lock = threading.Lock()


def ruta_tema(tema_id, user=None):
    """(ruta, artista, titulo) de un tema de Navidrome. Con `user`, solo si está en sus
    bibliotecas. La ruta tiene que existir y quedar dentro de una biblioteca."""
    if not config.has_navidrome_db(NAVIDROME):
        return None
    try:
        nav = sqlite3.connect(NAVIDROME, uri=True)
        try:
            sql_b, par_b = filtro_bibliotecas(user, col="m.library_id") if user else ("", ())
            fila = nav.execute("SELECT l.path, m.path, m.artist, m.title FROM media_file m "
                               "JOIN library l ON l.id = m.library_id WHERE m.id = ?" + sql_b,
                               (tema_id, *par_b)).fetchone()
        finally:
            nav.close()
    except sqlite3.Error:
        return None
    if not fila:
        return None
    base = Path(fila[0]).resolve()
    ruta = (base / fila[1]).resolve()
    if base not in ruta.parents or not ruta.is_file():
        return None
    return str(ruta), fila[2], fila[3]


_formatos_pedidos = {}


_formato_candidato = {}      # videoId -> (codec, alto) que pedirá el navegador si cuadra


def _preparar_candidato(tema_id, video):
    with audio_lock:
        formato = _formatos_pedidos.pop(tema_id, None)
        if formato:
            _formato_candidato[video] = formato
            while len(_formato_candidato) > 100:
                _formato_candidato.pop(next(iter(_formato_candidato)))


def _bajar_para_comparar(video, carpeta):
    """Audio del candidato para comparar. La misma llamada a yt-dlp deja lista la URL de la
    imagen: dos llamadas a la vez se estorban y duplican la espera del primer vídeo."""
    with audio_lock:
        formato = _formato_candidato.pop(video, None)
        clave = (*formato, video) if formato else None
        falta_imagen = formato and not _vigente(urls_video.get(clave))
        falta_audio = not _vigente(urls_audio.get(video))
    if falta_imagen and falta_audio:
        if not ytdlp_video_sem.acquire(timeout=30):
            raise RuntimeError("servidor ocupado")
        try:
            urls = _extraer_urls(video, f"{formato_video(*formato)},{FORMATO}")
        finally:
            ytdlp_video_sem.release()
        for es_video, url, desde in sorted(urls, key=lambda u: u[2]):
            _esperar_disponible(url, desde)
            if es_video:
                _guardar_url_video(clave, url)
            else:
                with audio_lock:
                    urls_audio[video] = (url, time.time())
    elif falta_imagen:
        calentar_video(video, *formato)
    url = url_de_audio(video)
    destino = os.path.join(carpeta, "c.audio")
    pos, total = 0, None
    with open(destino, "wb") as f:
        while total is None or pos < total:
            with requests.get(url, headers={"Range": f"bytes={pos}-{pos + TROZO_PUENTE - 1}"}, timeout=(5, 20)) as r:
                rango = re.fullmatch(rf"bytes {pos}-\d+/(\d+)", r.headers.get("Content-Range") or "")
                if r.status_code != 206 or not rango or not r.content:
                    with audio_lock:
                        urls_audio.pop(video, None)
                    raise RuntimeError(f"audio del videoclip: HTTP {r.status_code}")
                total = int(rango[1])
                if total > 60 * 1024 * 1024:
                    raise RuntimeError("audio del videoclip demasiado grande")
                f.write(r.content)
                pos += len(r.content)
    return destino


def videoclips():
    with _videoclips_lock:
        if "v" not in _videoclips:
            _videoclips["v"] = videoclip.Videoclips(VIDEOCLIPS, YTDLP, YTMusic, ruta_tema,
                                                     preparar=_preparar_candidato, bajar=_bajar_para_comparar)
        return _videoclips["v"]


@app.get("/api/videoclip")
def api_videoclip():
    """Estado del videoclip de un tema: pendiente | ok (video, desfase) | no_coincide (video)
    | sin_video | error. El cálculo va en segundo plano; el cliente vuelve a preguntar."""
    tema_id = (request.args.get("id") or "").strip()
    yt_id = (request.args.get("yt") or "").strip()      # tema que suena directo de YouTube
    if yt_id:
        if tema_id or not re.fullmatch(r"[A-Za-z0-9_-]{11}", yt_id):
            return jsonify({"error": "id no valido"}), 400
        usuario_o_401(escribe=False)
        tema_id = "yt:" + yt_id
    else:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", tema_id):
            return jsonify({"error": "id no valido"}), 400
        user = usuario_o_401(escribe=False)[0]
        if not ruta_tema(tema_id, user):
            return jsonify({"estado": "sin_video"})
    # El cliente dice qué formato pedirá: se resuelve ya la URL de googlevideo (yt-dlp tarda
    # ~2 s) para que /api/ver empiece al momento, también para el tema siguiente.
    codec = request.args.get("codec") or ""
    try:
        alto = int(request.args.get("alto") or 720)
    except ValueError:
        alto = 720
    if codec in VIDEO_CODECS and alto in VIDEO_ALTOS:
        with audio_lock:
            _formatos_pedidos[tema_id] = (codec, alto)
            if len(_formatos_pedidos) > 100:
                _formatos_pedidos.pop(next(iter(_formatos_pedidos)))
    estado = videoclips().estado_de(tema_id)
    if estado.get("estado") != "pendiente":
        with audio_lock:
            _formatos_pedidos.pop(tema_id, None)
    if estado.get("estado") == "ok" and estado.get("video") and codec in VIDEO_CODECS and alto in VIDEO_ALTOS:
        calentar_video(estado["video"], codec, alto)
    return jsonify(estado)


_calentando = set()


def calentar_video(video_id, codec, alto):
    """Resuelve en segundo plano la URL del vídeo si no está ya en caché."""
    clave = (codec, alto, video_id)
    if cache_videos.tiene(clave):
        return
    with audio_lock:
        guardada = urls_video.get(clave)
        if _vigente(guardada) or clave in _calentando or len(_calentando) >= 4:
            return
        _calentando.add(clave)

    def trabajo():
        try:
            url_de_video(video_id, codec, alto)
        except Exception:
            pass            # /api/ver lo volverá a intentar y dará el error
        finally:
            with audio_lock:
                _calentando.discard(clave)
    threading.Thread(target=trabajo, daemon=True, name="calentar-video").start()

@app.get("/api/recuerdos")
def mis_recuerdos():
    from contextlib import closing
    from datetime import date
    import recuerdos

    user = usuario_verificado()
    if not user:
        return jsonify(error="autenticacion requerida"), 401
    valor = request.args.get("fecha", "")
    try:
        fecha = date.fromisoformat(valor)
        if valor != fecha.isoformat():
            raise ValueError
    except ValueError:
        return jsonify(error="fecha no válida"), 400
    try:
        with closing(escuchas_db()) as con:
            respuesta = jsonify(recuerdos.calcular(con, porusuario.canon(user), fecha))
    except sqlite3.Error:
        return jsonify(error="historial no disponible"), 503
    respuesta.headers["Cache-Control"] = "private, no-store"
    return respuesta


@app.get("/api/resumen")
def resumen():
    """Lo que se sabe del gusto del usuario: sirve de contexto a las recomendaciones."""
    user, _ = usuario_o_401(escribe=False)
    datos = {"escuchas": 0, "semana": 0, "artistas": 0, "top": [],
             "temas": 0, "sencillos": 0, "biblioteca": 0, "usuario": user}
    if ESCUCHAS.exists():
        con = escuchas_db()
        try:
            sql_u, par_u = porusuario.filtro_escuchas(con, user)
            datos["escuchas"] = con.execute(
                f"SELECT COUNT(*) FROM escuchas WHERE {sql_u}", par_u).fetchone()[0]
            datos["semana"] = con.execute(f"SELECT COUNT(*) FROM escuchas WHERE ts > ? AND {sql_u}",
                                          (int(time.time()) - 7 * 86400, *par_u)).fetchone()[0]
            generos = dict(con.execute("SELECT artista, genero FROM generos"))
            veces = {}
            for (lista,) in con.execute(f"SELECT artistas FROM escuchas WHERE {sql_u}", par_u):
                for nombre in lista.split("•"):
                    nombre = nombre.strip()
                    if nombre:
                        veces[nombre] = veces.get(nombre, 0) + 1
            datos["artistas"] = len(veces)
            datos["top"] = [{"nombre": n, "veces": v, "genero": generos.get(n, "otros")}
                            for n, v in sorted(veces.items(), key=lambda x: -x[1])[:6]]
        except sqlite3.OperationalError:
            pass
        finally:
            con.close()
    if config.has_navidrome_db(NAVIDROME):
        try:
            nav = sqlite3.connect(NAVIDROME, uri=True)
            sql_b, par_b = filtro_bibliotecas(user)
            datos["temas"] = nav.execute(
                "SELECT COUNT(*) FROM media_file WHERE missing=0" + sql_b, par_b).fetchone()[0]
            datos["biblioteca"] = nav.execute(
                "SELECT COUNT(*) FROM artist WHERE missing=0 AND id IN (SELECT artist_id FROM library_artist WHERE 1=1"
                + sql_b + ")", par_b).fetchone()[0]
            datos["sencillos"] = nav.execute(
                "SELECT COUNT(*) FROM media_file WHERE missing=0 AND album='Sencillos'" + sql_b, par_b).fetchone()[0]
            nav.close()
        except sqlite3.Error:
            pass
    return jsonify(datos)


@app.post("/api/descartar")
def descartar():
    user, error = usuario_o_401()
    if error:
        return error
    datos = request.get_json(force=True, silent=True) or {}
    clave = (datos.get("clave") or "").strip()
    if not re.fullmatch(r"[a-z0-9]{1,120}", clave):
        return jsonify({"error": "clave no valida"}), 400
    with closing(porusuario.abrir_escuchas(ESCUCHAS)) as con:
        porusuario.asegurar_esquema(con)   # migra a "por usuario" si aun no se hizo
        con.execute("INSERT OR REPLACE INTO descartados(usuario,clave,nombre,ts) VALUES(?,?,?,?)",
                    (user, clave, (datos.get("nombre") or "")[:120], int(time.time())))
        con.execute("DELETE FROM recomendaciones WHERE clave=? AND usuario=?", (clave, user))
        con.commit()
    return jsonify({"ok": True})


MUSICA = config.MUSIC_DIR
PAPELERA = config.TRASH_DIR
VIDA_PAPELERA = 30 * 86400
indice_lock = threading.Lock()


def raices_bibliotecas():
    """Carpetas de las bibliotecas de Navidrome (la comun y la de cada cuenta): lo unico que
    se puede mandar a la papelera. Si la BD no responde, solo la comun."""
    raices = [MUSICA.resolve()]
    if config.has_navidrome_db(NAVIDROME):
        try:
            nav = sqlite3.connect(NAVIDROME, uri=True)
            raices += [Path(p).resolve() for (p,) in nav.execute("SELECT path FROM library")]
            nav.close()
        except sqlite3.Error:
            pass
    return list(dict.fromkeys(raices))


def a_papelera(ruta, sello):
    """Mueve un fichero de la biblioteca a la papelera (puede estar en otro disco) y
    quita las carpetas que queden vacias. Nada fuera de MUSICA se toca."""
    real = Path(ruta).resolve()
    raiz = next((r for r in raices_bibliotecas() if r in real.parents), None)
    if raiz is None or not real.is_file():
        return False
    # la comun (admin) cuelga directa de la papelera; la de una cuenta, bajo su nombre
    destino = PAPELERA / sello / ("" if raiz == MUSICA.resolve() else raiz.name) / real.relative_to(raiz)
    destino.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(real, destino)  # rename() falla con EXDEV entre sistemas de ficheros
    carpeta = real.parent
    while carpeta != raiz and not any(carpeta.iterdir()):
        carpeta.rmdir()
        carpeta = carpeta.parent
    return True


def vaciar_papelera_vieja():
    if not PAPELERA.is_dir():
        return
    limite = time.time() - VIDA_PAPELERA
    for tanda in PAPELERA.iterdir():
        if tanda.is_dir() and tanda.stat().st_mtime < limite:
            shutil.rmtree(tanda, ignore_errors=True)


def quitar_del_indice(rutas):
    """Sin esto el tema seguiria saliendo como `ya` y no se podria volver a bajar."""
    with indice_lock:
        for fichero in [INDEX, *sorted(INDEX.parent.glob("index-*.tsv"))]:
            lineas = fichero.read_text().splitlines(keepends=True)
            quedan = [l for l in lineas if l.rstrip("\n").split("\t")[-1] not in rutas]
            if len(quedan) != len(lineas):
                temporal = fichero.with_suffix(".tmp")
                temporal.write_text("".join(quedan))
                temporal.replace(fichero)


@app.post("/api/borrar")
def borrar():
    """Borra de la biblioteca un tema o un disco entero, por su id de Navidrome. Los
    ficheros van a PAPELERA y se eliminan de verdad pasados 30 dias."""
    datos = request.get_json(force=True, silent=True) or {}
    campo = "album_id" if datos.get("tipo") == "album" else "id"
    ref = (datos.get("id") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", ref):
        return jsonify({"error": "id no valido"}), 400
    # Con credenciales: solo en las bibliotecas de ese usuario (y 401 si no valen). Sin
    # credenciales (APK en la LAN, modo compatible) se mantiene lo de antes.
    sql_b, par_b = "", ()
    if auth_peticion():
        user = usuario_peticion()
        if user is None:
            return jsonify({"error": "usuario no valido"}), 401
        sql_b, par_b = filtro_bibliotecas(user, col="m.library_id")
    if not config.has_navidrome_db(NAVIDROME):
        return jsonify({"error": "El borrado desde la web requiere acceso local a navidrome.db y a la carpeta de música."}), 501
    try:
        nav = sqlite3.connect(NAVIDROME, uri=True)
        filas = nav.execute(
            "SELECT l.path, m.path FROM media_file m JOIN library l ON l.id = m.library_id"
            f" WHERE m.{campo} = ? AND m.missing = 0" + sql_b, (ref, *par_b)).fetchall()
        nav.close()
    except sqlite3.Error as exc:
        return jsonify({"error": str(exc)[:160]}), 500
    if not filas:
        return jsonify({"error": "no esta en la biblioteca"}), 404
    sello = time.strftime("%Y%m%d-%H%M%S")
    borradas = set()
    for raiz, relativa in filas:
        ruta = str(Path(raiz) / relativa)
        try:
            if a_papelera(ruta, sello):
                borradas.add(ruta)
        except OSError:
            pass
    if not borradas:
        return jsonify({"error": "no se pudo borrar"}), 500
    quitar_del_indice(borradas)
    vaciar_papelera_vieja()
    return jsonify({"ok": True, "borrados": len(borradas)})


SUSCRIPCIONES = config.STATE_DIR / "suscripciones.json"
NOVEDADES = config.STATE_DIR / "novedades.json"


def encolar(modo, ref, datos, extra=(), silencio=False, id_trabajo=None, **campos):
    trabajo = {
        "id": (id_trabajo or ref)[:200], "modo": modo, "ref": ref, "extra": list(extra),
        "titulo": (datos.get("titulo") or ref)[:120],
        "artista": (datos.get("artista") or "")[:120],
        "portada": (datos.get("portada") or "")[:400],
        "estado": "en cola", "hechos": 0, "ultima": "", "creado": time.time(),
        "silencio": bool(silencio), **campos,
    }
    with trabajos_lock:
        if any(t["ref"] == ref and t["estado"] in ("en cola", "bajando") for t in trabajos):
            return jsonify({"ok": True, "duplicado": True, "id": trabajo["id"]})
        trabajos.insert(0, trabajo)
    cola.put(trabajo)
    return jsonify({"ok": True, "id": trabajo["id"]})


_YOUTUBE = re.compile(r"https?://(?:[a-z]+\.)?(?:youtube\.com|youtu\.be)/\S+", re.I)


@app.post("/api/bajar-url")
def bajar_url():
    """{texto}: lo que manda "Compartir" del movil (suele venir con texto alrededor del link).
    `ytm-import url` decide si es tema, disco, lista o artista."""
    datos = request.get_json(force=True, silent=True) or {}
    m = _YOUTUBE.search(datos.get("texto") or "")
    if not m or len(m.group(0)) > 400:
        return jsonify({"error": "no veo ningun link de YouTube"}), 400
    url = m.group(0)
    return encolar("url", url, dict(datos, titulo=datos.get("titulo") or "Link compartido"))

# ---------- importar listas (URL de YouTube / YT Music o CSV) ----------
IMPORTAR_DIR = config.STATE_DIR / "importar"
MAX_CSV = 2 * 1024 * 1024
_PLAYLIST_ID = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{11,63}")
_HOSTS_YOUTUBE = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
_HOSTS_OTROS = ("spoti.fi", "apple.com", "tidal.com", "amazon.com", "soundcloud.com")
_HOSTS_DEEZER = {"deezer.com", "www.deezer.com", "link.deezer.com", "deezer.page.link"}
_DEEZER_PLAYLIST = re.compile(r"^/(?:[a-z]{2}(?:-[a-z]{2})?/)?playlist/(\d{1,15})/?$", re.I)
MAX_FILAS_DEEZER = 1500
_HOSTS_SPOTIFY = {"open.spotify.com", "spotify.link", "spotify.app.link", "link.spotify.com"}
_SPOTIFY_RUTA = re.compile(r"^/(?:intl-[a-z]{2}(?:-[a-z]{2})?/)?(playlist|album)/([A-Za-z0-9]{22})/?$")
SPOTIFY_ENV = config.CONFIG_DIR / "spotify.env"
SPOTIFY_UA = "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0"
SPOTIFY_EMBED_TOPE = 100
MAX_IMPORT_PENDIENTES = 20          # importaciones en cola/bajando a la vez
MAX_IMPORT_CSV = 30                 # CSV temporales a la vez en IMPORTAR_DIR
MAX_IMPORT_BYTES = 24 * 1024 * 1024  # y su peso total
VIDA_API_CAIDA = 6 * 3600
MSG_OTRAS = ("Apple Music y Tidal todavia no se importan por enlace: "
             "exporta la lista a CSV con TuneMyMusic y sube el fichero.")


def cola_importar(t):
    """Campos extra de /api/cola para trabajos de importacion (total y resumen del informe)."""
    if not t.get("importar"):
        return {}
    inf = t.get("informe")
    return {"importar": True, "total": t.get("total"), "aviso": t.get("aviso") or "",
            "resumen": {k: inf.get("n_" + k, 0) for k in ("encontrados", "dudosos", "no_encontrados", "errores", "fallidos")}
            if inf else None}


def detectar_fuente_url(texto):
    """('lista', playlistId) o ('error', mensaje). Solo YouTube / YouTube Music."""
    from urllib.parse import urlparse, parse_qs
    texto = (texto or "").strip()
    if not texto or len(texto) > 500:
        return "error", "falta el enlace de la lista"
    try:
        u = urlparse(texto)
    except ValueError:
        return "error", "enlace no valido"
    host = (u.hostname or "").lower()
    if u.scheme not in ("http", "https") or not host:
        return "error", "el enlace debe empezar por https://"
    if any(host == h or host.endswith("." + h) for h in _HOSTS_OTROS):
        return "error", MSG_OTRAS
    if host in _HOSTS_SPOTIFY:
        if host != "open.spotify.com":
            return "spotify_enlace", texto
        m = _SPOTIFY_RUTA.match(u.path)
        if not m:
            return "error", "de Spotify solo se importan listas y albumes (open.spotify.com/playlist/<id>)"
        return "spotify", f"{m.group(1)}:{m.group(2)}"
    if host in _HOSTS_DEEZER:
        if host in ("link.deezer.com", "deezer.page.link"):
            return "deezer_enlace", texto
        m = _DEEZER_PLAYLIST.match(u.path)
        if not m:
            return "error", "de Deezer solo se importan listas (deezer.com/playlist/<id>)"
        return "deezer", m.group(1)
    if host not in _HOSTS_YOUTUBE:
        return "error", "enlace no reconocido: pega una lista de YouTube / YouTube Music o sube un CSV"
    pid = (parse_qs(u.query).get("list") or [""])[0]
    if not _PLAYLIST_ID.fullmatch(pid):
        return "error", "no veo una lista (parametro list=) valida en ese enlace"
    return "lista", pid


def tope_importaciones():
    """Mensaje de error si hay demasiadas importaciones pendientes o CSV/bytes acumulados
    en IMPORTAR_DIR (disco del LXC), o None. Devuelve 429 al llamador."""
    with trabajos_lock:
        activas = sum(1 for t in trabajos if t.get("importar") and t["estado"] in ("en cola", "bajando"))
    if activas >= MAX_IMPORT_PENDIENTES:
        return "hay demasiadas importaciones en curso; espera a que terminen"
    n = total = 0
    try:
        for f in IMPORTAR_DIR.iterdir():
            try:
                n += 1
                total += f.stat().st_size
            except OSError:
                pass
    except OSError:
        return None
    if n >= MAX_IMPORT_CSV or total >= MAX_IMPORT_BYTES:
        return "hay demasiados ficheros de importacion pendientes; prueba en unos minutos"
    return None


def con_aviso(resp, aviso):
    """Anade `aviso` al JSON de una respuesta de encolar()."""
    if not aviso:
        return resp
    payload = resp.get_json()
    payload["aviso"] = aviso
    return jsonify(payload)


def aviso_truncado(n):
    if n >= MAX_FILAS_DEEZER:
        return (f"Solo se han importado los primeros {MAX_FILAS_DEEZER} temas: "
                "la lista puede tener mas. Divide la lista en varias para traerla entera.")
    return ""


def limpiar_nombre(nombre, defecto=""):
    nombre = re.sub(r"[\x00-\x1f\x7f/\\]+", " ", str(nombre or "")).strip().lstrip("-").strip(" .")[:80].strip(" .")
    return nombre or defecto


def _verdadero(v):
    return str(v).strip().lower() in ("1", "true", "on", "yes", "si")


def guardar_csv_temporal(datos):
    """Valida (tamano, texto) y guarda en IMPORTAR_DIR con permisos 600. Devuelve (ruta, error)."""
    if not datos:
        return None, "el fichero esta vacio"
    if len(datos) > MAX_CSV:
        return None, "el CSV pesa mas de 2 MB"
    if b"\0" in datos:
        return None, "eso no parece un CSV de texto"
    IMPORTAR_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    antiguo = time.time() - 86400
    for viejo in IMPORTAR_DIR.glob("*.csv"):
        try:
            if viejo.stat().st_mtime < antiguo:
                viejo.unlink()
        except OSError:
            pass
    ruta = IMPORTAR_DIR / f"{uuid.uuid4().hex}.csv"
    fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(datos)
    return ruta, None


def resolver_enlace_deezer(url, maximo=4):
    """Sigue los redirects de link.deezer.com a mano, solo hacia hosts de Deezer.
    Devuelve el id numerico de la playlist o None."""
    from urllib.parse import urlparse, urljoin
    for _ in range(maximo + 1):
        u = urlparse(url)
        if u.scheme != "https" or (u.hostname or "").lower() not in _HOSTS_DEEZER:
            return None
        m = _DEEZER_PLAYLIST.match(u.path)
        if m:
            return m.group(1)
        try:
            r = requests.get(url, allow_redirects=False, timeout=8, stream=True)
            r.close()
        except requests.RequestException:
            return None
        loc = r.headers.get("Location")
        if r.status_code not in (301, 302, 303, 307, 308) or not loc:
            return None
        url = urljoin(url, loc)
    return None


def deezer_playlist(pid, tope=MAX_FILAS_DEEZER):
    """(titulo, filas) de una playlist publica de Deezer. filas: titulo, artista, album, dur (s), isrc.
    Pagina por `next` solo dentro de api.deezer.com. Lanza ValueError si no se puede."""
    if not re.fullmatch(r"\d{1,15}", str(pid)):
        raise ValueError("id de Deezer no valido")
    try:
        r = requests.get(f"https://api.deezer.com/playlist/{pid}", timeout=10)
        meta = r.json()
    except (requests.RequestException, ValueError):
        raise ValueError("Deezer no responde")
    if not isinstance(meta, dict) or meta.get("error") or "tracks" not in meta:
        raise ValueError("lista de Deezer no encontrada o privada")
    titulo = str(meta.get("title") or f"Deezer {pid}")
    filas = []
    url = f"https://api.deezer.com/playlist/{pid}/tracks?limit=100&index=0"
    paginas = 0
    while url and len(filas) < tope and paginas < 30:
        paginas += 1
        try:
            datos = requests.get(url, timeout=10).json()
        except (requests.RequestException, ValueError):
            raise ValueError("Deezer no responde")
        if not isinstance(datos, dict) or datos.get("error"):
            raise ValueError("Deezer devolvio un error")
        for t in datos.get("data") or []:
            if not isinstance(t, dict) or not t.get("title") or t.get("readable") is False:
                continue
            filas.append({
                "titulo": str(t["title"])[:200],
                "artista": str((t.get("artist") or {}).get("name") or "")[:200],
                "album": str((t.get("album") or {}).get("title") or "")[:200],
                "dur": int(t["duration"]) if str(t.get("duration") or "").isdigit() else None,
                "isrc": str(t.get("isrc") or "")[:20],
            })
        siguiente = datos.get("next")
        url = siguiente if isinstance(siguiente, str) and siguiente.startswith("https://api.deezer.com/") else None
    if not filas:
        raise ValueError("la lista de Deezer no tiene temas")
    return titulo, filas[:tope]


def resolver_enlace_spotify(url, maximo=4):
    """Sigue a mano los redirects de spotify.link, solo hacia hosts de Spotify.
    Devuelve 'playlist:<id>' / 'album:<id>' o None."""
    from urllib.parse import urlparse, urljoin
    for _ in range(maximo + 1):
        u = urlparse(url)
        if u.scheme != "https" or (u.hostname or "").lower() not in _HOSTS_SPOTIFY:
            return None
        m = _SPOTIFY_RUTA.match(u.path) if u.hostname == "open.spotify.com" else None
        if m:
            return f"{m.group(1)}:{m.group(2)}"
        try:
            r = requests.get(url, allow_redirects=False, timeout=8, stream=True,
                             headers={"User-Agent": SPOTIFY_UA})
            r.close()
        except requests.RequestException:
            return None
        loc = r.headers.get("Location")
        if r.status_code not in (301, 302, 303, 307, 308) or not loc:
            return None
        url = urljoin(url, loc)
    return None


def extraer_embed_spotify(html):
    """(tipo, nombre, filas) del __NEXT_DATA__ de open.spotify.com/embed/... Lanza ValueError."""
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html or "", re.S)
    if not m:
        raise ValueError("Spotify no ha dado la lista (puede ser privada)")
    try:
        ent = json.loads(m.group(1))["props"]["pageProps"]["state"]["data"]["entity"]
    except (ValueError, KeyError, TypeError):
        raise ValueError("Spotify no ha dado la lista (puede ser privada)")
    nombre = str(ent.get("name") or ent.get("title") or "Lista de Spotify")
    album = nombre if ent.get("type") == "album" else ""
    filas = []
    for t in ent.get("trackList") or []:
        if not isinstance(t, dict) or not t.get("title"):
            continue
        artistas = [a.strip() for a in re.split(r"[,;]", str(t.get("subtitle") or "").replace("\xa0", " ")) if a.strip()]
        dur = t.get("duration")
        filas.append({"titulo": str(t["title"])[:200], "artista": artistas[0][:200] if artistas else "",
                      "artistas": [a[:200] for a in artistas], "album": album[:200],
                      "dur": int(dur) // 1000 if isinstance(dur, (int, float)) and dur > 0 else None, "isrc": ""})
    if not filas:
        raise ValueError("la lista de Spotify no tiene temas legibles")
    return ent.get("type") or "playlist", nombre, filas[:MAX_FILAS_DEEZER]


_spotify_api = {"caida_hasta": 0.0, "token": None, "token_hasta": 0.0}


def _spotify_credenciales():
    try:
        env = dict(l.split("=", 1) for l in SPOTIFY_ENV.read_text().splitlines()
                   if "=" in l and not l.startswith("#"))
    except OSError:
        return None
    cid, sec = env.get("SPOTIFY_CLIENT_ID", "").strip().strip("\"'"), env.get("SPOTIFY_CLIENT_SECRET", "").strip().strip("\"'")
    return (cid, sec) if cid and sec else None


def spotify_api_lista(tipo, ident, tope=MAX_FILAS_DEEZER):
    """(nombre, filas) por la Web API, o None si no esta disponible (sin credenciales,
    403 sin Premium, red). El 401/403 se recuerda VIDA_API_CAIDA para no repetir la llamada."""
    ahora = time.time()
    if ahora < _spotify_api["caida_hasta"]:
        return None
    cred = _spotify_credenciales()
    if not cred:
        return None
    try:
        if not _spotify_api["token"] or ahora >= _spotify_api["token_hasta"]:
            r = requests.post("https://accounts.spotify.com/api/token", data={"grant_type": "client_credentials"},
                              auth=cred, timeout=10)
            if r.status_code != 200:
                _spotify_api["caida_hasta"] = ahora + VIDA_API_CAIDA
                return None
            _spotify_api["token"] = r.json()["access_token"]
            _spotify_api["token_hasta"] = ahora + max(60, int(r.json().get("expires_in", 3600)) - 60)
        cab = {"Authorization": f"Bearer {_spotify_api['token']}"}
        raiz = f"https://api.spotify.com/v1/{'playlists' if tipo == 'playlist' else 'albums'}/{ident}"
        meta = requests.get(raiz, headers=cab, params={"fields": "name"}, timeout=10)
        if meta.status_code in (401, 403):
            _spotify_api["caida_hasta"] = ahora + VIDA_API_CAIDA
            return None
        if meta.status_code != 200:
            return None
        nombre = str(meta.json().get("name") or "Lista de Spotify")
        url, filas, paginas = f"{raiz}/tracks?limit=50", [], 0
        while url and len(filas) < tope and paginas < 40:
            paginas += 1
            r = requests.get(url, headers=cab, timeout=10)
            if r.status_code in (401, 403):
                _spotify_api["caida_hasta"] = ahora + VIDA_API_CAIDA
                return None
            if r.status_code != 200:
                return None
            datos = r.json()
            for it in datos.get("items") or []:
                t = it.get("track") if tipo == "playlist" else it
                if not isinstance(t, dict) or not t.get("name"):
                    continue
                arts = [a.get("name", "") for a in t.get("artists") or [] if a.get("name")]
                filas.append({"titulo": str(t["name"])[:200], "artista": arts[0][:200] if arts else "",
                              "artistas": [a[:200] for a in arts],
                              "album": str((t.get("album") or {}).get("name") or (nombre if tipo == "album" else ""))[:200],
                              "dur": int(t["duration_ms"]) // 1000 if t.get("duration_ms") else None,
                              "isrc": str((t.get("external_ids") or {}).get("isrc") or "")[:20]})
            sig = datos.get("next")
            url = sig if isinstance(sig, str) and sig.startswith("https://api.spotify.com/") else None
        return (nombre, filas[:tope]) if filas else None
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return None


def spotify_lista(clave):
    """clave 'playlist:<id>' | 'album:<id>' -> (nombre, filas, aviso). ValueError si no se puede."""
    tipo, _, ident = clave.partition(":")
    if tipo not in ("playlist", "album") or not re.fullmatch(r"[A-Za-z0-9]{22}", ident):
        raise ValueError("id de Spotify no valido")
    r = spotify_api_lista(tipo, ident)
    if r:
        return r[0], r[1], ""
    try:
        resp = requests.get(f"https://open.spotify.com/embed/{tipo}/{ident}", timeout=12,
                            headers={"User-Agent": SPOTIFY_UA, "Accept-Language": "es,en;q=0.8"})
    except requests.RequestException:
        raise ValueError("Spotify no responde")
    if resp.status_code != 200:
        raise ValueError("Spotify no ha dado la lista (puede ser privada)")
    _, nombre, filas = extraer_embed_spotify(resp.text)
    aviso = ""
    if tipo == "playlist" and len(filas) >= SPOTIFY_EMBED_TOPE:
        aviso = (f"Spotify solo deja leer los primeros {SPOTIFY_EMBED_TOPE} temas sin cuenta Premium; "
                 "para la lista completa exporta a CSV con Exportify.")
    return nombre, filas, aviso


def escribir_csv_interno(filas):
    """CSV estilo Exportify en IMPORTAR_DIR (600) para el camino `takeout`."""
    import csv, io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Track Name", "Artist Name(s)", "Album Name", "Duration (ms)", "ISRC"])
    for f in filas:
        w.writerow([f["titulo"], ";".join(f.get("artistas") or [f["artista"]]), f["album"], (f["dur"] or 0) * 1000 or "", f.get("isrc", "")])
    return guardar_csv_temporal(buf.getvalue().encode("utf-8"))


@app.post("/api/web/vinculo")
def vista_vinculo():
    """Consulta anónima de una lista pública. No crea trabajos ni escribe playlists."""
    datos = request.get_json(silent=True)
    enlace = datos.get("url") if isinstance(datos, dict) else None
    if not isinstance(enlace, str):
        return jsonify(error="Falta el enlace"), 400
    tipo, pid = detectar_fuente_url(enlace)
    aviso = ""
    try:
        if tipo == "spotify" and pid.startswith("playlist:"):
            titulo, filas, aviso = spotify_lista(pid)
            url = "https://open.spotify.com/playlist/" + pid.split(":")[1]
        elif tipo == "deezer":
            titulo, filas = deezer_playlist(pid)
            url = "https://www.deezer.com/playlist/" + pid
        elif tipo == "lista":
            lista = cuentayt.ampliar_pool(YTMusic()).get_playlist(pid, limit=500)
            titulo = lista.get("title")
            filas = [{"titulo": t.get("title"), "artista": nombres(t)}
                     for t in (lista.get("tracks") or []) if t.get("videoId") and t.get("isAvailable", True)]
            url = "https://music.youtube.com/playlist?list=" + pid
        else:
            return jsonify(error="Usa el enlace directo de una playlist pública de YouTube, Spotify o Deezer"), 400
    except Exception:
        return jsonify(error="No se ha podido consultar la lista pública"), 502
    if len(filas) >= 500:
        aviso = "Se comprueban los primeros 500 temas disponibles."
    temas = [{"titulo": str(t["titulo"])[:200], "artista": str(t.get("artista") or "")[:200]}
             for t in filas[:500] if t.get("titulo")]
    if not temas:
        return jsonify(error="No se han encontrado temas disponibles"), 422
    return jsonify(url=url, titulo=str(titulo or "Playlist")[:120], temas=temas, aviso=aviso)


@app.post("/api/importar")
def importar():
    """{url, nombre?, silencio?} JSON, o multipart con `csv` (+ nombre, silencio)."""
    exceso = tope_importaciones()
    if exceso:
        return jsonify({"error": exceso}), 429
    if request.content_length and request.content_length > MAX_CSV + 64 * 1024:
        return jsonify({"error": "el CSV pesa mas de 2 MB"}), 413
    fichero = request.files.get("csv") if request.mimetype == "multipart/form-data" else None
    if fichero is not None:
        nombre = limpiar_nombre(request.form.get("nombre"))
        silencio = _verdadero(request.form.get("silencio"))
        original = fichero.filename or ""
        if not original.lower().endswith(".csv"):
            return jsonify({"error": "solo se admiten ficheros .csv"}), 400
        datos = fichero.stream.read(MAX_CSV + 1)
        ruta, err = guardar_csv_temporal(datos)
        if err:
            return jsonify({"error": err}), 413 if "2 MB" in err else 400
        nombre = nombre or limpiar_nombre(Path(original).stem, "Lista importada")
        ident = f"csv-{ruta.stem[:12]}"
        informe = str(ruta.with_suffix(".json"))
        resp = encolar("takeout", str(ruta), {"titulo": nombre}, extra=[nombre], silencio=silencio,
                       id_trabajo=ident, importar=True, temporal=str(ruta), informe_ruta=informe)
        return resp
    datos = request.get_json(force=True, silent=True) or {}
    tipo, valor = detectar_fuente_url(datos.get("url"))
    if tipo == "error":
        return jsonify({"error": valor}), 400
    nombre = limpiar_nombre(datos.get("nombre"))
    if tipo in ("spotify", "spotify_enlace"):
        clave = valor if tipo == "spotify" else resolver_enlace_spotify(valor)
        if not clave:
            return jsonify({"error": "ese enlace de Spotify no lleva a una lista o album"}), 400
        try:
            titulo, filas, aviso = spotify_lista(clave)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 502
        ruta, err = escribir_csv_interno(filas)
        if err:
            return jsonify({"error": err}), 400
        nombre = nombre or limpiar_nombre(titulo, "Lista de Spotify")
        aviso = " ".join(x for x in (aviso, aviso_truncado(len(filas))) if x)
        resp = encolar("takeout", str(ruta), {"titulo": nombre}, extra=[nombre],
                       silencio=_verdadero(datos.get("silencio")), id_trabajo=f"spotify-{ruta.stem[:12]}",
                       importar=True, temporal=str(ruta), informe_ruta=str(ruta.with_suffix(".json")),
                       aviso=aviso)
        return con_aviso(resp, aviso)
    if tipo in ("deezer", "deezer_enlace"):
        pid = valor if tipo == "deezer" else resolver_enlace_deezer(valor)
        if not pid:
            return jsonify({"error": "ese enlace de Deezer no lleva a una lista"}), 400
        try:
            titulo, filas = deezer_playlist(pid)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 502
        ruta, err = escribir_csv_interno(filas)
        if err:
            return jsonify({"error": err}), 400
        nombre = nombre or limpiar_nombre(titulo, "Lista de Deezer")
        aviso = aviso_truncado(len(filas))
        resp = encolar("takeout", str(ruta), {"titulo": nombre}, extra=[nombre],
                       silencio=_verdadero(datos.get("silencio")), id_trabajo=f"deezer-{ruta.stem[:12]}",
                       importar=True, temporal=str(ruta), informe_ruta=str(ruta.with_suffix(".json")),
                       aviso=aviso)
        return con_aviso(resp, aviso)
    extra = [nombre] if nombre else []
    informe = str(IMPORTAR_DIR / f"{uuid.uuid4().hex}.json")
    IMPORTAR_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    return encolar("lista", valor, {"titulo": nombre or "Lista de YouTube"}, extra=extra,
                   silencio=_verdadero(datos.get("silencio")), importar=True, informe_ruta=informe)


@app.get("/api/importar/<ident>")
def importar_estado(ident):
    with trabajos_lock:
        t = next((t for t in trabajos if t.get("importar") and t["id"] == ident), None)
        if t is None:
            return jsonify({"error": "importacion no encontrada"}), 404
        return jsonify({"id": t["id"], "titulo": t["titulo"], "estado": t["estado"],
                        "hechos": t["hechos"], "total": t.get("total"), "ultima": t["ultima"],
                        "informe": t.get("informe"), "aviso": t.get("aviso") or ""})


# ---------- estado por usuario (bienvenida) ----------
USUARIOS = config.STATE_DIR / "usuarios.json"
_usuarios_lock = threading.Lock()


def usuario_verificado():
    """Usuario Navidrome de la peticion: u/t/s de Subsonic en la query, comprobados con un
    ping a Navidrome. None si faltan o no valen. Si exigir_auth_api ya lo comprobo en esta
    peticion, se reutiliza (un solo ping)."""
    if "_usuario_verificado" in g:
        return g._usuario_verificado
    return _usuario_verificado_ping()


def _usuario_verificado_ping():
    auth = auth_peticion()
    user = auth.get("u", "")
    if not auth or not porusuario.USUARIO_RE.fullmatch(user):
        return None
    return user if ping_navidrome(auth) else None


def _leer_usuarios():
    try:
        d = json.loads(USUARIOS.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


@app.route("/api/bienvenida", methods=["GET", "POST"])
def bienvenida():
    """Tarjeta de 'trae tus listas': vista o no, por usuario y guardado en el servidor."""
    user = usuario_verificado()
    if not user:
        return jsonify({"error": "usuario no valido"}), 401
    with _usuarios_lock:
        todos = _leer_usuarios()
        if request.method == "POST":
            todos.setdefault(user, {})["bienvenida_vista"] = int(time.time())
            tmp = USUARIOS.with_suffix(".tmp")
            tmp.write_text(json.dumps(todos, ensure_ascii=False, indent=1))
            tmp.replace(USUARIOS)
        vista = bool(todos.get(user, {}).get("bienvenida_vista"))
    return jsonify({"vista": vista or request.method == "POST", "usuario": user})


# ---------- conectar la cuenta de YouTube Music del usuario (OAuth device flow) ----------
_flujos = {}                 # usuario -> estado del flujo en curso (en memoria)
_flujos_lock = threading.Lock()
VIDA_FLUJO_FIN = 600         # s que se recuerda un flujo ya terminado


def usuario_con_token():
    """(usuario, error_respuesta). Exige u/t/s Subsonic VERIFICADOS (sin credenciales NO vale
    como admin) y un usuario compatible con `ytm-import --cuenta`."""
    if not (all(auth_peticion().get(k) for k in ("u", "t", "s"))):
        return None, (jsonify({"error": "falta u/t/s del usuario"}), 401)
    real = usuario_verificado()
    if not real:
        return None, (jsonify({"error": "usuario no valido"}), 401)
    user = porusuario.canon(real)
    if not cuentayt.USUARIO_CUENTA_RE.fullmatch(user):
        return None, (jsonify({"error": "tu nombre de usuario no es compatible con la importacion"}), 400)
    return (user, real), None


def encolar_cuenta(user, modo, titulo):
    """Trabajo `ytm-import <modo>` con la cuenta de YouTube Music del usuario (YTM_CUENTA)."""
    ident = f"yt-{user}-{modo}-{int(time.time())}"
    encolar(modo, f"cuenta:{user}:{modo}", {"titulo": titulo}, id_trabajo=ident, importar=True,
            cmd=[modo], env={} if user == porusuario.ADMIN else {"YTM_CUENTA": user}, sin_total=True)
    return ident


@app.get("/api/cuenta-yt/estado")
def cuenta_yt_estado():
    """Estado de la conexion: configurado (hay client_id de Google), conectada (ya hay sesion
    guardada) y, si hay un flujo en marcha, lo consulta a Google (como mucho cada `intervalo`)."""
    ident, error = usuario_con_token()
    if error:
        return error
    user, _real = ident
    base = {"configurado": cuentayt.credenciales_google() is not None,
            "conectada": cuentayt.tiene_cuenta(user), "puede_reemplazar": True}
    with _flujos_lock:
        f = _flujos.get(user)
        if not f:
            return jsonify(dict(base, estado="nada"))
        ahora = time.time()
        if f["estado"] == "esperando":
            if ahora > f["expira"]:
                f["estado"] = "caducado"
            elif ahora >= f["proxima"]:
                f["proxima"] = ahora + f["intervalo"]
                res, dato = cuentayt.consultar_flujo(f["device_code"])
                if res == "lento":
                    f["intervalo"] += 5
                elif res == "ok":
                    try:
                        cuentayt.guardar_cuenta(user, dato)
                        if user != porusuario.ADMIN:   # el admin usa la configuracion por defecto de ytm-import
                            cuentayt.guardar_navidrome(
                                user, NAVIDROME_HTTP, f["usuario_real"], f["salt"], f["token"])
                    except (OSError, ValueError) as exc:
                        f["estado"], f["error"] = "error", str(exc)[:100]
                    else:
                        with _api_lock:   # el token OAuth no toca las cookies: la API principal sigue igual
                            _yt_usuarios.pop(user, None)
                        f["estado"] = "conectada"
                        f["trabajos"] = [encolar_cuenta(user, "sincronizar", "Tus listas de YouTube Music"),
                                         encolar_cuenta(user, "megusta", "Tus Me gusta de YouTube Music")]
                        f["fin"] = ahora
                elif res in ("denegado", "caducado"):
                    f["estado"] = res
                elif res == "error":
                    f["estado"], f["error"] = "error", dato
        out = dict(base, estado=f["estado"], trabajos=f.get("trabajos") or [], error=f.get("error") or "")
        if f["estado"] == "esperando":
            out.update(user_code=f["user_code"], verification_url=f["verification_url"],
                       caduca_en=max(0, int(f["expira"] - ahora)))
        elif f["estado"] != "conectada" or ahora - f.get("fin", ahora) > VIDA_FLUJO_FIN:
            _flujos.pop(user, None)
        return jsonify(out)


@app.post("/api/cuenta-yt/iniciar")
def cuenta_yt_iniciar():
    """Empieza el enlace: devuelve user_code y verification_url para que el usuario autorice
    en google.com/device. Despues se consulta /api/cuenta-yt/estado."""
    ident, error = usuario_con_token()
    if error:
        return error
    user, real = ident
    if cuentayt.credenciales_google() is None:
        return jsonify({"error": "Pendiente de configurar por el administrador", "configurado": False}), 503
    datos = request.get_json(force=True, silent=True) or {}
    if cuentayt.tiene_cuenta(user) and not _verdadero(datos.get("reemplazar")):
        return jsonify({"error": "ya tienes una cuenta de YouTube Music enlazada", "conectada": True,
                        "puede_reemplazar": True}), 409
    with _flujos_lock:
        existente = _flujos.get(user)
        if existente and existente["estado"] == "esperando" and time.time() < existente["expira"]:
            return jsonify({"ok": True, "user_code": existente["user_code"],
                            "verification_url": existente["verification_url"],
                            "caduca_en": int(existente["expira"] - time.time()),
                            "intervalo": existente["intervalo"]})
        if len(_flujos) > 50:
            for k in [k for k, v in _flujos.items() if v["estado"] != "esperando"]:
                _flujos.pop(k, None)
        try:
            g = cuentayt.iniciar_flujo()
        except RuntimeError as exc:
            return jsonify({"error": str(exc)}), 502
        ahora = time.time()
        intervalo = max(3, int(g.get("interval") or 5))
        _flujos[user] = {"estado": "esperando", "device_code": g["device_code"], "user_code": str(g["user_code"]),
                         "verification_url": str(g.get("verification_url") or "https://www.google.com/device"),
                         "expira": ahora + min(int(g.get("expires_in") or 1800), 1800),
                         "intervalo": intervalo, "proxima": ahora + intervalo,
                         "usuario_real": real, "salt": auth_peticion()["s"], "token": auth_peticion()["t"]}
        f = _flujos[user]
    return jsonify({"ok": True, "user_code": f["user_code"], "verification_url": f["verification_url"],
                    "caduca_en": int(f["expira"] - ahora), "intervalo": intervalo})


@app.post("/api/cuenta-yt/importar")
def cuenta_yt_importar():
    """Vuelve a traer playlists y Me gusta de la cuenta ya enlazada del usuario."""
    ident, error = usuario_con_token()
    if error:
        return error
    user, real = ident
    if not cuentayt.tiene_cuenta(user):
        return jsonify({"error": "primero conecta tu cuenta de YouTube Music"}), 409
    exceso = tope_importaciones()
    if exceso:
        return jsonify({"error": exceso}), 429
    try:   # las credenciales Subsonic ya verificadas permiten crear sus playlists como ese usuario
        if user != porusuario.ADMIN:   # el admin usa la configuracion por defecto de ytm-import
            cuentayt.guardar_navidrome(user, NAVIDROME_HTTP, real, auth_peticion()["s"], auth_peticion()["t"])
    except (OSError, ValueError) as exc:
        return jsonify({"error": str(exc)[:100]}), 500
    return jsonify({"ok": True, "trabajos": [encolar_cuenta(user, "sincronizar", "Tus listas de YouTube Music"),
                                             encolar_cuenta(user, "megusta", "Tus Me gusta de YouTube Music")]})


@app.get("/api/novedades-seguidos")
def novedades_seguidos():
    """Lo que bajo el timer de suscripciones, con el id del disco en Navidrome para que la
    APK lo abra y lo guarde offline."""
    try:
        lista = json.loads(NOVEDADES.read_text()) if NOVEDADES.exists() else []
    except ValueError:
        lista = []
    if not config.has_navidrome_db(NAVIDROME):
        return jsonify([])
    salida = []
    try:
        nav = sqlite3.connect(NAVIDROME, uri=True)
        for n in lista[:40]:
            album_id = None
            for ruta in n.get("rutas") or []:
                rel = os.path.relpath(ruta, str(MUSICA))
                fila = nav.execute("SELECT album_id FROM media_file WHERE path = ? AND missing = 0",
                                   (rel,)).fetchone()
                if fila:
                    album_id = fila[0]
                    break
            if album_id:
                # "al-<id>" es el coverArt de disco que entiende getCoverArt de Navidrome
                salida.append({"album_id": album_id, "cover": f"al-{album_id}", "titulo": n.get("titulo"),
                               "seguido": n.get("seguido"), "t": n.get("t")})
        nav.close()
    except sqlite3.Error as exc:
        return jsonify({"error": str(exc)[:160]}), 500
    return jsonify(salida)


@app.get("/api/suscripciones")
def suscripciones():
    """Artistas y listas que se siguen; ytm-suscripciones.timer baja lo nuevo a diario."""
    try:
        subs = json.loads(SUSCRIPCIONES.read_text()) if SUSCRIPCIONES.exists() else []
    except ValueError:
        subs = []
    return jsonify([{"tipo": s["tipo"], "id": s["id"], "nombre": s["nombre"],
                     "desde": s.get("desde"), "revisado": s.get("revisado")} for s in subs])


@app.post("/api/seguir")
def seguir():
    """{id: channelId de artista o playlistId, todo: bool}. Va por la cola: seguir una lista
    (o un artista con todo=true) baja lo que ya tiene, y eso tarda."""
    datos = request.get_json(force=True, silent=True) or {}
    # id de canal/playlist, o lo que el usuario pegue: un link o el nombre del artista
    ref = (datos.get("id") or datos.get("texto") or "").strip()
    if not ref or len(ref) > 300 or ref.startswith("-") or any(c in ref for c in "\n\r\0"):
        return jsonify({"error": "no valido"}), 400
    return encolar("seguir", ref, datos, ["--todo"] if datos.get("todo") else [])


@app.post("/api/dejar")
def dejar():
    datos = request.get_json(force=True, silent=True) or {}
    ref = (datos.get("id") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", ref):
        return jsonify({"error": "id no valido"}), 400
    proc = subprocess.run(_cmd_tool(YTM_IMPORT, "dejar", ref), capture_output=True, text=True, timeout=60)
    return jsonify({"ok": proc.returncode == 0})


@app.get("/api/cola")
def ver_cola():
    with trabajos_lock:
        return jsonify([{**{k: t[k] for k in
                            ("id", "titulo", "artista", "portada", "modo", "estado", "hechos", "ultima")},
                         "creado": t.get("creado"),
                         "todo": isinstance(t.get("extra"), (list, tuple)) and "--todo" in t["extra"],
                         **cola_importar(t)}
                        for t in trabajos])


@app.get("/api/gustos")
def listar_gustos():
    """Mapa completo de likes/dislikes guardados para sincronizar la UI web con la APK."""
    user, _ = usuario_o_401(escribe=False)
    return jsonify(gustos(user))


_AUTH_SUBSONIC = ("u", "t", "s", "p", "apiKey")


@app.post("/api/buscar-letra")
def api_buscar_letra():
    from contextlib import closing
    import buscar_letra

    user = usuario_verificado()
    if not user:
        return jsonify(error="autenticacion requerida"), 401
    request.max_content_length = 2048
    datos = request.get_json(silent=True)
    texto = datos.get("texto") if isinstance(datos, dict) else None
    if not isinstance(texto, str) or not 4 <= len(texto) <= 120:
        return jsonify(error="texto no válido"), 400
    frase = buscar_letra.palabras(texto)
    if len(frase.replace(" ", "")) < 4:
        return jsonify(error="fragmento demasiado corto"), 400
    if not config.has_navidrome_db(NAVIDROME):
        respuesta = jsonify(temas=[], aviso="Requiere acceso local de solo lectura a navidrome.db.")
        respuesta.headers["Cache-Control"] = "private, no-store"
        return respuesta
    filtro, params = filtro_bibliotecas(porusuario.canon(user))
    try:
        with closing(sqlite3.connect(NAVIDROME, uri=True)) as nav:
            temas = buscar_letra.buscar(nav, filtro, params, frase)
    except sqlite3.Error:
        return jsonify(error="biblioteca no disponible"), 503
    respuesta = jsonify(temas=temas)
    respuesta.headers["Cache-Control"] = "private, no-store"
    return respuesta


@app.get("/api/letra")
def api_letra():
    import letras
    p, err = letras.validar(request.args)
    if err:
        return jsonify({"error": err}), 400
    auth = auth_peticion()
    return jsonify(letras.buscar(p, auth))



# Endpoints Subsonic que aceptan musicFolderId (= id de biblioteca de Navidrome)
_ENDPOINTS_BIBLIOTECA = {"getalbumlist", "getalbumlist2", "getrandomsongs", "getartists", "getindexes",
                         "search2", "search3", "getstarred", "getstarred2", "getsongsbygenre",
                         "getgenres", "getmusicdirectory"}
BIBLIOTECA_COMUN_ID = config.ADMIN_MUSIC_FOLDER_ID


def forzar_biblioteca_comun(endpoint, params):
    """Si MUSIKITA_ADMIN_MUSIC_FOLDER_ID esta definido, fuerza musicFolderId=<id> en las
    consultas de biblioteca del admin (si el cliente no pidio una concreta)."""
    if not BIBLIOTECA_COMUN_ID:
        return params
    nombre = endpoint.rsplit(".", 1)[0].lower()
    if nombre not in _ENDPOINTS_BIBLIOTECA:
        return params
    if any(k == "musicFolderId" for k, _ in params):
        return params
    user = next((v for k, v in params if k == "u"), None)
    if porusuario.canon(user) != porusuario.ADMIN:
        return params
    return params + [("musicFolderId", BIBLIOTECA_COMUN_ID)]


# Un proceso Waitress con varios hilos. Todas las escrituras de playlists
# que atraviesan MusiKita comparten la misma sección crítica.
_playlist_lock = threading.Lock()
_playlist_edits = {"createplaylist", "updateplaylist", "deleteplaylist"}


def _playlist_request(endpoint, **args):
    params = dict(g.web_auth, v="1.16.1", c="MusiquitaWeb", f="json", **args)
    res = requests.get(f"{NAVIDROME_HTTP}/rest/{endpoint}.view", params=params,
                       allow_redirects=False, timeout=8)
    res.raise_for_status()
    result = res.json().get("subsonic-response", {})
    if result.get("status") != "ok":
        raise ValueError("Navidrome rechazó la operación")
    return result


@app.post("/api/web/playlist/guardar")
def guardar_cola():
    """Una petición de formulario a Subsonic, sin concatenar IDs en la URL."""
    request.max_content_length = 2 * 1024 * 1024
    data = request.get_json(silent=True)
    name = data.get("name") if isinstance(data, dict) else None
    ids = data.get("ids") if isinstance(data, dict) else None
    if not (isinstance(name, str) and 0 < len(name.strip()) <= 120 and
            isinstance(ids, list) and 1 <= len(ids) <= 5000 and
            all(isinstance(s, str) and 0 < len(s) <= 256 for s in ids)):
        return jsonify(error="Revisa el nombre y la cola (hasta 5000 temas)"), 400
    form = dict(g.web_auth, v="1.16.1", c="MusiquitaWeb", f="json", name=name.strip(), songId=ids)
    try:
        with _playlist_lock:
            res = requests.post(f"{NAVIDROME_HTTP}/rest/createPlaylist.view", data=form,
                                allow_redirects=False, timeout=30)
            res.raise_for_status()
            if res.json()["subsonic-response"]["status"] != "ok":
                return jsonify(error="El servidor rechazó la playlist"), 502
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return jsonify(error="No se pudo confirmar el guardado. Comprueba tus playlists antes de repetir."), 502
    return jsonify(ok=True)


@app.post("/api/web/playlist/quitar")
def quitar_de_playlist():
    """Comprobar el orden que vio el usuario y quitar varias posiciones en una sola actualización."""
    request.max_content_length = 16384
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="Faltan datos de la playlist"), 400
    ident = data.get("playlistId")
    changes = data.get("changes")
    if not (isinstance(ident, str) and 0 < len(ident) <= 128 and
            isinstance(changes, list) and 1 <= len(changes) <= 50 and
            all(isinstance(item, dict) and type(item.get("index")) is int and
                item["index"] >= 0 and isinstance(item.get("id"), str) for item in changes)):
        return jsonify(error="Selección no válida"), 400
    with _playlist_lock:
        try:
            playlist = _playlist_request("getPlaylist", id=ident)["playlist"]
            ids = [str(track["id"]) for track in playlist.get("entry", [])]
            snapshot = json.dumps(ids, ensure_ascii=False, separators=(",", ":")).encode()
            if (str(playlist["id"]) != ident or playlist.get("songCount", len(ids)) != len(ids)
                    or data.get("fingerprint") != hashlib.sha256(snapshot).hexdigest()
                    or any(item["index"] >= len(ids) or ids[item["index"]] != item["id"] for item in changes)):
                return jsonify(error="La playlist ha cambiado. Vuelve a abrirla y comprueba la selección."), 409
            # Subsonic admite songIndexToRemove repetido. Una sola operación
            # sobre la lista original, también si se repite la misma canción.
            indexes = sorted({item["index"] for item in changes}, reverse=True)
            _playlist_request("updatePlaylist", playlistId=ident, songIndexToRemove=indexes)
        except (requests.RequestException, ValueError, AttributeError, KeyError, TypeError):
            return jsonify(error="No se pudo confirmar el cambio. Vuelve a abrir la playlist."), 502
    return jsonify(ok=True, removed=len(indexes))


@app.post("/api/web/playlist/reordenar")
def reordenar_playlist():
    """Comprueba el orden actual y reescribe la playlist en una sola actualización POST."""
    request.max_content_length = 2 * 1024 * 1024
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="Faltan datos de la playlist"), 400
    ident = data.get("playlistId")
    ids = data.get("ids")
    fp = data.get("fingerprint")
    if not (isinstance(ident, str) and 0 < len(ident) <= 128 and
            isinstance(fp, str) and len(fp) == 64 and
            isinstance(ids, list) and 1 <= len(ids) <= 5000 and
            all(isinstance(s, str) and 0 < len(s) <= 256 for s in ids)):
        return jsonify(error="Orden no válido"), 400
    with _playlist_lock:
        try:
            playlist = _playlist_request("getPlaylist", id=ident)["playlist"]
            current_ids = [str(track["id"]) for track in playlist.get("entry", [])]
            snapshot = json.dumps(current_ids, ensure_ascii=False, separators=(",", ":")).encode()
            if (str(playlist["id"]) != ident or playlist.get("songCount", len(current_ids)) != len(current_ids)
                    or fp != hashlib.sha256(snapshot).hexdigest()
                    or sorted(ids) != sorted(current_ids)):
                return jsonify(error="La playlist ha cambiado. Vuelve a abrirla y prueba de nuevo."), 409
            new_snapshot = json.dumps(ids, ensure_ascii=False, separators=(",", ":")).encode()
            new_fp = hashlib.sha256(new_snapshot).hexdigest()
            if ids == current_ids:
                return jsonify(ok=True, changed=False, fingerprint=new_fp)
            form = dict(
                g.web_auth,
                v="1.16.1",
                c="MusiquitaWeb",
                f="json",
                playlistId=ident,
                songIndexToRemove=list(range(len(current_ids))),
                songIdToAdd=ids,
            )
            res = requests.post(f"{NAVIDROME_HTTP}/rest/updatePlaylist.view", data=form,
                                allow_redirects=False, timeout=30)
            res.raise_for_status()
            if res.json().get("subsonic-response", {}).get("status") != "ok":
                return jsonify(error="El servidor rechazó la reordenación"), 502
        except (requests.RequestException, ValueError, AttributeError, KeyError, TypeError):
            return jsonify(error="No se pudo confirmar la reordenación. Vuelve a abrir la playlist."), 502
    return jsonify(ok=True, changed=True, fingerprint=new_fp)


_scrobble_lock = threading.Lock()
_scrobble_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="scrobble")


def _registrar_scrobble(song_id, user, auth_params):
    """Anota reproducciones en escuchas.db sin depender de journalctl (Docker / OpenSubsonic)."""
    raw_user = (user or "").strip().lower()
    canon_user = porusuario.canon(user)
    if raw_user in config.IGNORE_USERS or canon_user in config.IGNORE_USERS:
        return
    artista = titulo = ""
    if config.has_navidrome_db(NAVIDROME):
        try:
            with closing(sqlite3.connect(NAVIDROME, uri=True, timeout=3)) as nav:
                row = nav.execute("SELECT artist, title FROM media_file WHERE id=?", (song_id,)).fetchone()
                if row:
                    artista, titulo = row[0] or "", row[1] or ""
        except sqlite3.Error:
            pass
    if not titulo and auth_params:
        try:
            q = dict(auth_params, id=song_id, v="1.16.1", c="MusiKitaWeb", f="json")
            sr = requests.get(f"{NAVIDROME_HTTP}/rest/getSong.view", params=q,
                              allow_redirects=False, timeout=4)
            song = sr.json().get("subsonic-response", {}).get("song") or {}
            artista = song.get("artist") or ""
            titulo = song.get("title") or ""
        except (requests.RequestException, ValueError, AttributeError):
            return
    if not titulo:
        return
    ts = int(time.time())
    with _scrobble_lock:
        try:
            with closing(porusuario.abrir_escuchas(ESCUCHAS)) as con:
                con.executescript("""
                    CREATE TABLE IF NOT EXISTS escuchas(
                        ts       INTEGER NOT NULL,
                        usuario  TEXT,
                        artistas TEXT NOT NULL,
                        titulo   TEXT NOT NULL,
                        fuente   TEXT
                    );
                    CREATE INDEX IF NOT EXISTS escuchas_ts ON escuchas(ts);
                    CREATE TABLE IF NOT EXISTS estado(clave TEXT PRIMARY KEY, valor TEXT);
                    CREATE TABLE IF NOT EXISTS generos(artista TEXT PRIMARY KEY, genero TEXT, ts INTEGER);
                """)
                porusuario.asegurar_esquema(con)
                dup = con.execute(
                    "SELECT 1 FROM escuchas WHERE usuario IS ? AND artistas=? AND titulo=?"
                    " AND ts > ? LIMIT 1",
                    (canon_user, artista, titulo, ts - 600),
                ).fetchone()
                if dup:
                    return
                con.execute(
                    "INSERT INTO escuchas(ts, usuario, artistas, titulo, fuente) VALUES(?,?,?,?,?)",
                    (ts, canon_user, artista, titulo, "scrobble"),
                )
                con.commit()
        except sqlite3.Error:
            pass


@app.route("/rest/<path:endpoint>", methods=["GET", "POST"])
def proxy_subsonic(endpoint):
    """Proxy transparente al servidor OpenSubsonic/Navidrome para evitar CORS y unificar puerto."""
    # Solo métodos Subsonic: con «..» se llegaría a la API de administración de Navidrome.
    if not re.fullmatch(r"[A-Za-z0-9]{1,64}(\.view)?", endpoint):
        return jsonify(error="No existe"), 404
    if _via_proxy() and "web_auth" not in g:
        if (request.content_length or 0) > 2 * 1024 * 1024:
            return jsonify(error="Petición demasiado grande"), 413
        request.get_data()        # se guarda: hace falta entera para reenviarla
        auth = {k: request.values[k] for k in _AUTH_KEYS if request.values.get(k)}
        # Si no valen, Navidrome contesta con su propio error; aquí solo se cuentan los fallos.
        if auth and web_session.check_credentials(auth, lambda a: ping_navidrome(a)) == 429:
            return jsonify(error="Demasiados intentos, espera un minuto"), 429, {"Retry-After": "60"}
    url = f"{NAVIDROME_HTTP}/rest/{endpoint}"
    fwd_headers = cabeceras_cliente()
    if "Range" in request.headers:
        fwd_headers["Range"] = request.headers["Range"]
    if "Content-Type" in request.headers:
        fwd_headers["Content-Type"] = request.headers["Content-Type"]
    es_stream = endpoint.startswith("stream") or endpoint.startswith("download")
    params = list(request.args.items(multi=True))
    if "web_auth" in g:
        if "songIndexToRemove" in request.args:
            return jsonify(error="Usa la retirada verificada de la playlist"), 400
        params = [(k, v) for k, v in params if k != "mk"] + list(g.web_auth.items())
    params = forzar_biblioteca_comun(endpoint, params)
    edit = endpoint.split(".", 1)[0].lower() in _playlist_edits
    try:
        with _playlist_lock if edit else nullcontext():
            r = requests.request(
                method=request.method,
                url=url,
                params=params,
                data=request.get_data() if request.method == "POST" else None,
                headers=fwd_headers,
                stream=es_stream,
                allow_redirects=False,
                timeout=30,
            )
    except requests.RequestException:
        return jsonify({"error": "Navidrome no responde"}), 502

    if (endpoint.split(".", 1)[0].lower() == "scrobble" and r.status_code == 200
            and request.args.get("submission", "true").lower() != "false"):
        song_id = (request.args.get("id") or "").strip()
        scrobble_ok = False
        if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", song_id):
            ctype = (r.headers.get("content-type") or "").lower()
            if "json" in ctype:
                try:
                    scrobble_ok = r.json().get("subsonic-response", {}).get("status") == "ok"
                except (ValueError, AttributeError):
                    scrobble_ok = False
            else:
                body = r.text if isinstance(r.text, str) else ""
                scrobble_ok = 'status="ok"' in body or "status='ok'" in body
        if scrobble_ok:
            auth_map = dict(g.web_auth) if "web_auth" in g else {
                k: v for k, v in params if k in _AUTH_KEYS
            }
            scrobble_user = auth_map.get("u", "")
            if scrobble_user:
                _scrobble_pool.submit(_registrar_scrobble, song_id, scrobble_user, auth_map)

    pasar = ("content-type", "content-length", "content-range", "accept-ranges", "cache-control")
    resp_headers = {k: v for k, v in r.headers.items() if k.lower() in pasar}
    if es_stream:
        resp = Response(stream_with_context(fluir(r)),
                        status=r.status_code, headers=resp_headers)
        resp.call_on_close(r.close)
        return resp
    return Response(r.content, status=r.status_code, headers=resp_headers)


@app.get("/")
def ui_index():
    return send_from_directory(STATIC_DIR, "index.html")


@app.get("/favicon.ico")
def ui_favicon():
    return send_from_directory(STATIC_DIR, "favicon.ico", mimetype="image/x-icon")


@app.get("/manifest.webmanifest")
def ui_manifest():
    return send_from_directory(STATIC_DIR, "manifest.webmanifest",
                               mimetype="application/manifest+json")


@app.get("/sw.js")
def ui_sw():
    return send_from_directory(STATIC_DIR, "sw.js",
                               mimetype="application/javascript")


# --- Musiquita Connect: sincronizacion de reproduccion entre dispositivos (2026-12-07) ---
# Polling corto (sin SSE: waitress tiene 12 hilos). Estado por usuario en memoria con Lock y
# volcado a SYNC_DIR/<usuario>.json. Dispositivos y comandos solo en memoria.
SYNC_DIR = Path(os.environ.get("YTM_SYNC_DIR") or (config.STATE_DIR / "sync"))
SYNC_VIVO = 15            # s: un dispositivo sin latido mas tiempo ya no cuenta
SYNC_CADA_MAX = 60        # s: mayor espera entre latidos que puede declarar un movil para ahorrar bateria
SYNC_OLVIDO = 600         # s: pasado esto se borra el dispositivo y sus comandos
SYNC_MAX_COLA = 500
SYNC_MAX_CMDS = 50
SYNC_VOLCADO = 10         # s: como mucho un volcado a disco cada tanto (salvo pausa/cambio de tema)
SYNC_MAX_BODY = 256 * 1024
SYNC_AUTH_TTL = 60        # s: cache de credenciales ya verificadas (los latidos van cada 2 s)
SYNC_DEV_RE = re.compile(r"[A-Za-z0-9_-]{8,64}")
SYNC_ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
SYNC_ACCIONES = {"play", "pause", "toggle", "next", "prev", "seek", "volumen",
                 "encolar", "siguiente", "saltar"}

_sync = {}                # usuario -> registro
_sync_lock = threading.Lock()
_sync_auth = {}           # (u,t,s,p,apiKey) -> (usuario, caduca)


def _sync_registro(user):
    """Registro en memoria del usuario; la primera vez carga lo volcado a disco."""
    reg = _sync.get(user)
    if reg is None:
        reg = {"v": 0, "estado": None, "activo": None, "disp": {}, "cmds": {}, "seq": 0,
               "sucio": False, "volcado": 0.0}
        try:
            datos = json.loads((SYNC_DIR / f"{user}.json").read_text())
            if isinstance(datos, dict) and isinstance(datos.get("estado"), dict):
                reg["estado"] = datos["estado"]
                reg["v"] = int(datos.get("v") or 0)
        except (OSError, ValueError, TypeError):
            pass
        _sync[user] = reg
    return reg


def _sync_volcar(user, reg, forzar=False):
    """Escritura atomica 0600. Llamar con _sync_lock cogido."""
    ahora = time.time()
    if not reg["sucio"] or (not forzar and ahora - reg["volcado"] < SYNC_VOLCADO):
        return
    try:
        SYNC_DIR.mkdir(parents=True, exist_ok=True)
        tmp = SYNC_DIR / f".{user}.json.{os.getpid()}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"v": reg["v"], "estado": reg["estado"]}, f)
        os.replace(tmp, SYNC_DIR / f"{user}.json")
        reg["sucio"] = False
        reg["volcado"] = ahora
    except OSError:
        pass


def _sync_limpiar(reg, ahora):
    for dev in [d for d, i in reg["disp"].items() if ahora - i["visto"] > SYNC_OLVIDO]:
        reg["disp"].pop(dev, None)
        reg["cmds"].pop(dev, None)


def _sync_vivo(reg, dev, ahora):
    """Vivo mientras no falte al latido que el mismo anuncio (`cada`), con SYNC_VIVO de margen."""
    info = reg["disp"].get(dev)
    return bool(info) and ahora - info["visto"] <= SYNC_VIVO + info.get("cada", 0)


def _sync_activo(reg, ahora):
    return reg["activo"] if reg["activo"] and _sync_vivo(reg, reg["activo"], ahora) else None


# Ajustes que comparten la app y la web. Se guardan por cuenta y manda el último cambio.
AJUSTES_VALIDOS = {
    "estilo": ("original", "material", "crystal", "amoled", "nordic", "hifi", "neon", "minimal"),
    "modo": ("system", "light", "dark"),
    "caratula": ("estilo", "clasica", "completa", "vinilo", "casete", "cd", "polaroid"),
    "radioAuto": (True, False),
    "radioLargo": (0, 25, 50, 100),
    "radioGuardar": ("manual", "auto"),
    "mezclaLargo": (20, 30, 50, 100),
    "colas": (0, 12, 30, 50),
    "alTerminar": ("preguntar", "seguir", "nada"),
}


def _ajustes_limpios(crudo):
    """Solo claves y valores conocidos (True no vale por 1, ni 0 por False)."""
    if not isinstance(crudo, dict):
        return {}
    return {k: v for k, v in crudo.items()
            if any(type(v) is type(x) and v == x for x in AJUSTES_VALIDOS.get(k, ()))}


def _ajustes_registro(user, reg):
    if reg.get("ajustes") is None:
        datos = {}
        try:
            datos = json.loads((SYNC_DIR / "ajustes" / f"{user}.json").read_text())
        except FileNotFoundError:
            pass
        except ValueError:
            app.logger.warning("Ajustes ilegibles de %s: se empieza de cero", user)
        v = datos.get("v") if isinstance(datos, dict) else 0
        reg["ajustes"] = {"v": v if isinstance(v, int) else 0,
                          "valores": _ajustes_limpios(datos.get("valores") if isinstance(datos, dict) else None)}
    return reg["ajustes"]


def _ajustes_version(user, reg):
    try:
        return _ajustes_registro(user, reg)["v"]
    except OSError:
        return 0


def _ajustes_volcar(user, ajustes):
    carpeta = SYNC_DIR / "ajustes"
    carpeta.mkdir(parents=True, exist_ok=True)
    tmp = carpeta / f".{user}.json.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(ajustes, f)
    os.replace(tmp, carpeta / f"{user}.json")


def _sync_respuesta(reg, ahora, comandos=None, breve_para=None):
    """`breve_para`: dispositivo que no quiere de vuelta la cola que el mismo mando."""
    activo = _sync_activo(reg, ahora)
    disp = [{"dev": d, "nombre": i["nombre"], "tipo": i["tipo"], "activo": d == activo,
             "visto_hace": round(ahora - i["visto"], 1)}
            for d, i in reg["disp"].items() if _sync_vivo(reg, d, ahora)]
    disp.sort(key=lambda x: (not x["activo"], x["nombre"].lower(), x["dev"]))
    estado = reg["estado"]
    if breve_para and estado and estado.get("dev") == breve_para:
        estado = {k: v for k, v in estado.items() if k != "cola"}
        estado["colaN"] = len(reg["estado"].get("cola") or [])
    return {"v": reg["v"], "activo": activo, "estado": estado, "dispositivos": disp,
            "comandos": comandos or [], "ahora": ahora, "cadaMax": SYNC_CADA_MAX}


def _sync_encolar(reg, dev, accion, args):
    """Encola un comando para dev. False si ya tiene demasiados pendientes."""
    cola = reg["cmds"].setdefault(dev, [])
    if accion == "soltar" and any(c["accion"] == "soltar" for c in cola):
        return True
    if len(cola) >= SYNC_MAX_CMDS:
        return False
    reg["seq"] += 1
    cola.append({"id": reg["seq"], "accion": accion, "args": args})
    return True


def _sync_num(valor, minimo, maximo, defecto=None):
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return defecto
    valor = float(valor)
    if valor != valor or valor in (float("inf"), float("-inf")):
        return defecto
    return max(minimo, min(maximo, valor))


def _sync_texto(valor, largo):
    return valor.strip()[:largo] if isinstance(valor, str) else ""


def _sync_estado(crudo):
    """Estado validado y normalizado (sin ts). None si no es valido. La clave `cola` solo
    aparece si el cliente la mando (si no, se conserva la anterior)."""
    if not isinstance(crudo, dict):
        return None
    song = crudo.get("songId")
    if song is not None and not (isinstance(song, str) and SYNC_ID_RE.fullmatch(song)):
        return None
    est = {"songId": song,
           "titulo": _sync_texto(crudo.get("titulo"), 200),
           "artista": _sync_texto(crudo.get("artista"), 200),
           "album": _sync_texto(crudo.get("album"), 200),
           "coverArt": _sync_texto(crudo.get("coverArt"), 120),
           "duracion": _sync_num(crudo.get("duracion"), 0, 86400 * 2, 0.0),
           "posicion": _sync_num(crudo.get("posicion"), 0, 86400 * 2, 0.0),
           "pausado": bool(crudo.get("pausado")),
           "volumen": _sync_num(crudo.get("volumen"), 0, 1, 1.0)}
    if "cola" in crudo:
        cola = crudo["cola"]
        if (not isinstance(cola, list) or len(cola) > SYNC_MAX_COLA
                or not all(isinstance(x, str) and SYNC_ID_RE.fullmatch(x) for x in cola)):
            return None
        est["cola"] = cola
    indice = crudo.get("indice", 0)
    if isinstance(indice, bool) or not isinstance(indice, int) or indice < -1 or indice > SYNC_MAX_COLA:
        return None
    est["indice"] = indice
    return est


def _sync_args(accion, args):
    """Argumentos validados de un comando, o None si no valen."""
    if args is None:
        args = {}
    if not isinstance(args, dict):
        return None
    if accion == "seek":
        pos = _sync_num(args.get("posicion"), 0, 86400 * 2)
        return None if pos is None else {"posicion": pos}
    if accion == "volumen":
        val = _sync_num(args.get("valor"), 0, 1)
        return None if val is None else {"valor": val}
    if accion in ("encolar", "siguiente"):
        ids = args.get("ids")
        if (not isinstance(ids, list) or not 1 <= len(ids) <= 100
                or not all(isinstance(x, str) and SYNC_ID_RE.fullmatch(x) for x in ids)):
            return None
        return {"ids": ids}
    if accion == "saltar":
        i = args.get("indice")
        if isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < SYNC_MAX_COLA:
            return None
        return {"indice": i}
    return {}


def usuario_sync():
    """(usuario, error). Los endpoints de sync exigen un usuario Subsonic verificado: sin
    credenciales NO se cae a admin (el estado es personal). Cache corta de verificaciones."""
    auth = auth_peticion()
    claves = tuple(auth.get(k, "") for k in _AUTH_KEYS)
    if not any(claves):
        return None, (jsonify({"error": "usuario no valido"}), 401)
    ahora = time.time()
    hit = _sync_auth.get(claves)
    if hit and hit[1] > ahora:
        return hit[0], None
    user = usuario_verificado()
    canon = porusuario.canon(user) if user else None
    if not canon or not porusuario.USUARIO_RE.fullmatch(canon):
        return None, (jsonify({"error": "usuario no valido"}), 401)
    if len(_sync_auth) > 256:
        _sync_auth.clear()
    _sync_auth[claves] = (canon, ahora + SYNC_AUTH_TTL)
    return canon, None


def _sync_cuerpo():
    """Cuerpo JSON (dict) o (None, respuesta de error)."""
    if (request.content_length or 0) > SYNC_MAX_BODY:
        return None, (jsonify({"error": "peticion demasiado grande"}), 413)
    crudo = request.stream.read(SYNC_MAX_BODY + 1)
    if len(crudo) > SYNC_MAX_BODY:
        return None, (jsonify({"error": "peticion demasiado grande"}), 413)
    try:
        datos = json.loads(crudo or b"null")
    except ValueError:
        datos = None
    if not isinstance(datos, dict):
        return None, (jsonify({"error": "cuerpo no valido"}), 400)
    return datos, None


@app.get("/api/sync/estado")
def sync_estado():
    user, err = usuario_sync()
    if err:
        return err
    with _sync_lock:
        reg = _sync_registro(user)
        return jsonify({**_sync_respuesta(reg, time.time()), "ajustes": _ajustes_version(user, reg)})


@app.route("/api/sync/ajustes", methods=["GET", "POST"])
def sync_ajustes():
    """GET: los ajustes de la cuenta. POST {cambios, iniciales}: `cambios` manda siempre;
    `iniciales` (lo que ya tenía un aparato al estrenarse) solo rellena lo que falte."""
    user, err = usuario_sync()
    if err:
        return err
    datos = {}
    if request.method == "POST":
        datos, err = _sync_cuerpo()
        if err:
            return err
    with _sync_lock:
        try:
            reg = _sync_registro(user)
            actual = _ajustes_registro(user, reg)
            valores = {**_ajustes_limpios(datos.get("iniciales")), **actual["valores"],
                       **_ajustes_limpios(datos.get("cambios"))}
            if valores != actual["valores"]:
                nuevo = {"v": actual["v"] + 1, "valores": valores}
                _ajustes_volcar(user, nuevo)
                reg["ajustes"] = actual = nuevo
        except OSError:
            return jsonify({"error": "no se pudieron guardar los ajustes"}), 503
        return jsonify(actual)


@app.post("/api/sync/latido")
def sync_latido():
    user, err = usuario_sync()
    if err:
        return err
    datos, err = _sync_cuerpo()
    if err:
        return err
    dev = datos.get("dev")
    if not isinstance(dev, str) or not SYNC_DEV_RE.fullmatch(dev):
        return jsonify({"error": "dispositivo no valido"}), 400
    tipo = datos.get("tipo")
    if tipo not in ("web", "apk"):
        return jsonify({"error": "tipo no valido"}), 400
    nombre = _sync_texto(datos.get("nombre"), 40) or ("Navegador" if tipo == "web" else "Móvil")
    activo = datos.get("activo") is True
    cada = _sync_num(datos.get("cada"), 0, SYNC_CADA_MAX, 0)
    estado = None
    if activo and datos.get("estado") is not None:
        estado = _sync_estado(datos["estado"])
        if estado is None:
            return jsonify({"error": "estado no valido"}), 400
    ahora = time.time()
    with _sync_lock:
        reg = _sync_registro(user)
        _sync_limpiar(reg, ahora)
        reg["disp"][dev] = {"nombre": nombre, "tipo": tipo, "visto": ahora, "cada": cada}
        pendientes = reg["cmds"].get(dev, [])
        desplazado = any(c["accion"] == "soltar" for c in pendientes)
        actual = _sync_activo(reg, ahora)
        # Quien acaba de ser desplazado no reclama el sitio con un latido atrasado, y un
        # dispositivo en pausa no le quita el sitio a otro que esta vivo y activo.
        if estado is not None and (desplazado or (actual not in (None, dev) and estado["pausado"])):
            estado = None
        if estado is not None:
            previo = reg["estado"] or {}
            if "cola" not in estado:
                # sin cola nueva se conserva la anterior, pero solo si era de este mismo dispositivo
                estado["cola"] = list(previo.get("cola") or []) if previo.get("dev") == dev else []
            if estado["indice"] >= len(estado["cola"]):
                estado["indice"] = max(0, len(estado["cola"]) - 1) if estado["cola"] else -1
            cambio_importante = (previo.get("songId") != estado["songId"]
                                 or previo.get("pausado") != estado["pausado"]
                                 or previo.get("dev") != dev)
            estado.update(ts=ahora, dev=dev, nombre=nombre)
            if actual not in (None, dev):
                _sync_encolar(reg, actual, "soltar", {})
            if reg["activo"] != dev or cambio_importante or previo.get("cola") != estado["cola"]:
                reg["v"] += 1
            reg["activo"] = dev
            reg["estado"] = estado
            reg["sucio"] = True
            _sync_volcar(user, reg, forzar=cambio_importante)
        comandos = reg["cmds"].pop(dev, [])
        breve = dev if datos.get("breve") is True else None
        return jsonify({**_sync_respuesta(reg, ahora, comandos, breve), "ajustes": _ajustes_version(user, reg)})


@app.post("/api/sync/comando")
def sync_comando():
    user, err = usuario_sync()
    if err:
        return err
    datos, err = _sync_cuerpo()
    if err:
        return err
    hacia = datos.get("hacia")
    accion = datos.get("accion")
    if not isinstance(hacia, str) or not SYNC_DEV_RE.fullmatch(hacia):
        return jsonify({"error": "dispositivo no valido"}), 400
    if accion not in SYNC_ACCIONES:
        return jsonify({"error": "accion no valida"}), 400
    args = _sync_args(accion, datos.get("args"))
    if args is None:
        return jsonify({"error": "argumentos no validos"}), 400
    ahora = time.time()
    with _sync_lock:
        reg = _sync_registro(user)
        if not _sync_vivo(reg, hacia, ahora):
            return jsonify({"error": "dispositivo no disponible"}), 409
        if not _sync_encolar(reg, hacia, accion, args):
            return jsonify({"error": "demasiados comandos pendientes"}), 429
    return jsonify({"ok": True})


@app.post("/api/sync/transferir")
def sync_transferir():
    user, err = usuario_sync()
    if err:
        return err
    datos, err = _sync_cuerpo()
    if err:
        return err
    hacia = datos.get("hacia")
    if not isinstance(hacia, str) or not SYNC_DEV_RE.fullmatch(hacia):
        return jsonify({"error": "dispositivo no valido"}), 400
    ahora = time.time()
    with _sync_lock:
        reg = _sync_registro(user)
        if not _sync_vivo(reg, hacia, ahora):
            return jsonify({"error": "dispositivo no disponible"}), 409
        previo = reg["estado"]
        if not previo or not previo.get("songId"):
            return jsonify({"error": "nada que transferir"}), 409
        actual = _sync_activo(reg, ahora)
        if actual == hacia:
            return jsonify({"ok": True, "sin_cambios": True})
        snap = dict(previo)
        if not snap.get("pausado") and actual:
            snap["posicion"] = min(float(snap.get("posicion") or 0) + max(0.0, ahora - float(snap.get("ts") or ahora)),
                                   float(snap.get("duracion") or 0) or 86400 * 2)
        snap["ts"] = ahora
        if not _sync_encolar(reg, hacia, "tomar", {"estado": snap}):
            return jsonify({"error": "demasiados comandos pendientes"}), 429
        if actual:
            _sync_encolar(reg, actual, "soltar", {})
        info = reg["disp"].get(hacia) or {}
        snap["dev"], snap["nombre"] = hacia, info.get("nombre", "")
        reg["estado"] = snap
        reg["activo"] = hacia
        reg["v"] += 1
        reg["sucio"] = True
        _sync_volcar(user, reg, forzar=True)
        return jsonify({"ok": True, "estado": snap})



MAX_RECONOCER_BYTES = 15 * 1024 * 1024
_RECONOCER_EXTS = {".m4a", ".mp4", ".aac", ".wav", ".ogg", ".webm", ".mp3"}


async def _shazam_reconocer(ruta: str) -> dict:
    import asyncio
    from shazamio import Shazam
    return await asyncio.wait_for(Shazam().recognize(ruta), timeout=15)


def reconocer_audio(datos: bytes, ext: str = ".m4a") -> dict:
    import asyncio
    import tempfile
    sufijo = ext.lower() if ext.lower() in _RECONOCER_EXTS else ".m4a"
    fd, ruta = tempfile.mkstemp(suffix=sufijo)
    try:
        with os.fdopen(fd, "wb") as tmp:
            tmp.write(datos)
        return asyncio.run(_shazam_reconocer(ruta))
    finally:
        try:
            Path(ruta).unlink()
        except OSError:
            pass


@app.post("/api/reconocer")
def api_reconocer():
    if request.content_length and request.content_length > MAX_RECONOCER_BYTES + 65536:
        return jsonify({"error": "audio demasiado grande (max 15 MB)"}), 413
    fichero = request.files.get("audio")
    if fichero is None:
        return jsonify({"error": "falta el fichero audio"}), 400
    datos = fichero.read(MAX_RECONOCER_BYTES + 1)
    if not datos:
        return jsonify({"error": "audio vacio"}), 400
    if len(datos) > MAX_RECONOCER_BYTES:
        return jsonify({"error": "audio demasiado grande (max 15 MB)"}), 413
    ext = Path(fichero.filename or "").suffix or ".m4a"
    try:
        res = reconocer_audio(datos, ext)
    except TimeoutError:
        return jsonify({"error": "tiempo de espera agotado"}), 504
    except Exception:
        app.logger.exception("error en /api/reconocer")
        return jsonify({"error": "no se pudo analizar el audio"}), 502
    track = (res or {}).get("track") if isinstance(res, dict) else None
    if not isinstance(track, dict) or not track.get("title"):
        return jsonify({"encontrado": False})
    titulo = str(track.get("title") or "").strip()
    artista = str(track.get("subtitle") or "").strip()
    imgs = track.get("images") if isinstance(track.get("images"), dict) else {}
    portada_shazam = str(imgs.get("coverarthq") or imgs.get("coverart") or "")
    video_id, ya_esta, album, duracion, portada_yt = "", False, "", "", ""
    try:
        ya = ids_descargados()
        user = usuario_ligero()
        consulta = f"{artista} {titulo}".strip()
        temas, _ = pagina_temas(consulta, 0, ya, user)
        if temas:
            t0 = temas[0]
            video_id = t0.get("id") or ""
            ya_esta = bool(t0.get("ya"))
            album = t0.get("album") or ""
            duracion = t0.get("duracion") or ""
            portada_yt = t0.get("portada") or ""
    except Exception:
        pass
    return jsonify({
        "encontrado": True,
        "titulo": titulo,
        "artista": artista,
        "album": album,
        "portada": portada_yt or portada_shazam,
        "duracion": duracion,
        "id": video_id,
        "ya": ya_esta,
    })

catalogo.register(
    app, lambda: NAVIDROME, lambda: escuchas_db(), filtro_bibliotecas,
    lambda user: gustos(user), subsonic_url=lambda: NAVIDROME_HTTP,
    app_auth=lambda: auth_peticion() if usuario_verificado() else None,
)
fiesta.register(app)

# Se busca al llamar: usuario_verificado es el de la petición en curso.
actualizar.registrar(app, lambda: usuario_verificado())


if __name__ == "__main__":
    from waitress import serve
    # /api/ver, /api/oir y /rest/stream retienen un hilo mientras transmiten
    serve(app, listen=config.LISTEN_ADDR, threads=config.WAITRESS_THREADS)
