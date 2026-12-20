"""Fixes de la revision dual 2026-12-06 (importacion y por-usuario)."""
import importlib.machinery
import importlib.util
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

WEB_DIR = os.environ.get("YTM_WEB_DIR", os.environ.get("YTM_DIR", str(__import__("pathlib").Path(__file__).resolve().parent.parent)))
IMPORT_BIN = os.environ.get("YTM_IMPORT_BIN", str(__import__("pathlib").Path(__file__).resolve().parent.parent / "bin" / "ytm-import"))
sys.path.insert(0, WEB_DIR)
import porusuario  # noqa: E402
import web  # noqa: E402

_l = importlib.machinery.SourceFileLoader("ytm_import_fix", IMPORT_BIN)
_s = importlib.util.spec_from_loader("ytm_import_fix", _l)
yi = importlib.util.module_from_spec(_s)
_l.exec_module(yi)

URL_YT = "https://music.youtube.com/playlist?list=PLabcdefghijkLMN_-12"


def csv_tmp(texto):
    f = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8")
    f.write(texto)
    f.close()
    return f.name


class TestCsvIdPrioridad(unittest.TestCase):
    def test_id_valido_en_fila_con_titulo(self):
        ruta = csv_tmp("Video ID,Title,Artist\nabcdefghijk,Hola,Pepe\nbad,Adios,Ana\n,Otro,Z\n")
        filas = yi.leer_csv(ruta)
        self.assertEqual(filas[0]["id"], "abcdefghijk")
        self.assertEqual(filas[0]["titulo"], "Hola")
        self.assertNotIn("id", filas[1])          # id invalido: se busca por titulo
        self.assertNotIn("id", filas[2])
        os.unlink(ruta)

    def test_modo_csv_usa_el_id_sin_buscar(self):
        ruta = csv_tmp("Video ID,Title,Artist\nabcdefghijk,Hola,Pepe\nzzzzzzzzzzz,Adios,Ana\n")
        informe = Path(tempfile.mkdtemp()) / "i.json"
        pista = {"id": "x", "titulo": "Hola", "artistas": [], "artista": "Pepe"}
        with patch.dict(os.environ, {"YTM_INFORME": str(informe)}), \
             patch.object(yi, "pista_suelta", return_value=pista) as ps, \
             patch.object(yi, "_yt_anon", side_effect=AssertionError("no debe buscar")), \
             patch.object(yi, "bajar", return_value="/x.opus"), patch.object(yi, "escribir_m3u"), \
             patch.object(yi, "avisar_lista"):
            yi.modo_csv(MagicMock(), {}, ruta, "L")
        self.assertEqual(ps.call_count, 2)
        self.assertEqual(len(json.loads(informe.read_text())["encontrados"]), 2)


class TestNormalizarUnicode(unittest.TestCase):
    def test_conserva_no_ascii(self):
        self.assertEqual(yi._norm_cmp("夜に駆ける"), "夜に駆ける")
        self.assertEqual(yi._norm_cmp("Дорога (feat. X)"), "дорога")
        self.assertEqual(yi._norm_cmp("Canción ÑANDÚ"), "cancion nandu")
        self.assertNotEqual(yi._norm_cmp("が"), yi._norm_cmp("か"))

    def test_candidato_japones_seguro(self):
        cand = {"videoId": "v", "title": "夜に駆ける", "artists": [{"name": "YOASOBI"}], "duration_seconds": 260}
        p = yi.puntuar_candidato(cand, "夜に駆ける", ["YOASOBI"], 260)
        self.assertGreaterEqual(p, yi.UMBRAL_SEGURO)

    def test_titulos_japoneses_distintos_no_empatan(self):
        cand = {"videoId": "v", "title": "怪物", "artists": [{"name": "YOASOBI"}], "duration_seconds": 200}
        self.assertLess(yi.puntuar_candidato(cand, "夜に駆ける", ["YOASOBI"], 260), yi.UMBRAL_DUDOSO)


class TestErrorRed(unittest.TestCase):
    def test_busqueda_que_falla_es_error_no_no_encontrado(self):
        api = MagicMock()
        api.search.side_effect = RuntimeError("timeout")
        cand, _, estado = yi.buscar_fila(api, {"titulo": "T", "artista": "A", "artistas": ["A"]})
        self.assertIsNone(cand)
        self.assertEqual(estado, "error")

    def test_sin_resultados_sin_fallo_sigue_siendo_no(self):
        api = MagicMock()
        api.search.return_value = []
        self.assertEqual(yi.buscar_fila(api, {"titulo": "T", "artista": "A", "artistas": ["A"]})[2], "no")

    def test_informe_separa_errores(self):
        ruta = csv_tmp("Track Name,Artist Name(s)\nCosa,Alguien\n")
        informe = Path(tempfile.mkdtemp()) / "i.json"
        api = MagicMock()
        api.search.side_effect = RuntimeError("red caida")
        with patch.dict(os.environ, {"YTM_INFORME": str(informe)}), \
             patch.object(yi, "_yt_anon", return_value=api), \
             patch.object(yi, "bajar", return_value="/x"), patch.object(yi, "escribir_m3u"), \
             patch.object(yi, "avisar_lista"):
            yi.modo_csv(MagicMock(), {}, ruta, "L")
        datos = json.loads(informe.read_text())
        self.assertEqual(datos["errores"], ["Cosa — Alguien"])
        self.assertEqual(datos["no_encontrados"], [])
        self.assertEqual(web.leer_informe(str(informe))["n_errores"], 1)


class TestProgreso(unittest.TestCase):
    def test_regex_no_cuenta_dudosos(self):
        m = web._FILA_SIN_TEMA.match
        self.assertTrue(m("   ? no encontrado: A — B"))
        self.assertTrue(m("   ! error de red/API, reintentable: A"))
        self.assertFalse(m("   ? dudoso: A  ->  B"))

    def test_hechos_no_supera_total(self):
        d = tempfile.mkdtemp()
        script = Path(d) / "fake"
        script.write_text("#!/bin/sh\necho \">> 'x': 3 temas\"\necho '   ? dudoso: a -> b'\necho '+ a'\n"
                          "echo '   ? no encontrado: c'\necho '= d'\necho '+ extra'\n")
        script.chmod(0o755)
        with patch.object(web, "YTM_IMPORT", str(script)):
            with web.trabajos_lock:
                web.trabajos.clear()
            with web.app.app_context():
                web.encolar("lista", "PLprogresoXXXX", {"titulo": "p"}, importar=True)
            t = None
            for _ in range(100):
                with web.trabajos_lock:
                    t = web.trabajos[0]
                    if t["estado"] in ("listo", "error"):
                        break
                time.sleep(0.1)
            self.assertEqual(t["total"], 3)
            self.assertEqual(t["hechos"], 3)
            with web.trabajos_lock:
                web.trabajos.clear()


class TestTopeImportaciones(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        with web.trabajos_lock:
            web.trabajos.clear()

    def tearDown(self):
        self.tmp.cleanup()
        with web.trabajos_lock:
            web.trabajos.clear()

    def post(self):
        return web.app.test_client().post("/api/importar", json={"url": URL_YT})

    def test_demasiados_ficheros_429(self):
        for i in range(web.MAX_IMPORT_CSV):
            (Path(self.tmp.name) / f"{i}.csv").write_text("x")
        with patch.object(web, "IMPORTAR_DIR", Path(self.tmp.name)):
            self.assertEqual(self.post().status_code, 429)

    def test_demasiados_bytes_429(self):
        (Path(self.tmp.name) / "a.csv").write_text("x" * 100)
        with patch.object(web, "IMPORTAR_DIR", Path(self.tmp.name)), patch.object(web, "MAX_IMPORT_BYTES", 50):
            self.assertEqual(self.post().status_code, 429)

    def test_demasiadas_activas_429(self):
        with web.trabajos_lock:
            for i in range(web.MAX_IMPORT_PENDIENTES):
                web.trabajos.append({"importar": True, "estado": "en cola", "ref": str(i), "id": str(i)})
        with patch.object(web, "IMPORTAR_DIR", Path(self.tmp.name)):
            self.assertEqual(self.post().status_code, 429)

    def test_normal_pasa(self):
        with patch.object(web, "IMPORTAR_DIR", Path(self.tmp.name)):
            self.assertIsNone(web.tope_importaciones())


class TestAvisoTruncado(unittest.TestCase):
    def test_deezer_1500_avisa(self):
        filas = [{"titulo": f"t{i}", "artista": "a", "album": "", "dur": 1, "isrc": ""}
                 for i in range(web.MAX_FILAS_DEEZER)]
        tmp = tempfile.TemporaryDirectory()
        with patch.object(web, "IMPORTAR_DIR", Path(tmp.name)), patch.object(web, "cola", web.queue.Queue()), \
             patch.object(web, "deezer_playlist", return_value=("Larga", filas)):
            with web.trabajos_lock:
                web.trabajos.clear()
            r = web.app.test_client().post("/api/importar", json={"url": "https://www.deezer.com/es/playlist/12"})
            self.assertEqual(r.status_code, 200)
            self.assertIn("1500", r.get_json()["aviso"])
            self.assertIn("1500", web.trabajos[0]["aviso"])
            with web.trabajos_lock:
                web.trabajos.clear()
        tmp.cleanup()

    def test_corta_sin_aviso(self):
        self.assertEqual(web.aviso_truncado(10), "")


class TestMigrarAtomico(unittest.TestCase):
    CREA_VIEJA = "CREATE TABLE descartados(clave TEXT PRIMARY KEY, nombre TEXT, ts INTEGER)"

    def test_fallo_a_mitad_deja_la_tabla_como_estaba(self):
        con = sqlite3.connect(":memory:")
        con.execute(self.CREA_VIEJA)
        con.execute("INSERT INTO descartados VALUES('a','A',1)")
        con.commit()
        with self.assertRaises(sqlite3.Error):
            porusuario._migrar(con, "descartados", "CREATE TABLE nope(", "clave,nombre,ts")
        self.assertEqual(porusuario.columnas(con, "descartados"), ["clave", "nombre", "ts"])
        self.assertFalse(porusuario._existe(con, "descartados_viejo"))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM descartados").fetchone()[0], 1)

    def test_recupera_si_quedo_viejo_sin_tabla_nueva(self):
        con = sqlite3.connect(":memory:")
        con.execute(self.CREA_VIEJA.replace("descartados", "descartados_viejo"))
        con.execute("INSERT INTO descartados_viejo VALUES('a','A',1)")
        con.commit()
        porusuario.asegurar_esquema(con)
        self.assertFalse(porusuario._existe(con, "descartados_viejo"))
        self.assertEqual(con.execute("SELECT usuario,clave FROM descartados").fetchall(), [("admin", "a")])

    def test_recupera_si_quedaron_ambas(self):
        con = sqlite3.connect(":memory:")
        con.execute(porusuario._DESC)
        con.execute("INSERT INTO descartados VALUES('alice','b','B',2)")
        con.execute(self.CREA_VIEJA.replace("descartados", "descartados_viejo"))
        con.execute("INSERT INTO descartados_viejo VALUES('a','A',1)")
        con.commit()
        porusuario.asegurar_esquema(con)
        self.assertFalse(porusuario._existe(con, "descartados_viejo"))
        self.assertEqual(sorted(con.execute("SELECT usuario,clave FROM descartados").fetchall()),
                         [("admin", "a"), ("alice", "b")])

    def test_migracion_normal_idempotente(self):
        con = sqlite3.connect(":memory:")
        con.execute(self.CREA_VIEJA)
        con.execute("INSERT INTO descartados VALUES('a','A',1)")
        con.commit()
        porusuario.asegurar_esquema(con)
        porusuario.asegurar_esquema(con)
        self.assertEqual(con.execute("SELECT usuario,clave FROM descartados").fetchall(), [("admin", "a")])


class TestNovedadesPriorizaAntesDelLimite(unittest.TestCase):
    def setUp(self):
        import test_porusuario as tp
        self.base = tp.TestWeb
        self.verificar = self.base.verificar
        self.base.setUp(self)
        con = sqlite3.connect(self.db)
        con.executemany("INSERT INTO novedades VALUES(?,?,?,?,?,?,?,?,?,?)", [
            (f"r|{i}", f"Rapero {i}", f"D{i}", "2026", f"br{i}", "", "album", 10, "rap", 1) for i in range(150)])
        con.commit()
        con.close()

    def tearDown(self):
        self.base.tearDown(self)

    def test_artista_del_usuario_fuera_del_top100_sube(self):
        nov = self.c.get("/api/descubrir?u=alice&t=x&s=y").get_json()["novedades"]
        self.assertEqual(len(nov), 100)
        self.assertEqual(nov[0]["artista"], "Jesse & Joy")
        self.assertTrue(nov[0]["tuyo"])
