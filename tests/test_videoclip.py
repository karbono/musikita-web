import json
import random
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, __import__("os").environ.get("YTM_DIR", str(__import__("pathlib").Path(__file__).resolve().parent.parent)))
import videoclip  # noqa: E402
import web  # noqa: E402

HZ = videoclip.HZ


def senal(segundos, semilla):
    """Envolvente sintética con 'ritmo': ruido suavizado, distinta para cada semilla."""
    rnd = random.Random(semilla)
    x, out = 0.0, []
    for _ in range(int(segundos * HZ)):
        x = 0.6 * x + rnd.gauss(0, 1)
        out.append(x)
    return out


class TestAlinear(unittest.TestCase):
    def setUp(self):
        self.tema = senal(200, 1)

    def test_intro_detectada(self):
        video = senal(27.5, 2) + self.tema + senal(20, 3)
        r = videoclip.alinear(self.tema, video)
        self.assertEqual(r["estado"], "ok")
        self.assertAlmostEqual(r["desfase"], 27.5, delta=0.06)
        self.assertNotIn("hasta", r)
        self.assertEqual(r["checks"], [])
        self.assertGreater(r["ventanas"], 30)

    def test_sin_intro(self):
        r = videoclip.alinear(self.tema, self.tema + senal(5, 4))
        self.assertEqual(r["estado"], "ok")
        self.assertAlmostEqual(r["desfase"], 0, delta=0.06)

    def test_otra_cancion(self):
        r = videoclip.alinear(self.tema, senal(240, 9))
        self.assertEqual(r["estado"], "sin_video")

    def test_video_con_corte_no_se_sincroniza(self):
        corte = int(120 * HZ)
        video = senal(10, 2) + self.tema[:corte] + self.tema[corte + 8 * HZ:]
        r = videoclip.alinear(self.tema, video)
        self.assertEqual(r["estado"], "no_coincide")

    def test_video_mas_corto(self):
        video = senal(5, 2) + self.tema[: int(130 * HZ)]
        self.assertEqual(videoclip.alinear(self.tema, video)["estado"], "no_coincide")

    def test_video_acaba_un_segundo_antes(self):
        # caso real «Por Si Muero Mañana»: el vídeo dura 1 s menos que el tema y la
        # comprobación del 90 % se salía del vídeo (no_coincide falso)
        r = videoclip.alinear(self.tema, self.tema[: len(self.tema) - HZ])
        self.assertEqual(r["estado"], "ok")
        self.assertNotIn("hasta", r)

    def test_tema_con_intro_mas_larga_que_el_video(self):
        # la versión de álbum trae 6 s más de intro: el vídeo empieza "antes" (desfase negativo)
        tema = senal(6, 5) + self.tema
        r = videoclip.alinear(tema, self.tema + senal(3, 6))
        self.assertEqual(r["estado"], "ok")
        self.assertAlmostEqual(r["desfase"], -6, delta=0.06)

    def test_estribillo_repetido_no_engana(self):
        # el trozo inicial aparece también más tarde en el tema y en el vídeo
        a, b, c = senal(40, 11), senal(50, 12), senal(60, 13)
        tema = a + b + a + c
        r = videoclip.alinear(tema, senal(12, 14) + tema)
        self.assertEqual(r["estado"], "ok")
        self.assertAlmostEqual(r["desfase"], 12, delta=0.06)

    def test_tramo_en_silencio_no_cuenta(self):
        tema = self.tema[: 100 * HZ] + [0.0] * (15 * HZ) + self.tema[100 * HZ:]
        video = senal(4, 2) + tema[: 100 * HZ] + senal(15, 7, ) + tema[115 * HZ:]
        self.assertEqual(videoclip.alinear(tema, video)["estado"], "ok")

    def test_efecto_suelto_en_el_video_se_tolera(self):
        # 6 s de diálogo/efecto encima de la música a mitad del vídeo
        video = list(self.tema)
        ruido = senal(6, 21)
        for i, x in enumerate(ruido):
            video[90 * HZ + i] = x * 3
        self.assertEqual(videoclip.alinear(self.tema, video)["estado"], "ok")

    def test_final_distinto_sincroniza_hasta_ahi(self):
        video = senal(8, 2) + self.tema[: 170 * HZ] + senal(40, 22)
        r = videoclip.alinear(self.tema, video)
        self.assertEqual(r["estado"], "ok")
        self.assertTrue(160 <= r["hasta"] <= 171, r)

    def test_video_sin_fundido_final_sincroniza_hasta_su_fin(self):
        # caso real «19 Días y 500 Noches»: al vídeo le faltan los últimos 9 s del tema
        r = videoclip.alinear(self.tema, senal(3, 2) + self.tema[: 191 * HZ])
        self.assertEqual(r["estado"], "ok")
        self.assertAlmostEqual(r["hasta"], 190.5, delta=0.2)

    def test_otra_cancion_con_la_misma_intro(self):
        video = self.tema[: 40 * HZ] + senal(170, 31)
        self.assertEqual(videoclip.alinear(self.tema, video)["estado"], "sin_video")

    def test_cambio_solo_en_los_ultimos_segundos(self):
        video = self.tema[: 192 * HZ] + senal(8, 41)
        r = videoclip.alinear(self.tema, video)
        self.assertEqual(r["estado"], "ok")
        self.assertTrue(180 <= r["hasta"] <= 193, r)

    def test_video_acaba_en_silencio(self):
        video = self.tema[: 185 * HZ] + [0.0] * (15 * HZ)
        r = videoclip.alinear(self.tema, video)
        self.assertEqual(r["estado"], "ok")
        self.assertTrue(170 <= r["hasta"] <= 186, r)

    def test_bloque_desplazado_que_luego_recupera_no_se_sincroniza(self):
        # 50 s del vídeo son el mismo tema adelantado 3 s (montaje) y luego vuelve a su sitio
        video = list(self.tema)
        video[60 * HZ:110 * HZ] = self.tema[63 * HZ:113 * HZ]
        self.assertEqual(videoclip.alinear(self.tema, video)["estado"], "no_coincide")

    def test_bloque_desplazado_8s_que_luego_recupera_no_se_sincroniza(self):
        video = list(self.tema)
        video[60 * HZ:110 * HZ] = self.tema[68 * HZ:118 * HZ]
        self.assertEqual(videoclip.alinear(self.tema, video)["estado"], "no_coincide")

    def test_corte_a_mitad_no_se_sincroniza(self):
        video = senal(8, 2) + self.tema[: 80 * HZ] + self.tema[90 * HZ:] + senal(10, 3)
        self.assertEqual(videoclip.alinear(self.tema, video)["estado"], "no_coincide")

    def test_demasiado_corto(self):
        self.assertEqual(videoclip.alinear(senal(20, 1), senal(60, 2))["estado"], "sin_video")


class FakeYT:
    def __init__(self, res):
        self.res = res

    def search(self, q, filter=None, limit=None):
        return self.res


class TestCandidatos(unittest.TestCase):
    def test_filtra_oficiales_titulo_y_artista(self):
        yt = FakeYT([
            {"videoId": "aaaaaaaaaaa", "videoType": "MUSIC_VIDEO_TYPE_ATV", "title": "Miedo", "artists": [{"name": "Reality"}]},
            {"videoId": "bbbbbbbbbbb", "videoType": "MUSIC_VIDEO_TYPE_OMV", "title": "Otra cosa", "artists": [{"name": "Reality"}]},
            {"videoId": "ccccccccccc", "videoType": "MUSIC_VIDEO_TYPE_OMV", "title": "Miedo", "artists": [{"name": "Otro"}]},
            {"videoId": "ddddddddddd", "videoType": "MUSIC_VIDEO_TYPE_OMV",
             "title": "Reality - Miedo (Video Oficial)", "artists": [{"name": "Reality"}]},
        ])
        self.assertEqual(videoclip.candidatos(yt, "Reality, Otro", "Miedo"), ["ddddddddddd"])

    def test_artista_con_separador_de_navidrome(self):
        yt = FakeYT([{"videoId": "eeeeeeeeeee", "videoType": "MUSIC_VIDEO_TYPE_OMV",
                      "title": "COMERNOS", "artists": [{"name": "Omar Courtz"}]}])
        self.assertEqual(videoclip.candidatos(yt, "Omar Courtz • Bad Gyal", "Comernos"), ["eeeeeeeeeee"])

    def test_sin_titulo(self):
        self.assertEqual(videoclip.candidatos(FakeYT([]), "A", ""), [])

    def test_fallback_ugc_sesiones_y_filtra_no_oficial(self):
        yt = FakeYT([
            {"videoId": "uuuuuuuuu11", "videoType": "MUSIC_VIDEO_TYPE_UGC",
             "title": "Lia Kali - Cantaré (Letra)", "artists": [{"name": "Fan"}]},
            {"videoId": "uuuuuuuuu22", "videoType": "MUSIC_VIDEO_TYPE_UGC",
             "title": "Lia Kali - Cantaré | GALLERY SESSION", "artists": [{"name": "Gallery Sessions"}]},
            {"videoId": "uuuuuuuuu33", "videoType": "MUSIC_VIDEO_TYPE_UGC",
             "title": "Lia Kali - Cantaré Remix", "artists": [{"name": "DJ"}]},
            {"videoId": "uuuuuuuuu55", "videoType": "MUSIC_VIDEO_TYPE_UGC",
             "title": "Lia Kali - Cantaré (Audio)", "artists": [{"name": "Fan"}]},
            {"videoId": "ooooooooo44", "videoType": "MUSIC_VIDEO_TYPE_OMV",
             "title": "Cantaré", "artists": [{"name": "Lia Kali"}]},
        ])
        self.assertEqual(videoclip.candidatos(yt, "Lia Kali", "Cantaré (GALLERY SESSION)"),
                         ["ooooooooo44", "uuuuuuuuu22"])
        yt_solo_ugc = FakeYT(yt.res[:4])
        self.assertEqual(videoclip.candidatos(yt_solo_ugc, "Lia Kali", "Cantaré (GALLERY SESSION)"),
                         ["uuuuuuuuu22"])
        self.assertEqual(videoclip.candidatos(yt_solo_ugc, "", "Cantaré (GALLERY SESSION)"), [])


class TestCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ruta = Path(self.tmp.name) / "vc.json"

    def tearDown(self):
        self.tmp.cleanup()

    def esperar(self, vc):
        for _ in range(100):
            h = vc.hilo
            if h is None or not h.is_alive():
                return
            time.sleep(0.02)

    def test_pendiente_luego_ok_y_persistido(self):
        vc = videoclip.Videoclips(self.ruta, "yt-dlp", None, lambda i: None)
        with patch.object(vc, "calcular", return_value={"estado": "ok", "video": "ddddddddddd", "desfase": 27.5}):
            self.assertEqual(vc.estado_de("t1"), {"estado": "pendiente"})
            self.esperar(vc)
            self.assertEqual(vc.estado_de("t1"), {"estado": "ok", "video": "ddddddddddd", "desfase": 27.5})
        datos = json.loads(self.ruta.read_text())
        self.assertEqual(datos["t1"]["estado"], "ok")
        vc2 = videoclip.Videoclips(self.ruta, "yt-dlp", None, lambda i: None)
        self.assertEqual(vc2.estado_de("t1")["estado"], "ok")

    def test_excepcion_es_error_y_se_reintenta(self):
        vc = videoclip.Videoclips(self.ruta, "yt-dlp", None, lambda i: None)
        with patch.object(vc, "calcular", side_effect=RuntimeError("403")):
            vc.estado_de("t2")
            self.esperar(vc)
        self.assertEqual(vc.estado_de("t2")["estado"], "error")
        vc.datos["t2"]["cuando"] -= videoclip.REINTENTO["error"] + 1
        with patch.object(vc, "calcular", return_value={"estado": "sin_video"}):
            self.assertEqual(vc.estado_de("t2"), {"estado": "pendiente"})
            self.esperar(vc)
        self.assertEqual(vc.estado_de("t2")["estado"], "sin_video")

    def test_version_vieja_se_recalcula(self):
        self.ruta.write_text(json.dumps({"t3": {"estado": "ok", "video": "x", "desfase": 1, "v": 0, "cuando": 1}}))
        vc = videoclip.Videoclips(self.ruta, "yt-dlp", None, lambda i: None)
        with patch.object(vc, "calcular", return_value={"estado": "sin_video"}):
            self.assertEqual(vc.estado_de("t3"), {"estado": "pendiente"})
            self.esperar(vc)

    def test_no_coincide_de_version_anterior_se_recalcula(self):
        self.ruta.write_text(json.dumps({"t5": {"estado": "no_coincide", "video": "x", "desfase": 1,
                                                "v": 1, "cuando": time.time()}}))
        vc = videoclip.Videoclips(self.ruta, "yt-dlp", None, lambda i: None)
        with patch.object(vc, "calcular", return_value={"estado": "sin_video"}):
            self.assertEqual(vc.estado_de("t5"), {"estado": "pendiente"})
            self.esperar(vc)

    def test_hasta_llega_al_cliente(self):
        self.ruta.write_text(json.dumps({"t6": {"estado": "ok", "video": "x", "desfase": 1, "hasta": 150.0,
                                                "v": videoclip.VERSION, "cuando": 1}}))
        vc = videoclip.Videoclips(self.ruta, "yt-dlp", None, lambda i: None)
        self.assertEqual(vc.estado_de("t6")["hasta"], 150.0)

    def test_conocido(self):
        self.ruta.write_text(json.dumps({"t": {"estado": "ok", "video": "ddddddddddd", "desfase": 1, "v": 1, "cuando": 1}}))
        vc = videoclip.Videoclips(self.ruta, "yt-dlp", None, lambda i: None)
        self.assertTrue(vc.conocido("ddddddddddd"))
        self.assertFalse(vc.conocido("eeeeeeeeeee"))

    def test_hilo_se_reinicia_tras_vaciar_la_cola(self):
        vc = videoclip.Videoclips(self.ruta, "yt-dlp", None, lambda i: None)
        with patch.object(vc, "calcular", return_value={"estado": "sin_video"}):
            vc.estado_de("a")
            self.esperar(vc)
            self.assertIsNone(vc.hilo)
            vc.estado_de("b")
            self.esperar(vc)
        self.assertEqual(vc.estado_de("b")["estado"], "sin_video")

    def test_fallo_inesperado_no_bloquea_el_hilo(self):
        vc = videoclip.Videoclips(self.ruta, "yt-dlp", None, lambda i: None)
        with patch.object(vc, "calcular", return_value={"estado": "ok"}), \
             patch.object(vc, "_guardar", side_effect=TypeError("raro")):
            vc.estado_de("x")
            self.esperar(vc)
        self.assertIsNone(vc.hilo)

    def test_bajar_audio_valida_id(self):
        vc = videoclip.Videoclips(self.ruta, "yt-dlp", None, lambda i: None)
        with self.assertRaises(ValueError):
            vc._bajar_audio("../../etc", self.tmp.name)


class TestYouTubeDirecto(unittest.TestCase):
    """Temas que suenan de YouTube sin estar en la biblioteca (id "yt:<videoId>")."""

    def _v(self, tipo, vid="lX9yv1IJiLM"):
        class Yt:
            def get_song(self, v):
                return {"videoDetails": {"videoId": vid, "title": "T", "author": "A", "musicVideoType": tipo}}
        d = tempfile.mkdtemp()
        return videoclip.Videoclips(Path(d) / "v.json", "yt-dlp", Yt, lambda i: None)

    def test_videoclip_o_subida_es_el_propio_video(self):
        for tipo in ("MUSIC_VIDEO_TYPE_OMV", "MUSIC_VIDEO_TYPE_UGC", None):
            with patch.object(videoclip, "candidatos") as c:
                self.assertEqual(self._v(tipo).calcular("yt:lX9yv1IJiLM"),
                                 {"estado": "ok", "video": "lX9yv1IJiLM", "desfase": 0.0})
                c.assert_not_called()

    def test_pista_del_disco_busca_el_oficial_y_lo_alinea(self):
        v = self._v("MUSIC_VIDEO_TYPE_ATV")
        tema = senal(200, 1)
        audios = {"lX9yv1IJiLM": tema, "oficial0001": senal(12, 2) + tema}
        v._bajar_audio = lambda vid, d: vid
        with patch.object(videoclip, "candidatos", return_value=["oficial0001"]), \
                patch.object(videoclip, "pcm_de", side_effect=lambda r: r), \
                patch.object(videoclip, "envolvente", side_effect=lambda r: audios[r]):
            r = v.calcular("yt:lX9yv1IJiLM")
        self.assertEqual((r["estado"], r["video"]), ("ok", "oficial0001"))
        self.assertAlmostEqual(r["desfase"], 12, delta=0.06)

    def test_pista_del_disco_sin_oficial(self):
        with patch.object(videoclip, "candidatos", return_value=[]):
            self.assertEqual(self._v("MUSIC_VIDEO_TYPE_ATV").calcular("yt:lX9yv1IJiLM")["estado"], "sin_video")

    def test_ficha_de_otro_video_es_error(self):
        with self.assertRaises(RuntimeError):
            self._v("MUSIC_VIDEO_TYPE_OMV", vid="otro0000001").calcular("yt:lX9yv1IJiLM")


class TestEndpoints(unittest.TestCase):
    def setUp(self):
        self.c = web.app.test_client()

    def test_videoclip_valida_id(self):
        self.assertEqual(self.c.get("/api/videoclip?id=../x").status_code, 400)
        self.assertEqual(self.c.get("/api/videoclip").status_code, 400)

    def test_videoclip_tema_desconocido(self):
        with patch.object(web, "ruta_tema", return_value=None):
            self.assertEqual(self.c.get("/api/videoclip?id=abc").get_json(), {"estado": "sin_video"})

    def test_videoclip_de_youtube(self):
        for q in ("yt=../x", "yt=corto", "yt=lX9yv1IJiLM&id=abc"):
            self.assertEqual(self.c.get("/api/videoclip?" + q).status_code, 400, q)
        with patch.object(web, "videoclips") as v:
            v.return_value.estado_de.return_value = {"estado": "pendiente"}
            self.assertEqual(self.c.get("/api/videoclip?yt=lX9yv1IJiLM").get_json(), {"estado": "pendiente"})
            v.return_value.estado_de.assert_called_once_with("yt:lX9yv1IJiLM")

    def test_temas_de_lista_publica(self):
        pl = {"title": "Villancicos", "tracks": [
            {"videoId": "H0yDZhO1vC8", "title": "Antón", "artists": [{"name": "Fuentes"}], "duration": "2:18"},
            {"videoId": None, "title": "x"}, {"videoId": "aaaaaaaaaaa", "title": "y", "isAvailable": False}]}
        with patch.object(web, "YTMusic") as Y, patch.object(web, "con_ya", side_effect=lambda f: f), \
                patch.object(web, "api") as cuenta:
            Y.return_value.get_playlist.return_value = pl
            d = self.c.get("/api/temas?lista=RDCLAK5uy_abc").get_json()
            cuenta.assert_not_called()      # nunca con la cuenta: se verían listas privadas
        self.assertEqual([(t["id"], t["artista"]) for t in d["temas"]], [("H0yDZhO1vC8", "Fuentes")])
        self.assertEqual(self.c.get("/api/temas?lista=../x").status_code, 400)

    def test_videoclip_delega_en_la_cache(self):
        class VC:
            def estado_de(self, i):
                return {"estado": "ok", "video": "ddddddddddd", "desfase": 3.2}
        with patch.object(web, "ruta_tema", return_value=("/x.opus", "A", "T")), \
             patch.object(web, "videoclips", return_value=VC()):
            self.assertEqual(self.c.get("/api/videoclip?id=abc").get_json()["desfase"], 3.2)

    def test_videoclip_por_proxy_exige_auth(self):
        r = self.c.get("/api/videoclip?id=abc", headers={"X-Forwarded-For": "203.0.113.7"})
        self.assertEqual(r.status_code, 401)

    def test_ver_solo_videos_calculados(self):
        class VC:
            def conocido(self, v):
                return v == "ddddddddddd"
        with patch.object(web, "videoclips", return_value=VC()), \
             patch.object(web, "url_de_video", return_value="https://x.invalid/v") as url, \
             patch.object(web, "puente_googlevideo", return_value=("ok", 200)):
            self.assertEqual(self.c.get("/api/ver/eeeeeeeeeee?codec=vp9").status_code, 404)
            self.assertEqual(self.c.get("/api/ver/ddddddddddd?codec=vp9").status_code, 200)
            url.assert_called_once_with("ddddddddddd", "vp9", 720)
            self.assertEqual(self.c.get("/api/ver/ddddddddddd?codec=avc1&alto=1080").status_code, 200)
            url.assert_called_with("ddddddddddd", "avc1", 1080)
            self.assertEqual(self.c.get("/api/ver/ddddddddddd?codec=av1vp9&alto=1080").status_code, 200)
            self.assertEqual(self.c.get("/api/ver/ddddddddddd?codec=vp9&alto=4320").status_code, 400)
            self.assertEqual(self.c.get("/api/ver/ddddddddddd?codec=vp9&alto=x").status_code, 400)

    def test_formato_video(self):
        self.assertEqual(web.formato_video("avc1", 1080),
                         "bestvideo[height<=1080][vcodec^=avc1]/bestvideo[height<=1080][ext=mp4]")

    def test_puente_cierra_la_conexion(self):
        class Arriba:
            status_code = 206
            headers = {"Content-Type": "video/webm", "Content-Range": "bytes 0-9/10"}
            cerrada = False
            def iter_content(self, n):
                yield b"01234"
                yield b"56789"
            def close(self):
                Arriba.cerrada = True
        with web.app.test_request_context("/api/ver/x", headers={"Range": "bytes=0-"}), \
             patch.object(web.requests, "get", return_value=Arriba()):
            r = web.puente_googlevideo("https://x.invalid/v")
            it = iter(r.response)
            next(it)
            r.close()            # el cliente corta a medias
        self.assertTrue(Arriba.cerrada)

    def test_ver_valida_id(self):
        self.assertEqual(self.c.get("/api/ver/abc").status_code, 400)
        self.assertEqual(self.c.get("/api/ver/a%20b%3Bc%3Bd").status_code, 400)
        self.assertEqual(self.c.get("/api/ver/ddddddddddd?codec=h265").status_code, 400)

    def test_ruta_tema_no_sale_de_la_biblioteca(self):
        with tempfile.TemporaryDirectory() as d:
            import sqlite3
            db = Path(d) / "nav.db"
            con = sqlite3.connect(db)
            con.executescript("CREATE TABLE library (id INTEGER, path TEXT);"
                              "CREATE TABLE media_file (id TEXT, path TEXT, artist TEXT, title TEXT, library_id INTEGER);")
            lib = Path(d) / "lib"
            lib.mkdir()
            (lib / "bien.opus").write_bytes(b"x")
            (Path(d) / "fuera.opus").write_bytes(b"x")
            con.execute("INSERT INTO library VALUES (1, ?)", (str(lib),))
            con.execute("INSERT INTO media_file VALUES ('ok', 'bien.opus', 'A', 'T', 1)")
            con.execute("INSERT INTO media_file VALUES ('mal', '../fuera.opus', 'A', 'T', 1)")
            con.commit()
            con.close()
            with patch.object(web, "NAVIDROME", f"file:{db}?mode=ro"):
                self.assertEqual(web.ruta_tema("ok"), (str((lib / "bien.opus").resolve()), "A", "T"))
                self.assertIsNone(web.ruta_tema("mal"))
                self.assertIsNone(web.ruta_tema("nada"))


if __name__ == "__main__":
    unittest.main()


class TestRevisionAGY(unittest.TestCase):
    """Arreglos de la auditoría de AGY (2026-12-16)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ruta = Path(self.tmp.name) / "vc.json"
        self.c = web.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def test_candidatos_ignora_titulo_vacio(self):
        class YT:
            def search(self, *a, **k):
                return [{"videoType": "MUSIC_VIDEO_TYPE_OMV", "videoId": "zzzzzzzzzzz",
                         "title": "日本語", "artists": [{"name": "Otro"}]}]
        self.assertEqual(videoclip.candidatos(YT(), "Artista", "Cancion"), [])

    def test_calcular_sigue_si_falla_un_candidato(self):
        vc = videoclip.Videoclips(self.ruta, "yt-dlp", lambda: None, lambda i: ("/x.opus", "A", "T"))
        llamadas = []

        def bajar(vid, d):
            llamadas.append(vid)
            if vid == "aaaaaaaaaaa":
                raise RuntimeError("403")
            return "/y.m4a"
        with patch.object(videoclip, "candidatos", return_value=["aaaaaaaaaaa", "bbbbbbbbbbb"]), \
             patch.object(videoclip, "pcm_de", return_value=b""), \
             patch.object(videoclip, "envolvente", return_value=[0.0]), \
             patch.object(videoclip, "alinear", return_value={"estado": "ok", "desfase": 1.0}), \
             patch.object(vc, "_bajar_audio", side_effect=bajar):
            r = vc.calcular("t1")
        self.assertEqual(llamadas, ["aaaaaaaaaaa", "bbbbbbbbbbb"])
        self.assertEqual(r["video"], "bbbbbbbbbbb")

    def test_calcular_sin_ninguno_evaluable_es_error(self):
        vc = videoclip.Videoclips(self.ruta, "yt-dlp", lambda: None, lambda i: ("/x.opus", "A", "T"))
        with patch.object(videoclip, "candidatos", return_value=["aaaaaaaaaaa"]), \
             patch.object(videoclip, "pcm_de", return_value=b""), \
             patch.object(videoclip, "envolvente", return_value=[0.0]), \
             patch.object(vc, "_bajar_audio", side_effect=RuntimeError("403")):
            with self.assertRaises(RuntimeError):
                vc.calcular("t1")

    def test_puente_renueva_url_caducada(self):
        class R:
            def __init__(self, st):
                self.status_code = st
                self.headers = {"Content-Type": "video/webm"}
                self.cerrada = False
            def iter_content(self, n):
                yield b"x"
            def close(self):
                self.cerrada = True
        viejo, nuevo = R(403), R(206)
        with web.app.test_request_context("/api/ver/x"), \
             patch.object(web.requests, "get", side_effect=[viejo, nuevo]) as get:
            r = web.puente_googlevideo("https://x.invalid/old", renovar=lambda: "https://x.invalid/new")
        self.assertTrue(viejo.cerrada)
        self.assertEqual(get.call_args_list[1].args[0], "https://x.invalid/new")
        self.assertEqual(r.status_code, 200)

    def test_fluir_cierra_si_arriba_corta(self):
        class R:
            cerrada = False
            def iter_content(self, n):
                yield b"a"
                raise web.requests.ConnectionError("corte")
            def close(self):
                R.cerrada = True
        self.assertEqual(list(web.fluir(R())), [b"a"])
        self.assertTrue(R.cerrada)

    def test_url_de_video_resuelve_una_vez_con_concurrencia(self):
        import threading
        web.urls_video.clear()
        llamadas = []

        def resolver(clave, vid, codec, alto):
            llamadas.append(clave)
            time.sleep(0.2)
            with web.audio_lock:
                web.urls_video[clave] = ("https://x.invalid/v", time.time())
            return "https://x.invalid/v"
        with patch.object(web, "_resolver_video", side_effect=resolver):
            hilos = [threading.Thread(target=web.url_de_video, args=("ccccccccccc", "vp9", 720))
                     for _ in range(4)]
            for h in hilos:
                h.start()
            for h in hilos:
                h.join()
        web.urls_video.clear()
        self.assertEqual(len(llamadas), 1)

    @__import__("pytest").mark.solo_web
    def test_solo_web_exige_auth_directo(self):
        self.assertEqual(self.c.get("/api/videoclip?id=abc").status_code, 401)
        self.assertEqual(self.c.get("/api/ver/ddddddddddd?codec=vp9").status_code, 401)

    def test_borrar_con_credenciales_malas_401(self):
        with patch.object(web, "usuario_verificado", return_value=None):
            r = self.c.post("/api/borrar?u=x&t=y&s=z", json={"id": "abcdefgh12"})
        self.assertEqual(r.status_code, 401)

    def test_borrar_con_usuario_filtra_bibliotecas(self):
        import sqlite3
        db = Path(self.tmp.name) / "nav.db"
        con = sqlite3.connect(db)
        con.executescript(
            "CREATE TABLE library (id INTEGER, path TEXT);"
            "CREATE TABLE media_file (id TEXT, album_id TEXT, path TEXT, library_id INTEGER, missing INTEGER);"
            "CREATE TABLE user (id TEXT, user_name TEXT);"
            "CREATE TABLE user_library (user_id TEXT, library_id INTEGER);"
            "INSERT INTO library VALUES (1, '/comun'), (2, '/alice');"
            "INSERT INTO media_file VALUES ('abcdefgh12', 'al', 'x.opus', 2, 0);"
            "INSERT INTO user VALUES ('u1', 'pepe');")
        con.commit()
        con.close()
        with patch.object(web, "NAVIDROME", f"file:{db}?mode=ro"), \
             patch.object(web, "usuario_verificado", return_value="pepe"), \
             patch.object(web, "a_papelera") as papelera:
            r = self.c.post("/api/borrar?u=pepe&t=y&s=z", json={"id": "abcdefgh12"})
        self.assertEqual(r.status_code, 404)      # no es de una biblioteca suya
        papelera.assert_not_called()


class TestCalentarVideo(unittest.TestCase):
    def setUp(self):
        self.c = web.app.test_client()

    def _vc(self):
        class VC:
            def estado_de(self, i):
                return {"estado": "ok", "video": "ddddddddddd", "desfase": 1.0}
        return VC()

    def test_videoclip_ok_calienta_la_url(self):
        with patch.object(web, "ruta_tema", return_value=("/x.opus", "A", "T")), \
             patch.object(web, "videoclips", return_value=self._vc()), \
             patch.object(web, "calentar_video") as cal:
            self.c.get("/api/videoclip?id=abc&codec=av1vp9&alto=1080")
            cal.assert_called_once_with("ddddddddddd", "av1vp9", 1080)
            cal.reset_mock()
            self.c.get("/api/videoclip?id=abc&codec=h265")
            self.c.get("/api/videoclip?id=abc&codec=vp9&alto=4320")
            self.c.get("/api/videoclip?id=abc")
            cal.assert_not_called()
            self.c.get("/api/videoclip?id=abc&codec=vp9&alto=x")   # alto raro: 720
            cal.assert_called_once_with("ddddddddddd", "vp9", 720)

    def test_calentar_no_repite_si_esta_en_cache(self):
        web.urls_video[("vp9", 720, "ddddddddddd")] = ("https://x.invalid/v", time.time())
        try:
            with patch.object(web, "url_de_video") as url:
                web.calentar_video("ddddddddddd", "vp9", 720)
                time.sleep(0.1)
                url.assert_not_called()
        finally:
            web.urls_video.clear()

    def test_calentar_resuelve_en_segundo_plano(self):
        web.urls_video.clear()
        hecho = __import__("threading").Event()
        with patch.object(web, "url_de_video", side_effect=lambda *a: hecho.set()) as url:
            web.calentar_video("ddddddddddd", "vp9", 720)
            self.assertTrue(hecho.wait(2))
            url.assert_called_once_with("ddddddddddd", "vp9", 720)


class Google:
    """googlevideo de mentira: sirve rangos de `datos` y permite provocar fallos."""

    def __init__(self, datos, fallos=()):
        self.datos, self.fallos, self.pedidos = datos, list(fallos), []

    def __call__(self, url, headers=None, **_):
        self.pedidos.append((url, headers["Range"]))
        fallo = self.fallos.pop(0) if self.fallos else None
        ini, fin = (int(x) for x in headers["Range"][6:].split("-"))
        fin = min(fin, len(self.datos) - 1)
        g = self

        class R:
            status_code = fallo if isinstance(fallo, int) else 206
            headers = {"Content-Type": "video/mp4", "Content-Range": f"bytes {ini}-{fin}/{len(g.datos)}"}

            def iter_content(self, n):
                if fallo == "corte":
                    yield g.datos[ini:ini + 7]
                    raise web.requests.ConnectionError("corte")
                yield g.datos[ini:fin + 1]

            def close(self):
                pass
        return R()


class TestPuentePorTrozos(unittest.TestCase):
    datos = bytes(i % 251 for i in range(1000))

    def pedir(self, google, rango=None, renovar=None):
        with web.app.test_request_context("/api/ver/x", headers={"Range": rango} if rango else {}), \
             patch.object(web, "TROZO_PUENTE", 300), patch.object(web.time, "sleep"), \
             patch.object(web.requests, "get", side_effect=google):
            r = web.puente_googlevideo("https://x.invalid/a", renovar)
            return r, b"".join(r.response)

    def test_trozos_cortos_y_cabeceras(self):
        g = Google(self.datos)
        r, cuerpo = self.pedir(g, "bytes=100-")
        self.assertEqual(cuerpo, self.datos[100:])
        self.assertEqual((r.status_code, r.headers["Content-Range"], r.headers["Content-Length"]),
                         (206, "bytes 100-999/1000", "900"))
        self.assertEqual([p[1] for p in g.pedidos], ["bytes=100-399", "bytes=400-699", "bytes=700-999"])
        r, cuerpo = self.pedir(Google(self.datos), "bytes=10-19")
        self.assertEqual((cuerpo, r.headers["Content-Range"]), (self.datos[10:20], "bytes 10-19/1000"))
        r, cuerpo = self.pedir(Google(self.datos))
        self.assertEqual((r.status_code, cuerpo), (200, self.datos))
        self.assertNotIn("Content-Range", r.headers)
        g = Google(self.datos, [416])
        r, _ = self.pedir(g, "bytes=500-100")
        self.assertEqual((r.status_code, g.pedidos[0][1]), (416, "bytes=500-100"))

    def test_reanuda_tras_un_corte_y_renueva_con_403(self):
        g = Google(self.datos, [None, "corte", None, 403])
        _, cuerpo = self.pedir(g, "bytes=0-", lambda: "https://x.invalid/b")
        self.assertEqual(cuerpo, self.datos)
        self.assertEqual(g.pedidos[2][1], "bytes=307-606")
        self.assertEqual(g.pedidos[-1][0], "https://x.invalid/b")

    def test_se_rinde_sin_quedarse_en_bucle(self):
        g = Google(self.datos, [None] + [500] * 20)
        _, cuerpo = self.pedir(g, "bytes=0-")
        self.assertEqual(cuerpo, self.datos[:300])
        self.assertLess(len(g.pedidos), 8)


class TestUrlsYouTube(unittest.TestCase):
    def tearDown(self):
        web.urls_video.clear()
        web.urls_audio.clear()

    def test_caducidad_de_la_url(self):
        ahora = time.time()
        self.assertFalse(web._vigente(None))
        self.assertTrue(web._vigente((f"https://x.invalid/?expire={int(ahora + 9000)}&a=1", ahora - 4 * 3600)))
        self.assertFalse(web._vigente((f"https://x.invalid/?expire={int(ahora + 60)}", ahora)))
        self.assertFalse(web._vigente(("https://x.invalid/", ahora - 3 * 3600)))

    def test_espera_a_que_la_url_se_active(self):
        class R:
            def __init__(self, st):
                self.status_code = st
            def __enter__(self):
                return self
            def __exit__(self, *_):
                pass
        with patch.object(web.time, "sleep"), \
             patch.object(web.requests, "get", side_effect=[R(403), R(403), R(206)]) as get:
            web._esperar_disponible("https://x.invalid/", time.time() + 5)
            self.assertEqual(get.call_count, 3)
            get.reset_mock()
            web._esperar_disponible("https://x.invalid/", 0)
            get.assert_not_called()

    def test_una_extraccion_para_audio_e_imagen(self):
        datos = bytes(range(256)) * 4
        salida = "0 av01.0.08M.08 https://x.invalid/video\n0 none https://x.invalid/audio\n"
        proc = type("P", (), {"returncode": 0, "stdout": salida, "stderr": ""})()

        def get(url, headers=None, **_):
            ini, fin = (int(x) for x in headers["Range"][6:].split("-"))
            class R:
                status_code = 206
                content = datos[ini:fin + 1]
                headers = {"Content-Range": f"bytes {ini}-{min(fin, len(datos) - 1)}/{len(datos)}"}
                def __enter__(self):
                    return self
                def __exit__(self, *_):
                    pass
            return R()
        web._formatos_pedidos["t"] = ("av1vp9", 1080)
        web._preparar_candidato("t", "ddddddddddd")
        with tempfile.TemporaryDirectory() as d, patch.object(web.subprocess, "run", return_value=proc) as run, \
             patch.object(web, "TROZO_PUENTE", 300), patch.object(web.requests, "get", side_effect=get):
            self.assertEqual(Path(web._bajar_para_comparar("ddddddddddd", d)).read_bytes(), datos)
            self.assertEqual(web.url_de_video("ddddddddddd", "av1vp9", 1080), "https://x.invalid/video")
            self.assertEqual(run.call_count, 1)

    def test_si_falla_la_via_rapida_se_usa_ytdlp(self):
        def bajar(vid, carpeta):
            (Path(carpeta) / "c.audio").write_bytes(b"x")
            raise RuntimeError("403")
        with tempfile.TemporaryDirectory() as d:
            vc = videoclip.Videoclips(Path(d) / "vc.json", "yt-dlp", None, None, bajar=bajar)
            carpeta = Path(d) / "c"
            carpeta.mkdir()
            with patch.object(videoclip, "bajar_audio", return_value="/v.m4a") as lento:
                self.assertEqual(vc._bajar_audio("ddddddddddd", str(carpeta)), "/v.m4a")
                lento.assert_called_once()
            self.assertEqual(list(carpeta.iterdir()), [])
