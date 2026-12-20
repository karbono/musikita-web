"""Búsqueda local sobre letras incrustadas. Nunca se devuelve el texto de la letra."""
import json
import re
import unicodedata
import hashlib
import threading

# Presupuesto del texto normalizado. Al llenarse se siguen comprobando las
# canciones restantes, sin expulsar todo el índice en cada búsqueda.
_MAX_BYTES = 16 * 1024 * 1024
_indice = {}
_ocupado = 0
_lock = threading.Lock()


def palabras(texto):
    plano = unicodedata.normalize("NFKD", texto.casefold())
    return " ".join(re.findall(r"[^_\W]+", "".join(c for c in plano if not unicodedata.combining(c))))


def extraer(blob):
    try:
        datos = json.loads(blob)
    except (ValueError, RecursionError):
        return ()
    if not isinstance(datos, list):
        return ()
    return tuple(palabras(" ".join(l["value"] for l in bloque["line"]
                                  if isinstance(l, dict) and isinstance(l.get("value"), str)))
                 for bloque in datos if isinstance(bloque, dict) and isinstance(bloque.get("line"), list))


def versiones(blob):
    global _ocupado
    clave = hashlib.blake2b(blob.encode(), digest_size=16).digest()
    with _lock:
        if clave in _indice:
            return _indice[clave]
    texto = b"\0".join(v.encode() for v in extraer(blob))
    with _lock:
        if clave not in _indice and len(_indice) < 20000 and _ocupado + len(texto) <= _MAX_BYTES:
            _indice[clave] = texto
            _ocupado += len(texto)
    return texto


def buscar(nav, filtro, params, frase):
    fragmento = frase.encode()
    temas = []
    sql = """SELECT id, artist, title, album, lyrics FROM media_file
             WHERE missing=0 AND length(lyrics) BETWEEN 5 AND 65536""" + filtro
    for ident, artista, titulo, album, blob in nav.execute(sql, params):
        if isinstance(blob, str) and fragmento in versiones(blob):
            temas.append(dict(id=ident, artista=artista or "", titulo=titulo or "", album=album or ""))
            if len(temas) == 25:
                break
    return temas
