import importlib.machinery
import importlib.util
import json
import os
import py_compile
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

loader = importlib.machinery.SourceFileLoader("ytm_import", os.environ.get("YTM_IMPORT_BIN", str(__import__("pathlib").Path(__file__).resolve().parent.parent / "bin" / "ytm-import")))
spec = importlib.util.spec_from_loader("ytm_import", loader)
yi = importlib.util.module_from_spec(spec)
loader.exec_module(yi)


class TestUnitPureFunctions(unittest.TestCase):
    def test_normalizar_artista_conjunctions_and_aliases(self):
        self.assertEqual(yi.normalizar_artista("& Ibán"), "Ibán")
        self.assertEqual(yi.normalizar_artista("and Hoke"), "Hoke")
        self.assertEqual(yi.normalizar_artista("AND 1010!"), "1010!")
        self.assertEqual(yi.normalizar_artista("y Prok"), "Prok")
        self.assertEqual(yi.normalizar_artista("De La Ossa"), "Delaossa")
        self.assertEqual(yi.normalizar_artista("de la ossa"), "Delaossa")
        self.assertEqual(yi.normalizar_artista("Kase-O"), "Kase.O")
        self.assertEqual(yi.normalizar_artista("Ebano"), "Ébano")
        self.assertEqual(yi.normalizar_artista("& Ebano"), "Ébano")
        self.assertEqual(yi.normalizar_artista("LO-FI BEATS"), "Lo Fi Beats")
        self.assertEqual(yi.normalizar_artista("Lofi Beats"), "Lo Fi Beats")
        self.assertEqual(yi.normalizar_artista("Tote King"), "ToteKing")

    def test_normalizar_artista_edge_cases(self):
        self.assertEqual(yi.normalizar_artista("Yung Beef"), "Yung Beef")
        self.assertEqual(yi.normalizar_artista("Andy & Lucas"), "Andy & Lucas")
        self.assertEqual(yi.normalizar_artista(""), "")
        self.assertEqual(yi.normalizar_artista(None), "")
        self.assertEqual(yi.normalizar_artista("   "), "")

    def test_lista_artistas_deduplicates_and_normalizes(self):
        obj = {
            "artists": [
                {"name": "Dylabossy"},
                {"name": "De La Ossa"},
                {"name": "& Ibán"},
                {"name": "Delaossa"},
                {"name": ""},
            ]
        }
        self.assertEqual(yi.lista_artistas(obj), ["Dylabossy", "Delaossa", "Ibán"])
        self.assertEqual(yi.lista_artistas({}), [])
        self.assertEqual(yi.lista_artistas({"artists": None}), [])

    def test_es_lanzamiento_viejo(self):
        sub = {
            "desde": "2026-10-23",
            "vistos_titulos": ["loquenosquedadeguapos", "amorenlibertad"],
        }
        self.assertTrue(yi.es_lanzamiento_viejo({"titulo": "Otro Disco", "anio": "2024"}, sub))
        self.assertTrue(yi.es_lanzamiento_viejo({"titulo": "Lo Que Soñé", "anio": "2025"}, sub))
        self.assertTrue(yi.es_lanzamiento_viejo({"titulo": "Amor en Libertad", "anio": "2026"}, sub))
        self.assertFalse(yi.es_lanzamiento_viejo({"titulo": "Tema Nuevo 2026", "anio": "2026"}, sub))
        self.assertFalse(yi.es_lanzamiento_viejo({"titulo": "Tema Nuevo 2027", "anio": "2027"}, sub))
        self.assertFalse(yi.es_lanzamiento_viejo({"titulo": "Sin Anio", "anio": ""}, sub))
        self.assertFalse(yi.es_lanzamiento_viejo({"titulo": "Sin Anio", "anio": "Single"}, sub))
        self.assertFalse(yi.es_lanzamiento_viejo({}, {"desde": ""}))


class TestRegressions(unittest.TestCase):
    def test_lanzamientos_completo_preserves_portada_when_full_is_empty(self):
        api = MagicMock()
        api.get_artist.return_value = {
            "name": "Shoda Monkas",
            "albums": {
                "browseId": "MPAD_ALB",
                "params": "PAR_ALB",
                "results": [
                    {"browseId": "MPREb_azbIJR0mbNg", "title": "LO QUE NOS QUEDA DE GUAPOS", "year": "2024"},
                    {"browseId": "MPREb_HTnY94l2yjO", "title": "El Neolandés", "year": "2026"},
                ],
            },
            "singles": {
                "browseId": "MPAD_SNG",
                "params": "PAR_SNG",
                "results": [{"browseId": "MPREb_s1", "title": "Single 1", "year": "2026"}],
            },
        }
        api.get_artist_albums.side_effect = [
            [],
            [
                {"browseId": "MPREb_s1", "title": "Single 1", "year": "2026"},
                {"browseId": "MPREb_s2", "title": "Single 2", "year": "2025"},
            ],
        ]
        nombre, salida = yi.lanzamientos(api, "UCAK2CmrXtQrzz0IoZN3GQLg", completo=True)
        self.assertEqual(nombre, "Shoda Monkas")
        self.assertEqual(
            [d["id"] for d in salida],
            ["MPREb_azbIJR0mbNg", "MPREb_HTnY94l2yjO", "MPREb_s1", "MPREb_s2"],
        )

    def test_revisar_una_skips_rotated_old_releases_and_records_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            subs_file = Path(tmp) / "suscripciones.json"
            lock_file = Path(tmp) / "suscripciones.lock"
            subs_data = [
                {
                    "tipo": "artista",
                    "id": "UC_TEST",
                    "nombre": "TestArtist",
                    "desde": "2026-10-23",
                    "vistos": ["MPREb_old"],
                    "vistos_titulos": ["amorenlibertad"],
                }
            ]
            subs_file.write_text(json.dumps(subs_data))
            api = MagicMock()
            with patch.object(yi, "SUBS", subs_file), \
                 patch.object(yi, "SUBS_LOCK", lock_file), \
                 patch.object(yi, "lanzamientos", return_value=(
                     "TestArtist",
                     [
                         {"id": "MPREb_rotated_2024", "titulo": "Disco 2024", "anio": "2024"},
                         {"id": "MPREb_rotated_seen", "titulo": "Amor en Libertad", "anio": "2026"},
                         {"id": "MPREb_brand_new", "titulo": "Cancion Nueva", "anio": "2026"},
                     ],
                 )), \
                 patch.object(yi, "bajar_album", return_value=True) as mock_bajar:
                yi.revisar_una(api, {}, "UC_TEST", completo=False)
                mock_bajar.assert_called_once_with(
                    api, {}, "MPREb_brand_new", prefijo="Nuevo de TestArtist: ", icono="🔔"
                )
            updated = json.loads(subs_file.read_text())[0]
            self.assertIn("MPREb_rotated_2024", updated["vistos"])
            self.assertIn("MPREb_rotated_seen", updated["vistos"])
            self.assertIn("MPREb_brand_new", updated["vistos"])
            self.assertIn("cancionnueva", updated["vistos_titulos"])

    def test_reapuntar_m3u_updates_and_deduplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            pldir = Path(tmp) / "Playlists"
            pldir.mkdir()
            m3u = pldir / "Test.m3u"
            m3u.write_text("#EXTM3U\n../Art/Old/Song.opus\n../Art/Album/01 - Song.opus\n")
            cambios = {
                str(Path(tmp) / "Art/Old/Song.opus"): str(Path(tmp) / "Art/Album/01 - Song.opus")
            }
            with patch.object(yi, "PLDIR", pldir):
                yi.reapuntar_m3u(cambios)
            lines = m3u.read_text().splitlines()
            self.assertEqual(lines, ["#EXTM3U", "../Art/Album/01 - Song.opus"])

    def test_modo_seguir_existing_artist_with_and_without_todo(self):
        with tempfile.TemporaryDirectory() as tmp:
            subs_file = Path(tmp) / "suscripciones.json"
            lock_file = Path(tmp) / "suscripciones.lock"
            subs_file.write_text(json.dumps([
                {
                    "tipo": "artista",
                    "id": "UC_TEST_EXIST",
                    "nombre": "TestArtist",
                    "desde": "2026-10-23",
                    "vistos": ["MPREb_old"],
                    "vistos_titulos": ["viejo"],
                }
            ]))
            api = MagicMock()
            with patch.object(yi, "SUBS", subs_file), \
                 patch.object(yi, "SUBS_LOCK", lock_file), \
                 patch.object(yi, "resolver_suscripcion", return_value=("artista", "UC_TEST_EXIST")), \
                 patch.object(yi, "revisar_una") as mock_rev:
                rc = yi.modo_seguir(api, {}, "UC_TEST_EXIST", todo=False)
                self.assertEqual(rc, 0)
                mock_rev.assert_not_called()

                rc_todo = yi.modo_seguir(api, {}, "UC_TEST_EXIST", todo=True)
                self.assertEqual(rc_todo, 0)
                mock_rev.assert_called_once_with(api, {}, "UC_TEST_EXIST", completo=True, forzar_todo=True)
            self.assertEqual(len(json.loads(subs_file.read_text())), 1)

    def test_revisar_una_forzar_todo_downloads_already_seen(self):
        with tempfile.TemporaryDirectory() as tmp:
            subs_file = Path(tmp) / "suscripciones.json"
            lock_file = Path(tmp) / "suscripciones.lock"
            subs_file.write_text(json.dumps([
                {
                    "tipo": "artista",
                    "id": "UC_TEST_TODO",
                    "nombre": "TestArtist",
                    "desde": "2026-10-23",
                    "vistos": ["MPREb_seen"],
                    "vistos_titulos": ["discovisto"],
                }
            ]))
            api = MagicMock()
            with patch.object(yi, "SUBS", subs_file), \
                 patch.object(yi, "SUBS_LOCK", lock_file), \
                 patch.object(yi, "lanzamientos", return_value=(
                     "TestArtist",
                     [
                         {"id": "MPREb_seen", "titulo": "Disco Visto", "anio": "2024"},
                         {"id": "MPREb_new", "titulo": "Disco Nuevo", "anio": "2026"},
                     ],
                 )), \
                 patch.object(yi, "bajar_album", return_value=True) as mock_bajar:
                yi.revisar_una(api, {}, "UC_TEST_TODO", completo=True, forzar_todo=True)
                self.assertEqual(mock_bajar.call_count, 2)
            updated = json.loads(subs_file.read_text())[0]
            self.assertEqual(updated["vistos"], ["MPREb_seen", "MPREb_new"])


class TestLiveIntegration(unittest.TestCase):
    def test_static_compile(self):
        py_compile.compile(str(__import__("pathlib").Path(__file__).resolve().parent.parent / "bin" / "ytm-import"), doraise=True)

    def test_all_m3u_routes_exist_on_disk(self):
        base = Path("/music")
        pldir = base / "Playlists"
        broken = []
        for m3u in sorted(pldir.glob("*.m3u")):
            for line in m3u.read_text().splitlines():
                s = line.strip()
                if s and not s.startswith("#"):
                    if not (base / s.removeprefix("../")).exists():
                        broken.append((m3u.name, s))
        self.assertEqual(broken, [], f"Broken .m3u routes found: {broken[:5]}")

    def test_suscripciones_json_has_vistos_titulos(self):
        p = Path("/var/lib/musikita/suscripciones.json")
        if not p.is_file():
            self.skipTest("requiere suscripciones.json real")
        subs = json.loads(p.read_text())
        self.assertGreaterEqual(len(subs), 1)
        for s in subs:
            if s.get("tipo") == "artista":
                self.assertTrue(s.get("vistos"), f"Empty vistos for {s['nombre']}")
                self.assertTrue(s.get("vistos_titulos"), f"Empty vistos_titulos for {s['nombre']}")

    def test_navidrome_db_clean(self):
        db = Path("/var/lib/navidrome/navidrome.db")
        if not db.is_file():
            self.skipTest("requiere navidrome.db real")
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        cur = con.cursor()
        missing_tracks = cur.execute("SELECT count(*) FROM media_file WHERE missing=1").fetchone()[0]
        missing_albums = cur.execute("SELECT count(*) FROM album WHERE missing=1").fetchone()[0]
        descuadrados = cur.execute(
            "SELECT count(*) FROM album a WHERE a.missing=0 AND a.song_count != "
            "(SELECT count(*) FROM media_file mf WHERE mf.album_id=a.id AND mf.missing=0)"
        ).fetchone()[0]
        self.assertEqual(missing_tracks, 0)
        self.assertEqual(missing_albums, 0)
        self.assertEqual(descuadrados, 0)
        dup_pls = cur.execute("SELECT name, count(*) FROM playlist GROUP BY name HAVING count(*)>1").fetchall()
        self.assertEqual(dup_pls, [])
        con.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestLetrasYtm(unittest.TestCase):
    def test_buscar_letra_video_sincronizada_primero(self):
        with patch.object(yi, "_ytm_letra_sync", return_value=("[00:01.00]x", True)) as m, \
                patch.object(yi, "_get_json", side_effect=AssertionError("no LRCLIB")):
            self.assertEqual(yi.buscar_letra("T", "A", "", 200, video="abcDEF12345"), "[00:01.00]x")
        self.assertEqual(m.call_args.kwargs["video"], "abcDEF12345")

    def test_buscar_letra_video_plana_se_guarda_y_lrclib_sinc_gana(self):
        def gj(url, timeout=15):
            if "/get" in url:
                return {"trackName": "T", "artistName": "A", "syncedLyrics": "[00:02.00]lr"}
            return []
        with patch.object(yi, "_ytm_letra_sync", return_value=("plana", False)) as m, \
                patch.object(yi, "_get_json", side_effect=gj):
            self.assertEqual(yi.buscar_letra("T", "A", "", 200, video="abcDEF12345"), "[00:02.00]lr")
        self.assertEqual(m.call_count, 1)

    def test_buscar_letra_video_plana_si_nada_mejor(self):
        with patch.object(yi, "_ytm_letra_sync", return_value=("plana ytm", False)), \
                patch.object(yi, "_get_json", return_value=None):
            self.assertEqual(yi.buscar_letra("T", "A", "", 200, video="abcDEF12345"), "plana ytm")

    def test_lrclib_get_y_search_filtran_titulo_artista(self):
        def gj(url, timeout=15):
            if "/get" in url:
                return {"trackName": "Otra", "artistName": "A", "syncedLyrics": "[00:01.00]mal"}
            return [{"trackName": "T", "artistName": "Zzz", "duration": 200, "syncedLyrics": "[00:01.00]mal2"},
                    {"trackName": "Otra", "artistName": "A", "duration": 200, "syncedLyrics": "[00:01.00]mal3"}]
        with patch.object(yi, "_get_json", side_effect=gj), \
                patch.object(yi, "_ytm_letra_sync", return_value=(None, False)):
            self.assertIsNone(yi.buscar_letra("T", "A", "", 200))
        ok = {"trackName": "T", "artistName": "A feat. B", "duration": 200, "syncedLyrics": "[00:01.00]bien"}
        with patch.object(yi, "_get_json", return_value=[ok]):
            self.assertEqual(yi._lrclib_search("A", "T", 200), ok)

    def _montar(self, d, n=3):
        idx = Path(d) / "index.tsv"
        lineas = []
        for i in range(n):
            f = Path(d) / f"t{i}.opus"
            f.write_bytes(b"x")
            lineas.append(f"VID{i:08d}\t{f}\n")
        lineas.append(f"OBSOLETO123\t{d}/no-existe.opus\n")
        lineas.append(f"VID{0:08d}\t{Path(d) / 't0.opus'}\n")   # repetida
        idx.write_text("".join(lineas))
        return idx

    def _correr(self, d, aplicar, maximo=None, actual="vieja", ytm=("[00:01.00]n", True)):
        idx = self._montar(d)
        escritas = []
        class A:  # audio falso
            tags = {}
        with patch.object(yi, "INDEX", idx), patch.object(yi, "LETRAS_BACKUP", Path(d) / "bk.jsonl"), \
                patch.object(yi.time, "sleep"), patch.object(yi.mutagen, "File", return_value=A()), \
                patch.object(yi, "_leer_letra_actual", return_value=actual), \
                patch.object(yi, "_ytm_letra_sync", return_value=ytm) as m, \
                patch.object(yi, "escribir_letra", side_effect=lambda r, t: escritas.append((r, t)) or True):
            yi.modo_letras_ytm(aplicar, maximo)
        return escritas, m

    def test_modo_ytm_simulacion_no_escribe(self):
        with tempfile.TemporaryDirectory() as d:
            esc, m = self._correr(d, False)
            self.assertEqual(esc, [])
            self.assertEqual(m.call_count, 3)   # sin obsoleto ni duplicados
            self.assertFalse((Path(d) / "bk.jsonl").exists())

    def test_modo_ytm_aplicar_backup_y_max(self):
        with tempfile.TemporaryDirectory() as d:
            esc, m = self._correr(d, True, maximo=2)
            self.assertEqual(len(esc), 2)
            filas = [json.loads(l) for l in (Path(d) / "bk.jsonl").read_text().splitlines()]
            self.assertEqual([f["letra"] for f in filas], ["vieja", "vieja"])
            self.assertTrue(filas[0]["ruta"].endswith("t0.opus"))

    def test_modo_ytm_igual_o_plana_no_cambia(self):
        with tempfile.TemporaryDirectory() as d:
            esc, _ = self._correr(d, True, actual="[00:01.00]n")
            self.assertEqual(esc, [])
        with tempfile.TemporaryDirectory() as d:
            esc, _ = self._correr(d, True, ytm=("plana", False))
            self.assertEqual(esc, [])

    def test_modo_ytm_tolera_errores(self):
        with tempfile.TemporaryDirectory() as d:
            idx = self._montar(d)
            with patch.object(yi, "INDEX", idx), patch.object(yi, "LETRAS_BACKUP", Path(d) / "bk.jsonl"), \
                    patch.object(yi.time, "sleep"), \
                    patch.object(yi, "_ytm_letra_sync", side_effect=RuntimeError("red")):
                self.assertEqual(yi.modo_letras_ytm(True, None), 0)


    def test_ytm_letra_sync_cuerange_cae_a_plana(self):
        class Y:
            def get_watch_playlist(self, videoId=None, limit=1):
                return {"lyrics": "b"}
            def get_lyrics(self, b, timestamps=False):
                if timestamps:
                    raise KeyError("cueRange")
                return {"lyrics": "uno\ndos"}
        with patch.object(yi, "_yt_anon", return_value=Y()):
            self.assertEqual(yi._ytm_letra_sync(None, None, None, video="abcDEF12345"), ("uno\ndos", False))
