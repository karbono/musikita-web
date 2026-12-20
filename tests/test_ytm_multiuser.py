"""Tests de la cuenta secundaria (alice) de ytm-import: --cuenta, .m3u vs Subsonic, ids por ruta."""
import importlib.machinery, importlib.util, os, sqlite3, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

loader = importlib.machinery.SourceFileLoader("ytm_import_l", str(__import__("pathlib").Path(__file__).resolve().parent.parent / "bin" / "ytm-import"))
spec = importlib.util.spec_from_loader("ytm_import_l", loader)
yi = importlib.util.module_from_spec(spec)
loader.exec_module(yi)


class TestCuenta(unittest.TestCase):
    def setUp(self):
        self._auth, self._cuenta = yi.AUTH, yi.CUENTA
        self._rutas = (yi.MUSIC, yi.PLDIR, yi.INDEX)
        yi.PENDIENTES.clear(); yi.ESTRELLAS.clear()

    def tearDown(self):
        yi.AUTH, yi.CUENTA = self._auth, self._cuenta
        yi.MUSIC, yi.PLDIR, yi.INDEX = self._rutas
        yi.PENDIENTES.clear(); yi.ESTRELLAS.clear()

    def test_sin_cuenta_igual_que_antes(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("YTM_CUENTA", None)
            resto = yi.configurar_cuenta(["megusta", "10"])
        self.assertEqual(resto, ["megusta", "10"])
        self.assertEqual(yi.CUENTA, "")
        self.assertEqual(str(yi.AUTH), "/etc/musikita/auth.json")
        self.assertEqual(yi.nombre_lista("Me gusta"), "Me gusta")

    def test_flag_cuenta(self):
        resto = yi.configurar_cuenta(["--cuenta", "alice", "megusta"])
        self.assertEqual(resto, ["megusta"])
        self.assertEqual(yi.CUENTA, "alice")
        self.assertEqual(str(yi.AUTH), "/etc/musikita/auth-alice.json")
        self.assertEqual(yi.nombre_lista("Me gusta"), "Me gusta (YouTube)")
        self.assertEqual(yi.nombre_lista("Historial"), "Historial YouTube")

    def test_env_cuenta_y_validacion(self):
        with patch.dict(os.environ, {"YTM_CUENTA": "alice"}):
            yi.configurar_cuenta(["historial"])
        self.assertEqual(yi.CUENTA, "alice")
        with self.assertRaises(SystemExit):
            yi.configurar_cuenta(["--cuenta", "../x", "historial"])

    def test_escribir_m3u_con_cuenta_no_escribe_fichero(self):
        yi.CUENTA = "alice"
        with tempfile.TemporaryDirectory() as d, patch.object(yi, "PLDIR", Path(d)):
            yi.escribir_m3u("Prueba", [Path("/x/a.opus"), None])
            self.assertEqual(list(Path(d).iterdir()), [])
        self.assertEqual(yi.PENDIENTES, [("Prueba", [Path("/x/a.opus")])])

    def test_escribir_m3u_sin_cuenta_escribe(self):
        yi.CUENTA = ""
        with tempfile.TemporaryDirectory() as d, patch.object(yi, "PLDIR", Path(d)):
            yi.escribir_m3u("Prueba", [Path(d) / "a.opus"])
            self.assertTrue((Path(d) / "Prueba.m3u").exists())
        self.assertEqual(yi.PENDIENTES, [])

    def test_ids_por_ruta(self):
        with tempfile.TemporaryDirectory() as d:
            db = self._bd(d, [("i1", "A/B/1.opus", 0, 1), ("i2", "A/B/2.opus", 1, 1)])
            r1, r2, r3 = (yi.MUSIC / "A/B/1.opus", yi.MUSIC / "A/B/2.opus", yi.MUSIC / "C/3.opus")
            ids = yi.ids_por_ruta([r1, r2, r3], db=db)
        self.assertEqual(ids, {str(r1): "i1"})

    @staticmethod
    def _bd(d, filas):
        db = os.path.join(d, "n.db")
        con = sqlite3.connect(db)
        con.execute("create table library(id integer primary key, path text)")
        con.executemany("insert into library values(?,?)", [(1, "/music"),
                                                            (2, "/music/alice")])
        con.execute("create table media_file(id text, path text, missing int, library_id int)")
        con.executemany("insert into media_file values(?,?,?,?)", filas)
        con.commit(); con.close()
        return db

    # ---- una biblioteca por cuenta ----
    def test_destino_por_cuenta(self):
        t = {"id": "v", "albumartista": "Mr. Don", "album": "Bachata y Pandemia", "titulo": "Tema", "pista": 3}
        yi.configurar_cuenta([])
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("YTM_CUENTA", None)
            yi.configurar_cuenta([])
        self.assertEqual(str(yi.destino(t)), "/music/Mr. Don/Bachata y Pandemia/03 - Tema")
        yi.configurar_cuenta(["--cuenta", "alice", "megusta"])
        self.assertEqual(str(yi.destino(t)), "/music/alice/Mr. Don/Bachata y Pandemia/03 - Tema")
        self.assertEqual(str(yi.MUSIC), "/music/alice")
        self.assertEqual(str(yi.INDEX), "/var/lib/musikita/index-alice.tsv")

    def test_admin_explicito_usa_la_comun(self):
        yi.configurar_cuenta(["--cuenta", "admin", "x"])
        self.assertEqual(yi.CUENTA, "")
        self.assertEqual(yi.MUSIC, yi.MUSIC_BASE)
        self.assertEqual(yi.INDEX, yi.INDEX_BASE)

    def test_env_cuenta_cambia_destino(self):
        with patch.dict(os.environ, {"YTM_CUENTA": "alice"}):
            yi.configurar_cuenta(["historial"])
        self.assertEqual(yi.MUSIC, Path("/music/alice"))

    def test_indice_cuenta_ve_la_comun_pero_escribe_en_la_suya(self):
        with tempfile.TemporaryDirectory() as d:
            base, suyo = Path(d) / "index.tsv", Path(d) / "index-alice.tsv"
            base.write_text("a\t/b/a.opus\nc\t/b/c.opus\n")
            suyo.write_text("c\t/l/c.opus\nd\t/l/d.opus\n")
            with patch.object(yi, "INDEX_BASE", base), patch.object(yi, "INDEX", suyo):
                m = yi.indice()
                yi.apuntar("e", "/l/e.opus")
            self.assertEqual(m, {"a": "/b/a.opus", "c": "/l/c.opus", "d": "/l/d.opus"})
            self.assertIn("e\t/l/e.opus", suyo.read_text())
            self.assertNotIn("/l/e.opus", base.read_text())
            with patch.object(yi, "INDEX_BASE", base), patch.object(yi, "INDEX", base):
                self.assertEqual(yi.indice(), {"a": "/b/a.opus", "c": "/b/c.opus"})   # admin: no ve la de alice

    def test_ids_por_ruta_busca_en_ambas_bibliotecas(self):
        with tempfile.TemporaryDirectory() as d:
            db = self._bd(d, [("c1", "A/1.opus", 0, 1), ("l1", "A/1.opus", 0, 2), ("l2", "Z/2.opus", 0, 2)])
            yi.configurar_cuenta(["--cuenta", "alice", "x"])
            comun, suya, suya2 = (yi.MUSIC_BASE / "A/1.opus", yi.MUSIC / "A/1.opus", yi.MUSIC / "Z/2.opus")
            ids = yi.ids_por_ruta([comun, suya, suya2], db=db)
        self.assertEqual(ids, {str(comun): "c1", str(suya): "l1", str(suya2): "l2"})

    def test_raiz_de(self):
        with patch.object(yi, "RAIZ_MUSICA", Path("/music")), \
             patch.object(yi, "MUSIC_BASE", Path("/music/biblioteca")):
            yi.configurar_cuenta(["--cuenta", "alice", "x"])
            self.assertEqual(yi.raiz_de("/music/alice/A/b.opus"), Path("/music/alice"))
            self.assertEqual(yi.raiz_de("/music/biblioteca/A/b.opus"), yi.MUSIC_BASE)
            self.assertIsNone(yi.raiz_de("/music/aliceX/a.opus"))
            self.assertIsNone(yi.raiz_de("/otro/a.opus"))

    def test_preparar_cuenta_crea_carpeta_e_indice(self):
        with tempfile.TemporaryDirectory() as d:
            yi.CUENTA = "alice"
            with patch.object(yi, "MUSIC", Path(d) / "alice"), patch.object(yi, "INDEX", Path(d) / "i.tsv"):
                yi.preparar_cuenta()
                self.assertTrue((Path(d) / "alice").is_dir() and (Path(d) / "i.tsv").exists())
            yi.CUENTA = ""
            with patch.object(yi, "MUSIC", Path(d) / "nada"):
                yi.preparar_cuenta()
                self.assertFalse((Path(d) / "nada").exists())


class TestPublicar(unittest.TestCase):
    CONF = {"NAVIDROME_USER": "alice", "NAVIDROME_TOKEN": "t", "NAVIDROME_SALT": "s"}

    def test_crea_si_no_existe(self):
        llamadas = []

        def falso(conf, ep, params=(), timeout=60):
            llamadas.append((ep, list(params)))
            if ep == "getPlaylists":
                nuevo = any(e == "createPlaylist" for e, _ in llamadas)
                return {"playlists": {"playlist": [{"id": "P1", "name": "L", "owner": "alice"}] if nuevo else
                                      [{"id": "X", "name": "L", "owner": "admin"}]}}
            return {}
        with patch.object(yi, "navi_llamar", falso):
            n = yi.navi_publicar_lista(self.CONF, "L", ["a", "b"])
        self.assertEqual(n, 2)
        self.assertEqual(llamadas[1][0], "createPlaylist")  # la de admin con mismo nombre no cuenta

    def test_actualiza_idempotente(self):
        llamadas = []

        def falso(conf, ep, params=(), timeout=60):
            llamadas.append(ep)
            if ep == "getPlaylists":
                return {"playlists": {"playlist": [{"id": "P1", "name": "L", "owner": "alice"}]}}
            if ep == "getPlaylist":
                return {"playlist": {"entry": [{"id": "a"}, {"id": "b"}]}}
            return {}
        with patch.object(yi, "navi_llamar", falso):
            yi.navi_publicar_lista(self.CONF, "L", ["a", "b"])
            self.assertNotIn("updatePlaylist", llamadas)   # igual -> no toca nada
            yi.navi_publicar_lista(self.CONF, "L", ["a", "c"])
        self.assertEqual(llamadas.count("updatePlaylist"), 2)  # quitar + anadir


class TestEscaneo(unittest.TestCase):
    def test_sin_admin_no_revienta(self):
        def falso(conf, ep, params=(), timeout=60):
            raise RuntimeError("startScan: {'code': 50}")
        with patch.object(yi, "navi_llamar", falso):
            self.assertFalse(yi.navi_escanear({"NAVIDROME_USER": "alice"}))


if __name__ == "__main__":
    unittest.main()
