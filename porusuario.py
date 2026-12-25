"""Recomendaciones y gustos por usuario de Navidrome/OpenSubsonic (compartido por web.py y ytm-recomendar).

- recomendaciones y descartados llevan columna `usuario` (migracion idempotente).
- Las semillas de un usuario salen de sus escuchas, de sus favoritos (annotation.starred)
  y de lo que mas ha reproducido, todo leido de Navidrome en solo lectura.
"""
import re
import sqlite3
import time
import unicodedata

import config

ADMIN = config.ADMIN_USER
ALIAS = dict(config.USER_ALIASES)   # alias opcionales desde MUSIKITA_USER_ALIASES
USUARIO_RE = re.compile(r"[\w.@+-]{1,64}")


def canon(usuario):
    u = (usuario or "").strip().lower()
    return ALIAS.get(u, u) or ADMIN


def equivalentes(usuario):
    """Nombres con los que puede aparecer ese usuario en `escuchas.usuario`."""
    c = canon(usuario)
    return sorted({c} | {k for k, v in ALIAS.items() if v == c})


def normalizar(nombre):
    plano = unicodedata.normalize("NFKD", nombre or "")
    plano = "".join(c for c in plano if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", plano.lower())


def columnas(con, tabla):
    return [f[1] for f in con.execute(f"PRAGMA table_info({tabla})")]


def abrir_escuchas(ruta, solo_lectura=False, timeout=15):
    """Abre escuchas.db con busy_timeout y, al escribir, en modo WAL para evitar bloqueos."""
    from pathlib import Path
    ms = max(1000, int(timeout * 1000))
    if solo_lectura:
        con = sqlite3.connect(f"file:{ruta}?mode=ro", uri=True, timeout=timeout)
        try:
            con.execute(f"PRAGMA busy_timeout={ms}")
        except sqlite3.Error:
            pass
        return con
    texto = str(ruta)
    if texto != ":memory:" and not texto.startswith("file:"):
        Path(ruta).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(ruta, timeout=timeout, uri=texto.startswith("file:"))
    try:
        con.execute(f"PRAGMA busy_timeout={ms}")
        if texto != ":memory:":
            con.execute("PRAGMA journal_mode=WAL")
    except sqlite3.Error:
        pass
    return con


def _existe(con, tabla):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tabla,)).fetchone() is not None


def _migrar(con, tabla, creacion, copia_cols):
    """Anade la columna `usuario` (todo lo viejo pasa a admin) en UNA transaccion
    (BEGIN IMMEDIATE): o queda migrada entera o no se toca. Si una migracion anterior se
    corto y quedo `<tabla>_viejo`, se recupera copiando lo que falte y borrandola."""
    viejo = f"{tabla}_viejo"
    cols = columnas(con, tabla)
    hay_viejo = _existe(con, viejo)
    if (cols and "usuario" in cols and not hay_viejo) or (not cols and not hay_viejo):
        return
    if con.in_transaction:
        con.commit()
    con.execute("BEGIN IMMEDIATE")
    try:
        cols = columnas(con, tabla)          # releido ya con el cerrojo: otro proceso pudo migrar
        hay_viejo = _existe(con, viejo)
        if cols and "usuario" not in cols:
            if hay_viejo:                    # sobrante raro: se aparta, no se pisa
                con.execute(f"ALTER TABLE {viejo} RENAME TO {viejo}_{int(time.time())}")
            con.execute(f"ALTER TABLE {tabla} RENAME TO {viejo}")
            hay_viejo, cols = True, []
        if hay_viejo:
            if not cols:
                con.execute(creacion)
            con.execute(f"INSERT OR IGNORE INTO {tabla}(usuario,{copia_cols}) "
                        f"SELECT '{ADMIN}',{copia_cols} FROM {viejo}")
            con.execute(f"DROP TABLE {viejo}")
        con.execute("COMMIT")
    except BaseException:
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise


_REC = """CREATE TABLE IF NOT EXISTS recomendaciones(
    usuario TEXT NOT NULL,
    clave   TEXT NOT NULL,
    nombre  TEXT NOT NULL,
    score   REAL NOT NULL,
    motivo  TEXT,
    portada TEXT,
    url     TEXT,
    genero  TEXT,
    ts      INTEGER,
    PRIMARY KEY(usuario, clave))"""
_DESC = """CREATE TABLE IF NOT EXISTS descartados(
    usuario TEXT NOT NULL,
    clave   TEXT NOT NULL,
    nombre  TEXT,
    ts      INTEGER,
    PRIMARY KEY(usuario, clave))"""


def asegurar_esquema(con):
    """Idempotente: crea las tablas con `usuario` o migra las viejas (todo pasa a admin)."""
    # las viejas se renombran con otro nombre de PK, asi que se crean tras renombrar
    for tabla, creacion, cols in (
            ("recomendaciones", _REC, "clave,nombre,score,motivo,portada,url,genero,ts"),
            ("descartados", _DESC, "clave,nombre,ts")):
        _migrar(con, tabla, creacion, cols)
        con.execute(creacion)
    if columnas(con, "escuchas") and "usuario" not in columnas(con, "escuchas"):
        con.execute("ALTER TABLE escuchas ADD COLUMN usuario TEXT")
    con.commit()


def filtro_escuchas(con, usuario):
    """(sql, params) para filtrar `escuchas` por usuario; sin columna, todo cuenta."""
    if "usuario" not in columnas(con, "escuchas"):
        return "1=1", ()
    nombres = equivalentes(usuario)
    marcas = ",".join("?" * len(nombres))
    sql = f"lower(usuario) IN ({marcas})"
    if canon(usuario) == ADMIN:          # las filas sin usuario son anteriores: de admin
        sql = f"({sql} OR usuario IS NULL OR usuario='')"
    return sql, tuple(nombres)


def partir_artistas(texto):
    return [" ".join(t.split()) for t in (texto or "").split("•") if t.strip()]


def usuarios_navidrome(nav):
    return [n for (n,) in nav.execute("SELECT user_name FROM user ORDER BY user_name")
            if USUARIO_RE.fullmatch(n or "")]


def _id_usuario(nav, usuario):
    fila = nav.execute("SELECT id FROM user WHERE lower(user_name)=?", (canon(usuario),)).fetchone()
    return fila[0] if fila else None


def bibliotecas_usuario(nav, usuario):
    """Lista de library_id asignados al usuario si existen user_library y media_file.library_id."""
    uid = _id_usuario(nav, usuario)
    if not uid or not _existe(nav, "user_library") or "library_id" not in columnas(nav, "media_file"):
        return []
    return [r[0] for r in nav.execute(
        "SELECT library_id FROM user_library WHERE user_id=? ORDER BY library_id", (uid,)
    )]


def afinidad_biblioteca_propia(nav, usuario, limite=60):
    """{artista: peso} desde bibliotecas dedicadas (!= 1) de usuarios != admin."""
    if canon(usuario) == ADMIN:
        return {}
    libs = [lid for lid in bibliotecas_usuario(nav, usuario) if lid != 1]
    if not libs:
        return {}
    marcas = ",".join("?" * len(libs))
    cuentas = {}
    for artista, n in nav.execute(
            f"SELECT m.artist, COUNT(*) FROM media_file m"
            f" WHERE m.library_id IN ({marcas}) AND m.missing=0 AND m.artist<>''"
            f" GROUP BY m.artist", tuple(libs)):
        for a in partir_artistas(artista):
            cuentas[a] = cuentas.get(a, 0) + (n or 0)
    ordenados = sorted(cuentas.items(), key=lambda p: (-p[1], p[0]))
    if limite is not None:
        ordenados = ordenados[:limite]
    return {a: round(min(0.4 + 0.15 * n, 1.5), 2) for a, n in ordenados}


def afinidad_navidrome(nav, usuario):
    """{artista: peso} segun favoritos y reproducciones del usuario en Navidrome."""
    uid = _id_usuario(nav, usuario)
    if not uid:
        return {}
    pesos = {}

    def sumar(texto, peso):
        for a in partir_artistas(texto):
            pesos[a] = pesos.get(a, 0) + peso

    for artista, n in nav.execute(
            "SELECT m.artist, COUNT(*) FROM annotation a JOIN media_file m ON m.id=a.item_id"
            " WHERE a.user_id=? AND a.item_type='media_file' AND a.starred=1 AND m.missing=0"
            " GROUP BY m.artist", (uid,)):
        sumar(artista, 1.5 * min(n, 6))
    for (artista,) in nav.execute(
            "SELECT al.album_artist FROM annotation a JOIN album al ON al.id=a.item_id"
            " WHERE a.user_id=? AND a.item_type='album' AND a.starred=1", (uid,)):
        sumar(artista, 2.0)
    for (artista,) in nav.execute(
            "SELECT ar.name FROM annotation a JOIN artist ar ON ar.id=a.item_id"
            " WHERE a.user_id=? AND a.item_type='artist' AND a.starred=1", (uid,)):
        sumar(artista, 3.0)
    for artista, n in nav.execute(
            "SELECT m.artist, SUM(a.play_count) FROM annotation a JOIN media_file m ON m.id=a.item_id"
            " WHERE a.user_id=? AND a.item_type='media_file' AND a.play_count>0 AND m.missing=0"
            " GROUP BY m.artist", (uid,)):
        sumar(artista, 0.5 * min(n or 0, 10))
    return pesos


def artistas_del_usuario(con, nav, usuario):
    """Conjunto de nombres normalizados que ese usuario escucha o tiene en favoritos."""
    nombres = set()
    try:
        sql, params = filtro_escuchas(con, usuario)
        for (lista,) in con.execute(f"SELECT artistas FROM escuchas WHERE {sql}", params):
            nombres.update(normalizar(a) for a in partir_artistas(lista))
    except sqlite3.Error:
        pass
    try:
        nombres.update(normalizar(a) for a in afinidad_navidrome(nav, usuario))
        nombres.update(normalizar(a) for a in afinidad_biblioteca_propia(nav, usuario, limite=None))
    except sqlite3.Error:
        pass
    nombres.discard("")
    return nombres


def mapa_afinidad(con, nav, usuario):
    """{clave_normalizada: puntuacion} combinando escuchas, favoritos/reproducciones y biblioteca propia."""
    puntos = {}

    def sumar(origen):
        for artista, peso in origen.items():
            clave = normalizar(artista)
            if clave:
                puntos[clave] = puntos.get(clave, 0.0) + peso

    try:
        sql, params = filtro_escuchas(con, usuario)
        for (lista,) in con.execute(f"SELECT artistas FROM escuchas WHERE {sql}", params):
            for a in partir_artistas(lista):
                clave = normalizar(a)
                if clave:
                    puntos[clave] = puntos.get(clave, 0.0) + 1.0
    except sqlite3.Error:
        pass
    try:
        sumar(afinidad_navidrome(nav, usuario))
        sumar(afinidad_biblioteca_propia(nav, usuario, limite=None))
    except sqlite3.Error:
        pass
    return puntos
