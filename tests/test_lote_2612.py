"""Tests del lote 2026-12-26: WAL en escuchas.db, freno Last.fm 403 Pro + iTunes/Deezer,
penalizacion de dislikes/descartados, rutas multi-biblioteca en ytm-generos, pool HTTPS y radio en Descubrir."""
import importlib.machinery
import importlib.util
import json
import os
import pathlib
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cuentayt  # noqa: E402
import porusuario  # noqa: E402
import web_session  # noqa: E402


def _cargar_script(nombre, ruta):
    loader = importlib.machinery.SourceFileLoader(nombre, str(ruta))
    spec = importlib.util.spec_from_loader(nombre, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class TestWalYPool(unittest.TestCase):
    def test_abrir_escuchas_activa_wal_y_busy_timeout(self):
        with tempfile.TemporaryDirectory() as d:
            db = pathlib.Path(d) / "sub" / "escuchas.db"
            con = porusuario.abrir_escuchas(db, timeout=12)
            try:
                modo = con.execute("PRAGMA journal_mode").fetchone()[0].lower()
                espera = con.execute("PRAGMA busy_timeout").fetchone()[0]
                self.assertEqual(modo, "wal")
                self.assertEqual(espera, 12000)
                con.execute("CREATE TABLE t(x INT)")
                con.commit()
                ro = porusuario.abrir_escuchas(db, solo_lectura=True, timeout=8)
                try:
                    self.assertEqual(ro.execute("PRAGMA busy_timeout").fetchone()[0], 8000)
                    self.assertEqual(ro.execute("SELECT COUNT(*) FROM t").fetchone()[0], 0)
                finally:
                    ro.close()
            finally:
                con.close()

    def test_sesion_yt_amplia_pool_https(self):
        import requests
        s = cuentayt.sesion_yt()
        try:
            ad = s.get_adapter("https://music.youtube.com")
            self.assertGreaterEqual(ad._pool_maxsize, 32)
        finally:
            s.close()
        falso_yt = type("FakeYT", (), {"_session": requests.Session()})()
        try:
            cuentayt.ampliar_pool(falso_yt, pool=32)
            self.assertGreaterEqual(falso_yt._session.get_adapter("https://music.youtube.com")._pool_maxsize, 32)
        finally:
            falso_yt._session.close()


class TestLastfmCatalogoYDislikes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        self.rec = _cargar_script("ytm_rec_2612", ROOT / "bin" / "ytm-recomendar")
        self.rec.DB = self.dir / "escuchas.db"
        self.rec.NAVIDROME = ""
        self.rec._LASTFM_SIN_PRO.clear()
        self.rec._ITUNES_BLOQUEADO = False
        self.con = self.rec.abrir()

    def tearDown(self):
        self.con.close()
        self.rec._LASTFM_SIN_PRO.clear()
        self.rec._ITUNES_BLOQUEADO = False
        self.tmp.cleanup()

    def test_lastfm_403_error_33_corta_repeticiones(self):
        resp = MagicMock()
        resp.status_code = 403
        resp.json.return_value = {"error": 33, "message": "Pro Required"}
        with patch.object(self.rec.requests, "get", return_value=resp) as mget:
            r1 = self.rec.lastfm(self.con, "clave", "artist.gettoptags", artist="A")
            r2 = self.rec.lastfm(self.con, "clave", "artist.gettoptags", artist="B")
        self.assertIsInstance(r1, self.rec.Fallo)
        self.assertIsInstance(r2, self.rec.Fallo)
        self.assertEqual(mget.call_count, 1)
        self.assertIn("artist.gettoptags", self.rec._LASTFM_SIN_PRO)

    def test_genero_de_cae_a_itunes_y_afina_latino_con_deezer(self):
        def fake_get(url, params=None, **kwargs):
            r = MagicMock()
            r.raise_for_status.return_value = None
            if "audioscrobbler" in url:
                r.status_code = 403
                r.json.return_value = {"error": 33, "message": "Pro Required"}
                return r
            r.status_code = 200
            if "itunes.apple.com" in url:
                term = (params or {}).get("term")
                if term == "Nani Cortés":
                    r.json.return_value = {"results": [{"artistName": "Nani Cortés", "primaryGenreName": "Flamenco"}]}
                elif term == "Quevedo":
                    r.json.return_value = {"results": [{"artistName": "Quevedo", "primaryGenreName": "Música latina"}]}
                else:
                    r.json.return_value = {"results": []}
                return r
            if "api.deezer.com/search/artist" in url:
                q = (params or {}).get("q")
                if q == "Quevedo":
                    r.json.return_value = {"data": [{"id": 99, "name": "Quevedo"}]}
                else:
                    r.json.return_value = {"data": []}
                return r
            if "api.deezer.com/artist/99/albums" in url:
                r.json.return_value = {"data": [{"genre_id": 122}, {"genre_id": 122}]}
                return r
            raise AssertionError(f"URL inesperada: {url}")

        with patch.object(self.rec.requests, "get", side_effect=fake_get):
            self.assertEqual(self.rec.genero_de(self.con, "k", "Nani Cortés"), "flamenco")
            self.assertEqual(self.rec.genero_de(self.con, "k", "Quevedo"), "reggaeton")

        guardados = dict(self.con.execute("SELECT artista, genero FROM generos").fetchall())
        self.assertEqual(guardados["Nani Cortés"], "flamenco")
        self.assertEqual(guardados["Quevedo"], "reggaeton")

        # Si iTunes devuelve 429 y Deezer devuelve HTTP 200 con {"error": ...} por cuota, NO cachea 'otros'
        def fake_quota(url, params=None, **kwargs):
            r = MagicMock()
            r.raise_for_status.return_value = None
            if "itunes.apple.com" in url:
                r.status_code = 429
                r.json.return_value = {}
            else:
                r.status_code = 200
                r.json.return_value = {"error": {"code": 4, "message": "Quota limit exceeded"}}
            return r

        with patch.object(self.rec.requests, "get", side_effect=fake_quota):
            self.assertEqual(self.rec.genero_de(self.con, "k", "Artista Limitado"), "otros")
        self.assertIsNone(self.con.execute("SELECT 1 FROM generos WHERE artista='Artista Limitado'").fetchone())

    def test_semillas_y_similares_penalizan_dislikes_y_descartados(self):
        self.con.executemany(
            "INSERT INTO escuchas(ts, usuario, artistas, titulo, fuente) VALUES(?,?,?,?,?)",
            [
                (10_000, "alice", "Artista Bueno", "T1", "stream"),
                (10_100, "alice", "Artista Pesado", "T2", "stream"),
                (10_200, "alice", "Artista Descartado", "T3", "stream"),
            ],
        )
        self.con.execute(
            "INSERT INTO descartados(usuario, clave, nombre, ts) VALUES('alice', 'artistadescartado', 'Artista Descartado', 1)"
        )
        self.con.commit()
        (self.dir / "gustos-alice.json").write_text(
            json.dumps({
                "v1": {"gusto": "dislike", "artista": "Artista Pesado", "titulo": "T2"},
                "v2": {"gusto": "dislike", "artista": "Candidato Odioso", "titulo": "X1"},
                "v3": {"gusto": "dislike", "artista": "Candidato Odioso", "titulo": "X2"},
                "v4": {"gusto": "like", "artista": "Favorito Extra", "titulo": "L1"},
            }),
            encoding="utf-8",
        )
        sem = self.rec.semillas(self.con, "alice")
        self.assertIn("Artista Bueno", sem)
        self.assertIn("Favorito Extra", sem)
        self.assertNotIn("Artista Pesado", sem)
        self.assertNotIn("Artista Descartado", sem)

        with patch.object(self.rec, "lastfm", return_value=self.rec.Fallo()), \
             patch.object(self.rec, "relacionados_yt", return_value=[
                 {"name": "Candidato Odioso", "match": 0.9, "url": ""},
                 {"name": "Candidato Limpio", "match": 0.7, "url": ""},
             ]), \
             patch.object(self.rec, "fotos_de", return_value={}), \
             patch.object(self.rec, "genero_de", return_value="pop"):
            self.rec.similares_de(self.con, None, set(), "alice")
        recs = [r[0] for r in self.con.execute("SELECT nombre FROM recomendaciones WHERE usuario='alice'")]
        self.assertEqual(recs, ["Candidato Limpio"])


class TestGenerosMultiBiblioteca(unittest.TestCase):
    def test_escribir_tags_usa_library_path_de_cada_biblioteca(self):
        import mutagen

        with tempfile.TemporaryDirectory() as d:
            raiz = pathlib.Path(d)
            bib1 = raiz / "biblioteca"
            bib2 = raiz / "lulu"
            (bib1 / "ToteKing").mkdir(parents=True)
            (bib2 / "Prince Royce").mkdir(parents=True)
            f1 = bib1 / "ToteKing" / "a.flac"
            f2 = bib2 / "Prince Royce" / "b.flac"
            # Cabecera FLAC STREAMINFO minima valida (34 bytes) para lectura/escritura Vorbis en mutagen
            streaminfo = (
                b"fLaC\x80\x00\x00\x22"
                + (4096).to_bytes(2, "big")
                + (4096).to_bytes(2, "big")
                + (0).to_bytes(3, "big")
                + (0).to_bytes(3, "big")
                + ((44100 << 44) | (1 << 41) | (15 << 36)).to_bytes(8, "big")
                + b"\x00" * 16
            )
            for f in (f1, f2):
                f.write_bytes(streaminfo)

            nav_db = raiz / "nav.db"
            nav = sqlite3.connect(nav_db)
            nav.executescript(f"""
                CREATE TABLE library(id INTEGER PRIMARY KEY, path TEXT);
                CREATE TABLE media_file(id TEXT, path TEXT, artist TEXT, library_id INT, missing INT DEFAULT 0);
                INSERT INTO library VALUES(1, '{bib1}'), (2, '{bib2}');
                INSERT INTO media_file VALUES
                    ('1', 'ToteKing/a.flac', 'ToteKing', 1, 0),
                    ('2', 'Prince Royce/b.flac', 'Prince Royce', 2, 0),
                    ('3', 'Fantasma/no.flac', 'Prince Royce', 2, 0);
            """)
            nav.commit()
            nav.close()

            gen = _cargar_script("ytm_gen_2612", ROOT / "bin" / "ytm-generos")
            gen.MUSICA = bib1
            gen.LOG_TAGS = raiz / "generos-escritos.tsv"
            gen.rec.NAVIDROME = f"file:{nav_db}?mode=ro"

            esc = porusuario.abrir_escuchas(raiz / "esc.db")
            try:
                esc.execute("CREATE TABLE generos(artista TEXT PRIMARY KEY, genero TEXT, ts INT)")
                esc.executemany(
                    "INSERT INTO generos VALUES(?,?,1)",
                    [("ToteKing", "rap"), ("Prince Royce", "bachata")],
                )
                esc.commit()
                gen.escribir_tags(esc)
            finally:
                esc.close()

            self.assertEqual(mutagen.File(f1).tags.get("genre"), ["Hip-Hop"])
            self.assertEqual(mutagen.File(f2).tags.get("genre"), ["Bachata"])


class TestFrontendRadioDescubrir(unittest.TestCase):
    def test_version_assets_y_botones_radio_descubrir(self):
        self.assertEqual(web_session.VERSION, "v58")
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        sw = (ROOT / "static" / "sw.js").read_text(encoding="utf-8")
        app_js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        player_js = (ROOT / "static" / "player.js").read_text(encoding="utf-8")
        self.assertIn('/static/v58/app.js', html)
        self.assertIn('id="btn-radio-preview"', html)
        self.assertIn('musiquita-shell-v58', sw)
        self.assertIn("data-nov-radio", app_js)
        self.assertIn("data-sim-radio", app_js)
        self.assertIn("export async function startRadioFromPreview", player_js)


if __name__ == "__main__":
    unittest.main()
