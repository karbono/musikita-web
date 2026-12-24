"""Aviso de versiones nuevas del repositorio y petición de actualizar.

La web nunca se actualiza a sí misma ni toca Docker: solo compara sus ficheros con los del
repositorio y, si el anfitrión tiene instalado deploy/actualizador.sh, le deja un aviso en
STATE_DIR. El contenido de ese aviso no se usa: el anfitrión siempre instala la rama oficial.
"""
import hashlib
import io
import json
import os
import re
import tarfile
import tempfile
import threading
import time
from pathlib import Path
from xml.etree import ElementTree

import requests
from flask import abort, jsonify, request, send_from_directory

import config
import porusuario

RAIZ = Path(__file__).resolve().parent
REPO = config.env("MUSIKITA_UPDATE_REPO", default="karbono/musikita-web").strip()
ACTIVO = config.env("MUSIKITA_UPDATE_CHECK", default="1").strip() != "0" and bool(
    re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", REPO))
CADA = 12 * 3600            # comprobación automática
REINTENTO = 15 * 60         # tras un fallo de red
MANUAL = 60                 # «Buscar ahora» repetido
MAX_VERSIONES = 8           # descargas para averiguar cuál es la instalada; solo la primera vez
MAX_BYTES = 60_000_000
PLAZO = 40                  # segundos para la comprobación entera
CADUCA = 20 * 60            # una instalación que no termina deja de contar como en curso
# Lo que forma la aplicación; documentación, tests y CI no son una versión nueva.
PROPIOS = re.compile(r"(?:[^/]+\.py|requirements\.txt|static/.+|bin/.+)")

ESTADO = config.STATE_DIR / "actualizacion.json"
PEDIDO = config.STATE_DIR / "actualizador.pedido"
LISTO = config.STATE_DIR / "actualizador.listo"
RESULTADO = config.STATE_DIR / "actualizador.json"
# La app de Android busca aquí su versión nueva: version.json y musikita.apk. Vacío = no ofrece ninguna.
APP = config.STATE_DIR / "app"

_cerrojo = threading.Lock()


def _leer(ruta):
    try:
        with open(ruta, "rb") as f:
            datos = json.loads(f.read(200_000))
        return datos if isinstance(datos, dict) else {}
    except (OSError, ValueError):
        return {}


def _guardar(ruta, datos):
    fd, tmp = tempfile.mkstemp(dir=ruta.parent, prefix=ruta.name + ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False)
        os.replace(tmp, ruta)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def blob(datos):
    """Identificador con el que git guarda un fichero: permite comparar sin tener .git."""
    return hashlib.sha1(b"blob %d\0" % len(datos) + datos, usedforsecurity=False).hexdigest()


def _blob_local(nombre):
    ruta = (RAIZ / nombre).resolve()
    if RAIZ not in ruta.parents:
        return None
    try:
        return blob(ruta.read_bytes())
    except OSError:
        return None


def huella():
    """Cambia al instalar otra versión, para no seguir avisando de lo que ya está puesto."""
    total = hashlib.sha256()
    for ruta in sorted([*RAIZ.glob("*.py"), RAIZ / "requirements.txt",
                        *(RAIZ / "static").glob("*.js"), *(RAIZ / "static").glob("*.css"),
                        *(RAIZ / "static").glob("*.html"), *(RAIZ / "bin").glob("ytm-*")]):
        try:
            total.update(ruta.name.encode() + b"\0" + ruta.read_bytes())
        except OSError:
            pass
    return total.hexdigest()


def _bajar(url, limite):
    """Descarga con tope de tamaño y de tiempo total."""
    datos = bytearray()
    with requests.get(url, timeout=8, stream=True, headers={"User-Agent": "musikita-web"}) as res:
        res.raise_for_status()
        for trozo in res.iter_content(65536):
            datos += trozo
            if len(datos) > MAX_BYTES or time.monotonic() > limite:
                raise requests.Timeout("descarga demasiado larga")
    return bytes(datos)


# La API de GitHub solo admite 60 consultas por hora y por IP, que se reparten todos los
# programas de la casa. El canal Atom y los paquetes del código no gastan ese cupo.
def _commits(limite):
    """Últimos commits de la rama principal, del más nuevo al más antiguo."""
    ns = {"a": "http://www.w3.org/2005/Atom"}
    raiz = ElementTree.fromstring(_bajar(f"https://github.com/{REPO}/commits.atom", limite))
    salida = []
    for e in raiz.findall("a:entry", ns):
        sha = (e.findtext("a:id", "", ns)).rsplit("/", 1)[-1]
        if re.fullmatch(r"[0-9a-f]{40}", sha):
            salida.append({"sha": sha, "titulo": " ".join(e.findtext("a:title", "", ns).split())[:140],
                           "fecha": e.findtext("a:updated", "", ns)[:10]})
    if not salida:
        raise ValueError("canal vacío")
    # El canal tarda unos minutos en listar lo recién subido; las referencias de git, no.
    refs = _bajar(f"https://github.com/{REPO}.git/info/refs?service=git-upload-pack", limite)
    cabeza = re.search(rb"([0-9a-f]{40}) HEAD\0", refs)
    cabeza = cabeza.group(1).decode() if cabeza else salida[0]["sha"]
    if cabeza not in [c["sha"] for c in salida]:
        salida.insert(0, {"sha": cabeza, "titulo": "Cambios recién publicados", "fecha": time.strftime("%Y-%m-%d")})
    return salida


def _contenido(sha, limite):
    """{ruta: identificador} de esa versión. Se lee en memoria: nada se extrae al disco."""
    paquete = _bajar(f"https://codeload.github.com/{REPO}/tar.gz/{sha}", limite)
    ficheros = {}
    with tarfile.open(fileobj=io.BytesIO(paquete), mode="r:gz") as tar:
        for m in tar:
            ruta = m.name.partition("/")[2]
            if m.isfile() and m.size <= MAX_BYTES and PROPIOS.fullmatch(ruta):
                ficheros[ruta] = blob(tar.extractfile(m).read())
    return ficheros


def comparar(conocido=""):
    """(estado, cambios, instalado). Busca qué versión coincide con los ficheros instalados.

    `conocido` es la que se reconoció la última vez, si los ficheros no han cambiado."""
    limite = time.monotonic() + PLAZO
    commits = _commits(limite)
    resumen = lambda lista: [{"id": c["sha"][:7], "titulo": c["titulo"], "fecha": c["fecha"]} for c in lista]
    shas = [c["sha"] for c in commits]
    if conocido == shas[0]:
        return "al_dia", [], conocido
    for i, sha in enumerate(shas[:MAX_VERSIONES]):
        if sha != conocido:
            remoto = _contenido(sha, limite)
            if not remoto or any(_blob_local(ruta) != h for ruta, h in remoto.items()):
                if conocido:        # si ya no sale en el canal, le faltan todos los que hay
                    hasta = shas.index(conocido) if conocido in shas else len(shas)
                    return "nueva", resumen(commits[:hasta]), conocido
                continue
        return ("nueva" if i else "al_dia"), resumen(commits[:i]), sha
    # Muy antigua o con cambios propios: no se sabe qué falta, solo que no es la publicada.
    return "distinta", resumen(commits[:5]), ""


def comprobar(forzar=False):
    datos = _leer(ESTADO)
    if not ACTIVO:
        return {"estado": "desactivada"}
    actual = huella()
    edad = time.time() - float(datos.get("intento") or 0)
    vigente = datos.get("huella") == actual and datos.get("repo") == REPO
    espera = MANUAL if forzar else REINTENTO if datos.get("fallo") or datos.get("estado") == "distinta" else CADA
    if vigente and 0 <= edad < espera:
        return datos
    if not _cerrojo.acquire(blocking=False):
        return datos if vigente else {"estado": "comprobando"}
    try:
        ahora = int(time.time())
        try:
            estado, cambios, instalado = comparar(str(datos.get("instalado") or "") if vigente else "")
            nuevo = {"estado": estado, "cambios": cambios, "instalado": instalado,
                     "comprobado": ahora, "fallo": False}
        except (requests.RequestException, ValueError, ElementTree.ParseError, tarfile.TarError, EOFError, OSError):
            nuevo = {**(datos if vigente else {"estado": "sin_datos", "cambios": []}), "fallo": True}
        nuevo.update(huella=actual, repo=REPO, intento=ahora)
        try:
            _guardar(ESTADO, nuevo)
        except OSError:
            pass
        return nuevo
    finally:
        _cerrojo.release()


def en_docker():
    return Path("/.dockerenv").exists() or Path("/run/.containerenv").exists()


def respuesta(datos):
    ultimo = _leer(RESULTADO)
    reciente = time.time() - float(ultimo.get("cuando") or 0) < CADUCA
    try:
        pedido = time.time() - PEDIDO.lstat().st_mtime < CADUCA
    except OSError:
        pedido = False
    return {
        "visible": True,
        "estado": datos.get("estado", "sin_datos"),
        "cambios": datos.get("cambios", []),
        "comprobado": datos.get("comprobado", 0),
        "fallo": bool(datos.get("fallo")),
        "automatica": LISTO.exists(),
        "instalando": pedido or (reciente and ultimo.get("estado") == "en_curso"),
        "error": str(ultimo.get("detalle", ""))[:300] if reciente and ultimo.get("estado") == "error" else "",
        "orden": "git pull --ff-only && docker compose up -d --build" if en_docker() else "./install.sh --update",
        "url": f"https://github.com/{REPO}/commits",
    }


def registrar(app, usuario_verificado):
    def es_admin():
        user = usuario_verificado()
        return bool(user) and porusuario.canon(user) == porusuario.ADMIN

    @app.get("/api/actualizacion")
    def api_actualizacion():
        if not es_admin():
            return jsonify(visible=False)
        return jsonify(respuesta(comprobar(request.args.get("ahora") == "1")))

    @app.post("/api/actualizacion")
    def api_actualizar():
        if not es_admin():
            return jsonify(error="Solo el administrador puede actualizar"), 403
        if not ACTIVO or not LISTO.exists():
            return jsonify(error="Esta instalación se actualiza a mano"), 409
        datos = respuesta(comprobar())
        if datos["estado"] not in ("nueva", "distinta"):
            return jsonify(error="No hay ninguna versión nueva"), 409
        if not datos["instalando"]:
            RESULTADO.unlink(missing_ok=True)
            _guardar(PEDIDO, {"cuando": int(time.time())})
        return jsonify(ok=True), 202

    @app.get("/api/app/<nombre>")
    def api_app(nombre):
        if nombre not in ("version.json", "musikita.apk"):
            abort(404)
        r = send_from_directory(APP, nombre, conditional=True, mimetype=None if nombre.endswith("json")
                                else "application/vnd.android.package-archive")
        r.headers["Cache-Control"] = "no-cache"
        return r
