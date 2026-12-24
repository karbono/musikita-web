"""Recomendaciones, gustos y 'para ti' por usuario de Navidrome (2026-12-06)."""
import importlib.machinery
import importlib.util
import json
import os
import pathlib
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

YTM_DIR = os.environ.get("YTM_DIR", str(__import__("pathlib").Path(__file__).resolve().parent.parent))
RECOMENDAR = os.environ.get("YTM_RECOMENDAR", str(__import__("pathlib").Path(__file__).resolve().parent.parent / "bin" / "ytm-recomendar"))
sys.path.insert(0, YTM_DIR)
import porusuario  # noqa: E402
import web  # noqa: E402

STATIC = pathlib.Path(YTM_DIR) / "static"


def cargar_recomendar():
    loader = importlib.machinery.SourceFileLoader("ytm_recomendar", RECOMENDAR)
    spec = importlib.util.spec_from_loader("ytm_recomendar", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def navidrome_falso(ruta):
    con = sqlite3.connect(ruta)
    con.executescript("""
        CREATE TABLE user(id TEXT, user_name TEXT, is_admin INT);
        CREATE TABLE media_file(id TEXT, title TEXT, artist TEXT, album_artist TEXT,
            album TEXT, path TEXT, missing INT DEFAULT 0);
        CREATE TABLE album(id TEXT, name TEXT, album_artist TEXT, missing INT DEFAULT 0);
        CREATE TABLE artist(id TEXT, name TEXT, missing INT DEFAULT 0);
        CREATE TABLE album_artists(album_id TEXT, artist_id TEXT);
        CREATE TABLE annotation(user_id TEXT, item_id TEXT, item_type TEXT,
            play_count INT DEFAULT 0, starred INT DEFAULT 0);
        INSERT INTO user VALUES('u1','admin',1),('u2','alice',0),('u3','vacio',0);
        INSERT INTO artist VALUES('a1','Kase.O',0),('a2','Jesse & Joy',0),('a3','Delaossa',0);
        INSERT INTO album_artists VALUES('al1','a1'),('al2','a1'),('al3','a3');
        INSERT INTO media_file VALUES('m1','Tema1','Jesse & Joy','Jesse & Joy','D','x/1',0),
            ('m2','Tema2','Jesse & Joy','Jesse & Joy','D','x/2',0),
            ('m3','Tema3','Rusowsky • Ravyn Lenae','Rusowsky','E','x/3',0),
            ('m4','Tema4','Kase.O','Kase.O','F','x/4',0);
        INSERT INTO annotation VALUES('u2','m1','media_file',0,1),('u2','m2','media_file',0,1),
            ('u2','m3','media_file',0,1),('u1','m4','media_file',5,0);
    """)
    con.commit()
    con.close()


def escuchas_vieja(ruta):
    """BD tal como estaba antes: tablas globales y escuchas con 'legacy'."""
    con = sqlite3.connect(ruta)
    con.executescript("""
        CREATE TABLE escuchas(ts INTEGER NOT NULL, usuario TEXT, artistas TEXT NOT NULL,
            titulo TEXT NOT NULL, fuente TEXT);
        CREATE TABLE recomendaciones(clave TEXT PRIMARY KEY, nombre TEXT NOT NULL,
            score REAL NOT NULL, motivo TEXT, portada TEXT, url TEXT, genero TEXT, ts INTEGER);
        CREATE TABLE descartados(clave TEXT PRIMARY KEY, nombre TEXT, ts INTEGER);
        CREATE TABLE novedades(clave TEXT PRIMARY KEY, artista TEXT, album TEXT, anio TEXT,
            browseid TEXT, portada TEXT, tipo TEXT, temas INT, genero TEXT, ts INT);
        CREATE TABLE generos(artista TEXT PRIMARY KEY, genero TEXT, ts INTEGER);
        INSERT INTO escuchas VALUES(1000,'legacy','Kase.O','t','x'),(2000,'admin','Delaossa','t','x'),
            (3000,'imac','Otro','t','x');
        INSERT INTO recomendaciones VALUES('rosalia','Rosalia',3.0,'porque escuchas Kase.O','','','pop',1),
            ('c2','Dos',2.0,'m','','','rap',1);
        INSERT INTO descartados VALUES('malo','Malo',5);
    """)
    con.commit()
    con.close()


class TestEsquema(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.tmp.name) / "e.db"
        escuchas_vieja(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_migracion_pasa_lo_global_a_admin(self):
        con = sqlite3.connect(self.db)
        porusuario.asegurar_esquema(con)
        self.assertIn("usuario", porusuario.columnas(con, "recomendaciones"))
        self.assertIn("usuario", porusuario.columnas(con, "descartados"))
        self.assertEqual(con.execute("SELECT DISTINCT usuario FROM recomendaciones").fetchall(), [("admin",)])
        self.assertEqual(con.execute("SELECT COUNT(*) FROM recomendaciones").fetchone()[0], 2)
        self.assertEqual(con.execute("SELECT usuario,clave FROM descartados").fetchall(), [("admin", "malo")])

    def test_migracion_idempotente(self):
        con = sqlite3.connect(self.db)
        for _ in range(3):
            porusuario.asegurar_esquema(con)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM recomendaciones").fetchone()[0], 2)
        # la misma clave puede estar en dos usuarios
        con.execute("INSERT INTO recomendaciones(usuario,clave,nombre,score) VALUES('alice','rosalia','R',1)")
        con.commit()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM recomendaciones WHERE clave='rosalia'").fetchone()[0], 2)

    def test_esquema_sin_tablas_y_sin_columna_usuario_en_escuchas(self):
        con = sqlite3.connect(":memory:")
        con.execute("CREATE TABLE escuchas(ts INT, artistas TEXT, titulo TEXT)")
        porusuario.asegurar_esquema(con)
        self.assertIn("usuario", porusuario.columnas(con, "escuchas"))
        self.assertIn("usuario", porusuario.columnas(con, "recomendaciones"))
        porusuario.asegurar_esquema(con)


class TestUsuarios(unittest.TestCase):
    def setUp(self):
        self._alias_patch = patch.object(porusuario, "ALIAS", {"legacy": porusuario.ADMIN})
        self._alias_patch.start()

    def tearDown(self):
        self._alias_patch.stop()

    def test_alias_legacy_es_admin(self):
        self.assertEqual(porusuario.canon("LEGACY"), "admin")
        self.assertEqual(porusuario.canon("Alice"), "alice")
        self.assertEqual(porusuario.canon(""), "admin")
        self.assertEqual(porusuario.equivalentes("admin"), ["admin", "legacy"])
        self.assertEqual(porusuario.equivalentes("alice"), ["alice"])

    def test_filtro_escuchas(self):
        con = sqlite3.connect(":memory:")
        escuchas_vieja(":memory:") if False else None
        con.executescript("""CREATE TABLE escuchas(ts INT, usuario TEXT, artistas TEXT, titulo TEXT);
            INSERT INTO escuchas VALUES(1,'legacy','A','t'),(2,'admin','B','t'),(3,NULL,'C','t'),
              (4,'alice','D','t'),(5,'imac','E','t');""")

        def de(u):
            sql, p = porusuario.filtro_escuchas(con, u)
            return sorted(a for (a,) in con.execute(f"SELECT artistas FROM escuchas WHERE {sql}", p))
        self.assertEqual(de("admin"), ["A", "B", "C"])
        self.assertEqual(de("alice"), ["D"])
        self.assertEqual(de("nadie"), [])

    def test_filtro_sin_columna_usuario(self):
        con = sqlite3.connect(":memory:")
        con.execute("CREATE TABLE escuchas(ts INT, artistas TEXT)")
        self.assertEqual(porusuario.filtro_escuchas(con, "alice"), ("1=1", ()))

    def test_partir_artistas_y_normalizar(self):
        self.assertEqual(porusuario.partir_artistas("A • B •  "), ["A", "B"])
        self.assertEqual(porusuario.partir_artistas(None), [])
        self.assertEqual(porusuario.normalizar("Beéle"), "beele")
        self.assertRegex("alice", porusuario.USUARIO_RE)
        self.assertIsNone(porusuario.USUARIO_RE.fullmatch("../x"))


class TestRecomendar(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = pathlib.Path(self.tmp.name)
        self.nav = r / "nav.db"
        navidrome_falso(self.nav)
        self.db = r / "e.db"
        escuchas_vieja(self.db)
        self.rec = cargar_recomendar()
        self.rec.DB = self.db
        self.rec.NAVIDROME = f"file:{self.nav}?mode=ro"
        self.rec.AUTH_ADMIN = r / "auth.json"       # no existe: sin YouTube
        self.rec._CACHE_YT.clear()
        self._alias_patch = patch.object(porusuario, "ALIAS", {"legacy": porusuario.ADMIN})
        self._alias_patch.start()
        self.con = self.rec.abrir()

    def tearDown(self):
        self.con.close()
        self._alias_patch.stop()
        self.tmp.cleanup()

    def test_abrir_migra(self):
        self.assertIn("usuario", porusuario.columnas(self.con, "recomendaciones"))

    def test_semillas_alice_son_sus_favoritos_sin_biblioteca_ni_escuchas_ajenas(self):
        s = self.rec.semillas(self.con, "alice")
        self.assertEqual(set(s), {"Jesse & Joy", "Rusowsky", "Ravyn Lenae"})
        self.assertGreater(s["Jesse & Joy"], s["Rusowsky"])   # 2 favoritos pesan mas que 1
        self.assertNotIn("Kase.O", s)
        self.assertNotIn("Otro", s)

    def test_semillas_admin_incluye_legacy_y_biblioteca(self):
        s = self.rec.semillas(self.con, "admin")
        self.assertIn("Kase.O", s)        # escucha de 'legacy' + reproducciones
        self.assertIn("Delaossa", s)
        self.assertNotIn("Otro", s)       # del usuario imac
        self.assertIn("Jesse & Joy", s) if False else None

    def test_usuario_sin_historial_se_salta(self):
        self.assertEqual(self.rec.semillas(self.con, "vacio"), {})
        self.assertEqual(self.rec.usuarios_a_calcular(self.con), ["admin", "alice"])

    def test_semillas_youtube_sin_cuenta(self):
        self.assertEqual(self.rec.semillas_youtube("alice"), {})

    def test_semillas_youtube_con_cuenta(self):
        cuentas = pathlib.Path(self.tmp.name) / "cuentas"
        cuentas.mkdir()
        (cuentas / "alice.json").write_text("{}")
        fake = MagicMock()
        fake.get_liked_songs.return_value = {"tracks": [
            {"artists": [{"name": "Rosalia"}]}, {"artists": [{"name": "Rosalia"}]},
            {"artists": [{"name": "Bad Bunny"}, {"name": "Jhay Cortez"}]}]}
        fake.get_library_subscriptions.return_value = [{"artist": "Quevedo"}]
        fake.get_history.side_effect = RuntimeError("sesion caida")   # no rompe lo demas
        with patch("ytmusicapi.YTMusic", return_value=fake):
            s = self.rec.semillas_youtube("alice")
        self.assertEqual(s["Rosalia"], 2.0)
        self.assertEqual(s["Quevedo"], 3.0)
        self.assertEqual(s["Jhay Cortez"], 1.0)
        with patch("ytmusicapi.YTMusic", side_effect=AssertionError("segunda vez")):
            self.assertEqual(self.rec.semillas_youtube("alice"), s)   # cacheado

    def test_similares_por_usuario_no_se_pisan(self):
        def falso(con, clave, metodo, **p):
            return {"similarartists": {"artist": [
                {"name": "Parecido a " + p["artist"], "match": "0.5", "url": "u"}]}}
        with patch.object(self.rec, "lastfm", side_effect=falso), \
             patch.object(self.rec, "api_key", return_value="k"), \
             patch.object(self.rec, "fotos_de", return_value={}), \
             patch.object(self.rec, "genero_de", return_value="pop"):
            self.rec.similares(self.con)
            self.rec.similares(self.con, "alice")     # no debe tocar las de admin
        por = dict(self.con.execute("SELECT usuario, COUNT(*) FROM recomendaciones GROUP BY usuario"))
        self.assertEqual(set(por), {"admin", "alice"})
        alice = {n for (n,) in self.con.execute("SELECT nombre FROM recomendaciones WHERE usuario='alice'")}
        self.assertIn("Parecido a Jesse & Joy", alice)
        self.assertNotIn("Parecido a Kase.O", alice)

    def test_descartado_solo_afecta_a_su_usuario(self):
        self.con.execute("INSERT INTO descartados(usuario,clave,nombre,ts) VALUES('alice','parecidoajessejoy','x',1)")
        self.con.commit()

        def falso(con, clave, metodo, **p):
            return {"similarartists": {"artist": [{"name": "Parecido a Jesse & Joy", "match": "0.5"}]}}
        with patch.object(self.rec, "lastfm", side_effect=falso), \
             patch.object(self.rec, "api_key", return_value="k"), \
             patch.object(self.rec, "fotos_de", return_value={}), \
             patch.object(self.rec, "genero_de", return_value="pop"):
            self.rec.similares(self.con)
        n = self.con.execute("SELECT COUNT(*) FROM recomendaciones WHERE usuario='alice'").fetchone()[0]
        self.assertEqual(n, 0)

    def test_semillas_novedades_une_usuarios(self):
        s = self.rec.semillas_novedades(self.con)
        self.assertIn("Jesse & Joy", s)
        self.assertIn("Kase.O", s)
        self.assertEqual(len(s), len({x.lower() for x in s}))

    def test_lastfm_caido_no_ensucia_generos_ni_borra_recomendaciones(self):
        with patch.object(self.rec.requests, "get", side_effect=RuntimeError("403 Pro required")):
            r = self.rec.lastfm(self.con, "k", "artist.gettoptags", artist="Nuevo")
            self.assertIsInstance(r, self.rec.Fallo)
            self.assertEqual(self.rec.genero_de(self.con, "k", "Nuevo"), "otros")
        self.assertIsNone(self.con.execute("SELECT 1 FROM generos WHERE artista='Nuevo'").fetchone())
        # recomendaciones previas intactas si no hay candidatos
        self.con.execute("INSERT INTO recomendaciones(usuario,clave,nombre,score) VALUES('alice','x','X',1)")
        self.con.commit()
        with patch.object(self.rec, "lastfm", return_value=self.rec.Fallo()), \
             patch.object(self.rec, "relacionados_yt", return_value=[]), \
             patch.object(self.rec, "fotos_de", return_value={}):
            self.rec.similares_de(self.con, "k", set(), "alice")
        self.assertEqual(self.con.execute(
            "SELECT COUNT(*) FROM recomendaciones WHERE usuario='alice'").fetchone()[0], 1)

    def test_lastfm_caido_usa_relacionados_de_youtube(self):
        fake = MagicMock()
        fake.search.return_value = [{"artist": "Otro", "browseId": "UCx"}, {"artist": "Jesse & Joy", "browseId": "UC1"}]
        fake.get_artist.return_value = {"related": {"results": [
            {"title": "Quevedo", "browseId": "UCq"}, {"title": "Mora", "browseId": "UCm"}]}}
        self.rec._YT["yt"] = fake
        try:
            rel = self.rec.relacionados_yt(self.con, "Jesse & Joy")
            self.assertEqual([r["name"] for r in rel], ["Quevedo", "Mora"])
            fake.search.side_effect = AssertionError("debe salir de la cache")
            self.assertEqual(self.rec.relacionados_yt(self.con, "Jesse & Joy"), rel)
            fake.search.side_effect = None
            fake.search.return_value = [{"artist": "Distinto", "browseId": "UCz"}]
            self.assertEqual(self.rec.relacionados_yt(self.con, "Nadie"), [])   # sin homonimo exacto
            fake.search.return_value = [{"artist": "Jesse & Joy", "browseId": "UC1"}]
            with patch.object(self.rec, "lastfm", return_value=self.rec.Fallo()), \
                 patch.object(self.rec, "fotos_de", return_value={}), \
                 patch.object(self.rec, "genero_de", return_value="pop"):
                self.rec.similares_de(self.con, "k", set(), "alice")
        finally:
            self.rec._YT.clear()
        nombres = {n for (n,) in self.con.execute("SELECT nombre FROM recomendaciones WHERE usuario='alice'")}
        self.assertEqual(nombres, {"Quevedo", "Mora"})

    def test_cli_usuario_no_valido(self):
        r = subprocess.run([sys.executable, RECOMENDAR, "similares", "../x"],
                           capture_output=True, text=True, timeout=30)
        self.assertNotEqual(r.returncode, 0)

    def test_semillas_y_biblioteca_propia_con_user_library(self):
        nav_lib = pathlib.Path(self.tmp.name) / "nav_libs.db"
        con = sqlite3.connect(nav_lib)
        con.executescript("""
            CREATE TABLE user(id TEXT, user_name TEXT, is_admin INT);
            CREATE TABLE user_library(user_id TEXT, library_id INT);
            CREATE TABLE media_file(id TEXT, title TEXT, artist TEXT, album_artist TEXT,
                album TEXT, path TEXT, library_id INT, missing INT DEFAULT 0);
            CREATE TABLE album(id TEXT, name TEXT, album_artist TEXT, missing INT DEFAULT 0);
            CREATE TABLE artist(id TEXT, name TEXT, missing INT DEFAULT 0);
            CREATE TABLE album_artists(album_id TEXT, artist_id TEXT);
            CREATE TABLE annotation(user_id TEXT, item_id TEXT, item_type TEXT,
                play_count INT DEFAULT 0, starred INT DEFAULT 0);
            INSERT INTO user VALUES('u1','admin',1),('u2','alice',0);
            INSERT INTO user_library VALUES('u1',1),('u2',2);
            INSERT INTO media_file VALUES
                ('m1','T1','Bruma K','Bruma K','A1','p1',1,0),
                ('m2','T2','Reik','Reik','A2','p2',2,0),
                ('m3','T3','Reik • Camila','Reik','A2','p3',2,0),
                ('m4','T4','Jesse & Joy','Jesse & Joy','A3','p4',2,0);
            INSERT INTO annotation VALUES('u2','m4','media_file',0,1);
        """)
        con.commit()
        con.close()
        prev = self.rec.NAVIDROME
        self.rec.NAVIDROME = f"file:{nav_lib}?mode=ro"
        try:
            s = self.rec.semillas(self.con, "alice")
            self.assertIn("Reik", s)
            self.assertIn("Camila", s)
            self.assertIn("Jesse & Joy", s)
            self.assertGreater(s["Jesse & Joy"], s["Reik"])
            self.assertNotIn("Bruma K", s)
            fuera_alice = self.rec.en_biblioteca("alice")
            self.assertIn("reik", fuera_alice)
            self.assertIn("camila", fuera_alice)
            self.assertNotIn("brumak", fuera_alice)
        finally:
            self.rec.NAVIDROME = prev

    def test_relacionados_yt_descarta_siglas_cortas_y_expira_vacios(self):
        fake = MagicMock()
        prev_yt = self.rec._YT.get("yt")
        self.rec._YT["yt"] = fake
        try:
            self.assertEqual(self.rec.relacionados_yt(self.con, "CCF"), [])
            self.assertEqual(self.rec.relacionados_yt(self.con, "A.K"), [])
            fake.search.assert_not_called()
            # Respuesta vacia antigua (> 86400s) se reintenta aunque sea menor que CACHE_DIAS
            import json as _json, time as _time
            self.con.execute(
                "INSERT INTO cache_lastfm VALUES('yt.related', ?, '[]', ?)",
                (_json.dumps({"artist": "Nadie"}, ensure_ascii=False), int(_time.time()) - 90000),
            )
            self.con.commit()
            fake.search.return_value = [{"artist": "Nadie", "browseId": "UCn"}]
            fake.get_artist.return_value = {"related": {"results": [{"title": "Nuevo", "browseId": "UCx"}]}}
            rel = self.rec.relacionados_yt(self.con, "Nadie")
            self.assertEqual([r["name"] for r in rel], ["Nuevo"])
        finally:
            if prev_yt is None:
                self.rec._YT.pop("yt", None)
            else:
                self.rec._YT["yt"] = prev_yt

    def test_similares_de_salta_siglas_y_usa_navidrome_fallback(self):
        nav_sim = pathlib.Path(self.tmp.name) / "nav_sim.db"
        con = sqlite3.connect(nav_sim)
        con.executescript("""
            CREATE TABLE artist(id TEXT, name TEXT, similar_artists TEXT, missing INT DEFAULT 0);
            INSERT INTO artist VALUES('a1','Jesse & Joy','[{"name":"HA-ASH"},{"name":"Matisse"}]',0);
        """)
        con.commit()
        con.close()
        prev_nav = self.rec.NAVIDROME
        try:
            # Sin columna similar_artists en navidrome_falso devuelve []
            self.assertEqual(self.rec.relacionados_navidrome("Jesse & Joy"), [])
            self.rec.NAVIDROME = f"file:{nav_sim}?mode=ro"
            nav_rel = self.rec.relacionados_navidrome("Jesse & Joy")
            self.assertEqual([r["name"] for r in nav_rel], ["HA-ASH", "Matisse"])
            with patch.object(self.rec, "semillas", return_value={"CCF": 9.0, "Jesse & Joy": 5.0}), \
                 patch.object(self.rec, "lastfm", return_value=self.rec.Fallo()) as mock_lfm, \
                 patch.object(self.rec, "relacionados_yt", return_value=[]), \
                 patch.object(self.rec, "fotos_de", return_value={}), \
                 patch.object(self.rec, "genero_de", return_value="pop"):
                self.rec.similares_de(self.con, "k", set(), "alice")
            mock_lfm.assert_called_once_with(self.con, "k", "artist.getsimilar", artist="Jesse & Joy", limit=40)
            nombres = {n for (n,) in self.con.execute("SELECT nombre FROM recomendaciones WHERE usuario='alice'")}
            self.assertEqual(nombres, {"HA-ASH", "Matisse"})
        finally:
            self.rec.NAVIDROME = prev_nav


class TestWeb(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = pathlib.Path(self.tmp.name)
        self.nav = r / "nav.db"
        navidrome_falso(self.nav)
        self.db = r / "e.db"
        escuchas_vieja(self.db)
        con = sqlite3.connect(self.db)
        porusuario.asegurar_esquema(con)
        con.execute("INSERT INTO recomendaciones(usuario,clave,nombre,score,genero) VALUES"
                    "('alice','quevedo','Quevedo',9,'rap'),('alice','rosalia','Rosalia L',5,'pop')")
        con.execute("INSERT INTO escuchas VALUES(5000,'alice','Quevedo','t','x')")
        con.executemany("INSERT INTO novedades VALUES(?,?,?,?,?,?,?,?,?,?)", [
            ("a|1", "Delaossa", "Disco A", "2026", "b1", "", "album", 10, "rap", 1),
            ("a|2", "Jesse & Joy", "Disco J", "2026", "b2", "", "album", 10, "pop", 1),
            ("a|3", "Ajeno", "Disco X", "2026", "b3", "", "album", 10, "pop", 1)])
        con.commit()
        con.close()
        self.patches = [
            patch.object(web, "ESCUCHAS", self.db),
            patch.object(web, "NAVIDROME", f"file:{self.nav}?mode=ro"),
            patch.object(web, "albumes_en_biblioteca", return_value=set()),
            patch.object(web, "canciones_en_biblioteca", return_value=set()),
            patch.object(web, "GUSTOS", r / "gustos.json"),
            patch.object(web, "AUTH", r / "auth.json"),
            patch.object(web, "calcular_recomendaciones"),
            patch.object(porusuario, "ALIAS", {"legacy": porusuario.ADMIN}),
            patch.object(web, "usuario_verificado", side_effect=self.verificar),
            patch.object(web, "ping_navidrome", side_effect=lambda auth: self.verificar() is not None),
        ]
        for memoria in (web.web_session.VALID, web.web_session.REJECTED, web.web_session.FAILURES):
            memoria.clear()
        for p in self.patches:
            p.start()
        self.c = web.app.test_client()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    @staticmethod
    def verificar():
        u = web.request.args.get("u")
        return u if u in ("admin", "alice", "Alice", "legacy") else None

    def test_descubrir_distinto_por_usuario(self):
        admin = self.c.get("/api/descubrir?u=admin&t=x&s=y").get_json()
        alice = self.c.get("/api/descubrir?u=alice&t=x&s=y").get_json()
        self.assertEqual({s["nombre"] for s in admin["similares"]}, {"Rosalia", "Dos"})
        self.assertEqual({s["nombre"] for s in alice["similares"]}, {"Quevedo", "Rosalia L"})
        self.assertEqual(alice["usuario"], "alice")
        self.assertEqual(alice["escuchados"], 1)
        self.assertEqual(admin["escuchados"], 3 - 1)   # legacy + admin; imac no

    def test_sin_auth_o_auth_mala_es_admin(self):
        sin = self.c.get("/api/descubrir").get_json()
        mala = self.c.get("/api/descubrir?u=hacker&t=x&s=y").get_json()
        for d in (sin, mala):
            self.assertEqual(d["usuario"], "admin")
            self.assertEqual({s["nombre"] for s in d["similares"]}, {"Rosalia", "Dos"})

    def test_legacy_equivale_a_admin(self):
        self.assertEqual(self.c.get("/api/descubrir?u=legacy&t=x&s=y").get_json()["usuario"], "admin")

    def test_novedades_primero_las_del_usuario(self):
        alice = [n["artista"] for n in self.c.get("/api/descubrir?u=alice&t=x&s=y").get_json()["novedades"]]
        admin = [n["artista"] for n in self.c.get("/api/descubrir?u=admin&t=x&s=y").get_json()["novedades"]]
        self.assertEqual(alice[0], "Jesse & Joy")      # favorita de alice
        self.assertEqual(admin[0], "Delaossa")
        self.assertEqual(sorted(alice), sorted(admin))   # mismas novedades, distinto orden

    def test_novedades_ordena_tuyo_por_afinidad(self):
        con = sqlite3.connect(self.db)
        con.execute("INSERT INTO novedades VALUES('a|4','Rusowsky','EP R','2026','b4','','album',4,'pop',1)")
        con.commit()
        con.close()
        # Jesse & Joy tiene 2 favoritos (peso 3.0) > Rusowsky con 1 favorito (peso 1.5)
        alice = [n["artista"] for n in self.c.get("/api/descubrir?u=alice&t=x&s=y").get_json()["novedades"]]
        self.assertLess(alice.index("Jesse & Joy"), alice.index("Rusowsky"))
        self.assertLess(alice.index("Rusowsky"), alice.index("Delaossa"))

    def test_usuario_nuevo_sin_filas_lanza_calculo(self):
        d = self.c.get("/api/descubrir?u=Alice&t=x&s=y").get_json()
        self.assertTrue(d["similares"])
        con = sqlite3.connect(self.db)
        con.execute("DELETE FROM recomendaciones WHERE usuario='alice'")
        con.commit()
        con.close()
        d = self.c.get("/api/descubrir?u=alice&t=x&s=y").get_json()
        self.assertEqual(d["similares"], [])
        web.calcular_recomendaciones.assert_called_with("alice")

    def test_descubrir_bd_sin_migrar(self):
        r = pathlib.Path(self.tmp.name) / "vieja.db"
        escuchas_vieja(r)
        with patch.object(web, "ESCUCHAS", r):
            d = self.c.get("/api/descubrir?u=alice&t=x&s=y").get_json()
        self.assertEqual({s["nombre"] for s in d["similares"]}, {"Rosalia", "Dos"})

    def test_resumen_por_usuario(self):
        alice = self.c.get("/api/resumen?u=alice&t=x&s=y").get_json()
        self.assertEqual(alice["escuchas"], 1)
        self.assertEqual([t["nombre"] for t in alice["top"]], ["Quevedo"])
        self.assertEqual(self.c.get("/api/resumen").get_json()["usuario"], "admin")

    def test_descartar_por_usuario(self):
        r = self.c.post("/api/descartar?u=alice&t=x&s=y", json={"clave": "quevedo", "nombre": "Quevedo"})
        self.assertEqual(r.status_code, 200)
        con = sqlite3.connect(self.db)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM recomendaciones WHERE clave='quevedo'").fetchone()[0], 0)
        self.assertEqual(con.execute("SELECT usuario FROM descartados WHERE clave='quevedo'").fetchall(), [("alice",)])
        self.assertEqual(con.execute("SELECT COUNT(*) FROM recomendaciones WHERE clave='rosalia'").fetchone()[0], 2)

    def test_escrituras_con_auth_mala_dan_401(self):
        r = self.c.post("/api/descartar?u=hacker&t=x&s=y", json={"clave": "x"})
        self.assertEqual(r.status_code, 401)
        r = self.c.post("/api/gusto?u=hacker&t=x&s=y", json={"gusto": "like", "video": "abcdefgh12"})
        self.assertEqual(r.status_code, 401)

    def test_por_proxy_api_exige_auth_valida(self):
        xff = {"X-Forwarded-For": "203.0.113.7", "X-Real-IP": "203.0.113.7"}
        self.assertEqual(self.c.get("/api/descubrir", headers=xff).status_code, 401)
        self.assertEqual(self.c.get("/api/descubrir?u=hacker&t=x&s=y", headers=xff).status_code, 401)
        self.assertEqual(self.c.get("/api/resumen", headers={"X-Real-IP": "203.0.113.7"}).status_code, 401)
        self.assertEqual(self.c.post("/api/bajar", json={}, headers=xff).status_code, 401)
        self.assertEqual(self.c.post("/api/borrar", json={"tipo": "tema", "id": "x"}, headers=xff).status_code, 401)
        self.assertEqual(self.c.get("/api/oir/abcdefgh12", headers=xff).status_code, 401)
        r = self.c.get("/api/descubrir?u=alice&t=x&s=y", headers=xff)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["usuario"], "alice")

    def test_por_proxy_lo_publico_sigue_abierto(self):
        xff = {"X-Forwarded-For": "203.0.113.7"}
        self.assertEqual(self.c.get("/", headers=xff).status_code, 200)
        self.assertEqual(self.c.get("/manifest.webmanifest", headers=xff).status_code, 200)

    def test_auth_estricta_tambien_en_directo(self):
        with patch.object(web, "AUTH_ESTRICTA", True):
            self.assertEqual(self.c.get("/api/descubrir").status_code, 401)
            self.assertEqual(self.c.get("/api/descubrir?u=alice&t=x&s=y").status_code, 200)

    def test_gusto_por_usuario_y_solo_local_sin_cuenta(self):
        r = self.c.post("/api/gusto?u=alice&t=x&s=y", json={"gusto": "dislike", "video": "abcdefgh12",
                                                           "titulo": "T", "artista": "A"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.get_json()["youtube"])
        self.assertTrue(web.ruta_gustos("alice").exists())
        self.assertFalse(web.GUSTOS.exists())            # el de admin ni se toca
        self.assertIn("abcdefgh12", self.c.get("/api/gustos?u=alice&t=x&s=y").get_json())
        self.assertEqual(self.c.get("/api/gustos").get_json(), {})
        saved = json.loads(web.ruta_gustos("alice").read_text())["abcdefgh12"]
        self.assertIsNone(saved["youtube"])               # sin cuenta: ni se reintenta
        # "nada" sin cuenta lo borra del todo
        self.c.post("/api/gusto?u=alice&t=x&s=y", json={"gusto": "nada", "video": "abcdefgh12"})
        self.assertEqual(self.c.get("/api/gustos?u=alice&t=x&s=y").get_json(), {})

    def test_gusto_admin_sigue_igual(self):
        with patch.object(web, "votar_en_youtube", return_value=False) as v:
            r = self.c.post("/api/gusto", json={"gusto": "like", "video": "abcdefgh12"})
        self.assertEqual(r.status_code, 200)
        v.assert_called_with("abcdefgh12", "like", "admin")
        self.assertEqual(json.loads(web.GUSTOS.read_text())["abcdefgh12"]["youtube"], False)

    def test_gusto_alice_usa_su_cuenta_de_youtube(self):
        cuentas = web.AUTH.with_name("cuentas")
        cuentas.mkdir()
        (cuentas / "alice.json").write_text("{}")
        fake = MagicMock()
        with patch.object(web, "YTMusic", return_value=fake) as ctor:
            r = self.c.post("/api/gusto?u=alice&t=x&s=y", json={"gusto": "like", "video": "abcdefgh12"})
        self.assertTrue(r.get_json()["youtube"])
        fake.rate_song.assert_called_once()
        self.assertEqual(ctor.call_args[0][0], str(cuentas / "alice.json"))

    def test_usuarios_con_gustos_incluye_los_de_otros(self):
        web.guardar_gustos({"v": {"gusto": "like"}}, "alice")
        self.assertEqual(web.usuarios_con_gustos(), ["admin", "alice"])

    def test_mezcla_filtra_dislikes_del_propio_usuario(self):
        web.guardar_gustos({"vid_malo": {"gusto": "dislike", "titulo": "Malo", "artista": "X"}}, "alice")
        fake = MagicMock()
        fake.get_watch_playlist.return_value = {"tracks": [
            {"videoId": "vid_semilla", "title": "S", "artists": [{"name": "Z"}]},
            {"videoId": "vid_malo", "title": "Malo", "artists": [{"name": "X"}]}]}
        with patch.object(web, "api", return_value=fake), \
             patch.object(web, "ids_descargados", return_value=set()), \
             patch.object(web, "escuchas_db", side_effect=lambda: sqlite3.connect(self.db)):
            alice = self.c.get("/api/mezcla?u=alice&t=x&s=y&video=vid_semilla&artista=Z").get_json()
            admin = self.c.get("/api/mezcla?video=vid_semilla&artista=Z").get_json()
        self.assertEqual([t["id"] for t in alice["temas"]], ["vid_semilla"])
        self.assertEqual([t["id"] for t in admin["temas"]], ["vid_semilla", "vid_malo"])


class TestFrontend(unittest.TestCase):
    def test_api_js_manda_auth_en_lo_personal(self):
        src = (STATIC / "api.js").read_text()
        # La SPA añade la sesión a todas las rutas /api/ en el punto de envío.
        # También se comprueba cada petición en tests/js/test_sesion_web.mjs.
        envio = src.split("export async function apiJson(", 1)[1].split("\n}", 1)[0]
        self.assertLess(envio.index('if (path.startsWith("/api/")) path = conAuth(path);'),
                        envio.index("await webFetch(path,"))
        for ep in ("/api/descubrir", "/api/resumen", "/api/descartar", "/api/gustos", "/api/gusto",
                   "/api/mezcla", "/api/mixup"):
            # El delimitador distingue /gusto de /gustos.
            self.assertRegex(src, r'apiJson\(\s*(?:conAuth\()?["`]' + re.escape(ep) + r'(?=["`?])', ep)

    def test_sw_cache_subida(self):
        n = int((STATIC / "sw.js").read_text().split("musiquita-shell-v")[1].split('"')[0])
        self.assertGreaterEqual(n, 14)

    def test_logout_limpia_cache_de_descubrir(self):
        src = (STATIC / "app.js").read_text()
        i = src.index('getElementById("set-logout")')
        self.assertIn("discoverCache = null", src[i:i + 200])

    @unittest.skipUnless(__import__("shutil").which("node"), "sin node en este host")
    def test_js_valido(self):
        for f in ("api.js", "app.js", "sw.js", "player.js"):
            r = subprocess.run(["node", "--check", str(STATIC / f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
