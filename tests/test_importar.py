import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

WEB_DIR = os.environ.get("YTM_WEB_DIR", os.environ.get("YTM_DIR", str(__import__("pathlib").Path(__file__).resolve().parent.parent)))
IMPORT_BIN = os.environ.get("YTM_IMPORT_BIN", str(__import__("pathlib").Path(__file__).resolve().parent.parent / "bin" / "ytm-import"))
sys.path.insert(0, WEB_DIR)
import web  # noqa: E402

_loader = importlib.machinery.SourceFileLoader("ytm_import_imp", IMPORT_BIN)
_spec = importlib.util.spec_from_loader("ytm_import_imp", _loader)
yi = importlib.util.module_from_spec(_spec)
_loader.exec_module(yi)


def csv_tmp(texto):
    f = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8")
    f.write(texto)
    f.close()
    return f.name


class TestDeteccionFuente(unittest.TestCase):
    def test_youtube_music_y_youtube(self):
        pid = "PLabcdefghijkLMN_-12"
        for url in (f"https://music.youtube.com/playlist?list={pid}",
                    f"https://www.youtube.com/watch?v=abcdefghijk&list={pid}&index=2",
                    f"https://youtu.be/abcdefghijk?list={pid}"):
            self.assertEqual(web.detectar_fuente_url(url), ("lista", pid), url)

    def test_ids_invalidos(self):
        for bad in ("short", "PL abc def ghijk", "PL;rm -rf /", "-PLabcdefghijkl", "PL$(id)abcdefgh"):
            tipo, _ = web.detectar_fuente_url(f"https://music.youtube.com/playlist?list={bad}")
            self.assertEqual(tipo, "error", bad)

    def test_sin_lista_o_sin_esquema(self):
        self.assertEqual(web.detectar_fuente_url("https://www.youtube.com/watch?v=abcdefghijk")[0], "error")
        self.assertEqual(web.detectar_fuente_url("music.youtube.com/playlist?list=PLabcdefghijkl")[0], "error")
        self.assertEqual(web.detectar_fuente_url("")[0], "error")
        self.assertEqual(web.detectar_fuente_url("https://evil.example/?list=PLabcdefghijkl")[0], "error")
        self.assertEqual(web.detectar_fuente_url("https://youtube.com.evil.example/?list=PLabcdefghijkl")[0], "error")

    def test_rechaza_spotify_apple_tidal(self):
        for url in ("https://music.apple.com/es/playlist/x/pl.123", "https://tidal.com/browse/playlist/abc"):
            tipo, msg = web.detectar_fuente_url(url)
            self.assertEqual(tipo, "error")
            self.assertIn("CSV", msg)


class TestEndpointImportar(unittest.TestCase):
    def setUp(self):
        self.client = web.app.test_client()
        self.tmp = tempfile.TemporaryDirectory()
        self.p = patch.object(web, "IMPORTAR_DIR", Path(self.tmp.name))
        self.p.start()
        self.p2 = patch.object(web, "cola", web.queue.Queue())   # que ningun worker lance nada
        self.p2.start()
        with web.trabajos_lock:
            web.trabajos.clear()

    def tearDown(self):
        self.p.stop()
        self.p2.stop()
        self.tmp.cleanup()
        with web.trabajos_lock:
            web.trabajos.clear()

    def test_apple_da_400(self):
        r = self.client.post("/api/importar", json={"url": "https://music.apple.com/es/playlist/x/pl.1"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("TuneMyMusic", r.get_json()["error"])
        r = self.client.post("/api/importar", json={"url": "https://open.spotify.com/playlist/abc"})
        self.assertEqual(r.status_code, 400)

    def test_url_ok_encola_lista(self):
        r = self.client.post("/api/importar", json={"url": "https://music.youtube.com/playlist?list=PLabcdefghijkl",
                                                   "nombre": "Mi lista", "silencio": True})
        self.assertEqual(r.status_code, 200)
        t = web.trabajos[0]
        self.assertEqual((t["modo"], t["ref"], t["extra"], t["silencio"]), ("lista", "PLabcdefghijkl", ["Mi lista"], True))
        self.assertTrue(t["importar"])
        self.assertEqual(self.client.get("/api/importar/" + r.get_json()["id"]).status_code, 200)
        self.assertEqual(self.client.get("/api/importar/nope").status_code, 404)

    def test_csv_ok(self):
        datos = {"csv": (io.BytesIO(b"Track Name,Artist Name(s)\nHola,Pepe\n"), "mi_lista.csv"), "silencio": "1"}
        r = self.client.post("/api/importar", data=datos, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        t = web.trabajos[0]
        self.assertEqual((t["modo"], t["extra"], t["silencio"]), ("takeout", ["mi_lista"], True))
        self.assertTrue(Path(t["ref"]).exists())
        self.assertEqual(oct(Path(t["ref"]).stat().st_mode & 0o777), "0o600")
        self.assertTrue(t["ref"].startswith(self.tmp.name))

    def test_csv_extension_y_tamano(self):
        r = self.client.post("/api/importar", data={"csv": (io.BytesIO(b"a,b\n"), "x.txt")},
                             content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)
        grande = b"a," + b"x" * (web.MAX_CSV + 10)
        r = self.client.post("/api/importar", data={"csv": (io.BytesIO(grande), "x.csv")},
                             content_type="multipart/form-data")
        self.assertEqual(r.status_code, 413)
        self.assertEqual(list(Path(self.tmp.name).glob("*.csv")), [])

    def test_csv_binario_y_vacio(self):
        for blob in (b"", b"a,b\n\x00\x01"):
            r = self.client.post("/api/importar", data={"csv": (io.BytesIO(blob), "x.csv")},
                                 content_type="multipart/form-data")
            self.assertEqual(r.status_code, 400)

    def test_nombre_limpio(self):
        self.assertEqual(web.limpiar_nombre("../a/b\x00c"), ".. a b c".strip(" ."))
        self.assertEqual(len(web.limpiar_nombre("x" * 500)), 80)
        self.assertEqual(web.limpiar_nombre("", "Def"), "Def")

    def test_informe_y_cola(self):
        ruta = Path(self.tmp.name) / "inf.json"
        ruta.write_text(json.dumps({"encontrados": ["a"], "dudosos": [{"pedido": "p", "elegido": "e"}],
                                    "no_encontrados": ["x", "y"], "fallidos": []}))
        inf = web.leer_informe(str(ruta))
        self.assertEqual((inf["n_encontrados"], inf["n_dudosos"], inf["n_no_encontrados"]), (1, 1, 2))
        self.assertIsNone(web.leer_informe(str(Path(self.tmp.name) / "no.json")))
        t = {"importar": True, "total": 4, "informe": inf}
        self.assertEqual(web.cola_importar(t)["resumen"]["no_encontrados"], 2)
        self.assertEqual(web.cola_importar({}), {})


class TestBienvenida(unittest.TestCase):
    def setUp(self):
        self.client = web.app.test_client()
        self.tmp = tempfile.TemporaryDirectory()
        self.p = patch.object(web, "USUARIOS", Path(self.tmp.name) / "usuarios.json")
        self.p.start()

    def tearDown(self):
        self.p.stop()
        self.tmp.cleanup()

    def test_sin_auth_401(self):
        self.assertEqual(self.client.get("/api/bienvenida").status_code, 401)

    def test_flag_por_usuario(self):
        quien = {"v": "ana"}
        with patch.object(web, "usuario_verificado", lambda: quien["v"]):
            self.assertFalse(self.client.get("/api/bienvenida").get_json()["vista"])
            self.assertTrue(self.client.post("/api/bienvenida").get_json()["vista"])
            self.assertTrue(self.client.get("/api/bienvenida").get_json()["vista"])
            quien["v"] = "luis"
            self.assertFalse(self.client.get("/api/bienvenida").get_json()["vista"])
        datos = json.loads(web.USUARIOS.read_text())
        self.assertEqual(list(datos), ["ana"])

    def test_verificacion_navidrome(self):
        class R:
            def __init__(self, ok): self.ok = ok
            def json(self): return {"subsonic-response": {"status": "ok" if self.ok else "failed"}}
        with web.app.test_request_context("/api/bienvenida?u=ana&t=x&s=y"):
            with patch.object(web.requests, "get", return_value=R(True)):
                self.assertEqual(web.usuario_verificado(), "ana")
            with patch.object(web.requests, "get", return_value=R(False)):
                self.assertIsNone(web.usuario_verificado())
        with web.app.test_request_context("/api/bienvenida?u=a;b&t=x&s=y"):
            self.assertIsNone(web.usuario_verificado())


class TestDeezer(unittest.TestCase):
    def test_urls(self):
        d = web.detectar_fuente_url
        self.assertEqual(d("https://www.deezer.com/es/playlist/123456"), ("deezer", "123456"))
        self.assertEqual(d("https://deezer.com/playlist/9?utm=x"), ("deezer", "9"))
        self.assertEqual(d("https://www.deezer.com/pt-br/playlist/77/"), ("deezer", "77"))
        self.assertEqual(d("https://link.deezer.com/s/abc123")[0], "deezer_enlace")
        for bad in ("https://www.deezer.com/playlist/abc", "https://www.deezer.com/album/12",
                    "https://deezer.com.evil.example/playlist/1", "http://www.deezer.com/playlist/1x"):
            self.assertEqual(d(bad)[0], "error", bad)

    def test_resolver_enlace_solo_hosts_deezer(self):
        class R:
            def __init__(s, code, loc): s.status_code, s.headers = code, {"Location": loc}
            def close(s): pass
        saltos = {"https://link.deezer.com/s/a": R(302, "https://www.deezer.com/es/playlist/42?x=1")}
        with patch.object(web.requests, "get", side_effect=lambda u, **k: saltos[u]):
            self.assertEqual(web.resolver_enlace_deezer("https://link.deezer.com/s/a"), "42")
        saltos = {"https://link.deezer.com/s/b": R(302, "https://evil.example/playlist/42")}
        with patch.object(web.requests, "get", side_effect=lambda u, **k: saltos[u]) as g:
            self.assertIsNone(web.resolver_enlace_deezer("https://link.deezer.com/s/b"))
            self.assertEqual(g.call_count, 1)

    def test_paginacion(self):
        def pista(i): return {"title": f"T{i}", "duration": 200 + i, "artist": {"name": "A"}, "album": {"title": "Al"}, "isrc": "X"}
        pag1 = {"data": [pista(i) for i in range(3)], "next": "https://api.deezer.com/playlist/5/tracks?limit=100&index=3"}
        pag2 = {"data": [pista(i) for i in range(3, 5)]}
        pag_evil = {"data": [pista(9)], "next": "https://evil.example/x"}
        def get(url, **k):
            class R:
                def __init__(s, d): s.d = d
                def json(s): return s.d
            if url.endswith("/playlist/5"): return R({"title": "Mi lista", "tracks": {}})
            return R(pag1 if url.endswith("index=0") else pag2)
        with patch.object(web.requests, "get", side_effect=get):
            titulo, filas = web.deezer_playlist("5")
        self.assertEqual((titulo, len(filas)), ("Mi lista", 5))
        self.assertEqual(filas[1], {"titulo": "T1", "artista": "A", "album": "Al", "dur": 201, "isrc": "X"})
        with patch.object(web.requests, "get", side_effect=lambda u, **k: type("R", (), {"json": lambda s: {"title": "t", "tracks": {}} if u.endswith("/7") else pag_evil})()) as g:
            _, filas = web.deezer_playlist("7")
        self.assertEqual(len(filas), 1)
        with self.assertRaises(ValueError):
            web.deezer_playlist("1; rm")
        with patch.object(web.requests, "get", side_effect=lambda u, **k: type("R", (), {"json": lambda s: {"error": {}}})()):
            with self.assertRaises(ValueError):
                web.deezer_playlist("8")

    def test_tope_1500(self):
        big = {"data": [{"title": f"T{i}", "duration": 1} for i in range(100)], "next": "https://api.deezer.com/playlist/5/tracks?index=1"}
        def get(u, **k):
            return type("R", (), {"json": lambda s: {"title": "t", "tracks": {}} if u.endswith("/5") else big})()
        with patch.object(web.requests, "get", side_effect=get):
            _, filas = web.deezer_playlist("5")
        self.assertEqual(len(filas), 1500)

    def test_endpoint_encola_takeout_con_csv_interno(self):
        tmp = tempfile.TemporaryDirectory()
        fila = {"titulo": "Hola, mundo", "artista": "Pepe", "album": "D", "dur": 100, "isrc": "Z"}
        with patch.object(web, "IMPORTAR_DIR", Path(tmp.name)), patch.object(web, "cola", web.queue.Queue()), \
             patch.object(web, "deezer_playlist", return_value=("Lista Dz", [fila])):
            with web.trabajos_lock:
                web.trabajos.clear()
            r = web.app.test_client().post("/api/importar", json={"url": "https://www.deezer.com/es/playlist/12", "silencio": True})
            self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
            t = web.trabajos[0]
            self.assertEqual((t["modo"], t["extra"], t["silencio"]), ("takeout", ["Lista Dz"], True))
            filas = yi.leer_csv(t["ref"])
            self.assertEqual(filas[0]["titulo"], "Hola, mundo")
            self.assertEqual(filas[0]["dur"], 100)
            with web.trabajos_lock:
                web.trabajos.clear()
        tmp.cleanup()


def _embed_html(entity):
    datos = {"props": {"pageProps": {"state": {"data": {"entity": entity}}}}}
    return f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(datos)}</script></html>'


def _resp(status=200, js=None, text=""):
    class R:
        status_code = status
        def json(s): return js
    r = R()
    r.text = text
    return r


class TestSpotify(unittest.TestCase):
    ID = "3cEYpjA9oz9GiPac4AsH4n"

    def setUp(self):
        web._spotify_api.update(caida_hasta=0.0, token=None, token_hasta=0.0)

    def test_urls(self):
        d = web.detectar_fuente_url
        self.assertEqual(d(f"https://open.spotify.com/playlist/{self.ID}?si=abc"), ("spotify", f"playlist:{self.ID}"))
        self.assertEqual(d(f"https://open.spotify.com/intl-es/playlist/{self.ID}"), ("spotify", f"playlist:{self.ID}"))
        self.assertEqual(d(f"https://open.spotify.com/album/{self.ID}")[0], "spotify")
        self.assertEqual(d("https://spotify.link/abcDEF")[0], "spotify_enlace")
        self.assertEqual(d("https://spotify.app.link/xyz")[0], "spotify_enlace")
        for bad in ("https://open.spotify.com/playlist/corto", f"https://open.spotify.com/track/{self.ID}",
                    f"https://open.spotify.com.evil.example/playlist/{self.ID}",
                    f"http://open.spotify.com/playlist/{self.ID}x", "https://www.spotify.com/es/"):
            self.assertEqual(d(bad)[0], "error", bad)

    def test_resolver_solo_hosts_spotify(self):
        loc = {"https://spotify.link/a": ("https://spotify.app.link/b", 302),
               "https://spotify.app.link/b": (f"https://open.spotify.com/playlist/{self.ID}?si=1", 302)}
        def get(u, **k):
            r = _resp(loc[u][1]); r.headers = {"Location": loc[u][0]}; r.close = lambda: None
            return r
        with patch.object(web.requests, "get", side_effect=get):
            self.assertEqual(web.resolver_enlace_spotify("https://spotify.link/a"), f"playlist:{self.ID}")
        loc = {"https://spotify.link/a": ("https://evil.example/x", 302)}
        with patch.object(web.requests, "get", side_effect=get) as g:
            self.assertIsNone(web.resolver_enlace_spotify("https://spotify.link/a"))
            self.assertEqual(g.call_count, 1)

    def test_extraer_embed(self):
        html = _embed_html({"type": "playlist", "name": "Mi lista", "trackList": [
            {"title": "Api", "subtitle": "Odiseo,\xa0Otro", "duration": 376000},
            {"title": "Sin dur", "subtitle": "Solo"}, {"subtitle": "sin titulo"}]})
        tipo, nombre, filas = web.extraer_embed_spotify(html)
        self.assertEqual((tipo, nombre, len(filas)), ("playlist", "Mi lista", 2))
        self.assertEqual(filas[0], {"titulo": "Api", "artista": "Odiseo", "artistas": ["Odiseo", "Otro"],
                                    "album": "", "dur": 376, "isrc": ""})
        self.assertIsNone(filas[1]["dur"])
        alb = web.extraer_embed_spotify(_embed_html({"type": "album", "name": "Disco", "trackList": [{"title": "t", "subtitle": "a"}]}))
        self.assertEqual(alb[2][0]["album"], "Disco")
        for bad in ("<html></html>", _embed_html({"type": "playlist", "name": "x", "trackList": []})):
            with self.assertRaises(ValueError):
                web.extraer_embed_spotify(bad)

    def test_api_403_cae_al_embed_y_se_cachea(self):
        html = _embed_html({"type": "playlist", "name": "Lista", "trackList": [{"title": f"t{i}", "subtitle": "a", "duration": 1000} for i in range(100)]})
        llamadas = []
        def post(url, **k): llamadas.append(url); return _resp(200, {"access_token": "T", "expires_in": 3600})
        def get(url, **k):
            llamadas.append(url)
            return _resp(403) if "api.spotify.com" in url else _resp(200, text=html)
        with patch.object(web, "_spotify_credenciales", return_value=("id", "sec")), \
             patch.object(web.requests, "post", side_effect=post), patch.object(web.requests, "get", side_effect=get):
            nombre, filas, aviso = web.spotify_lista(f"playlist:{self.ID}")
            self.assertEqual((nombre, len(filas)), ("Lista", 100))
            self.assertIn("100", aviso)
            self.assertIn("Exportify", aviso)
            n = len([u for u in llamadas if "api" in u])
            web.spotify_lista(f"playlist:{self.ID}")          # cacheado 6 h: no vuelve a la API
            self.assertEqual(len([u for u in llamadas if "api" in u]), n)
        self.assertGreater(web._spotify_api["caida_hasta"], time_now() + 5 * 3600)

    def test_embed_corto_sin_aviso(self):
        html = _embed_html({"type": "playlist", "name": "L", "trackList": [{"title": "t", "subtitle": "a"}]})
        with patch.object(web, "_spotify_credenciales", return_value=None), \
             patch.object(web.requests, "get", return_value=_resp(200, text=html)):
            self.assertEqual(web.spotify_lista(f"playlist:{self.ID}")[2], "")

    def test_api_ok_pagina_y_tope(self):
        def post(url, **k): return _resp(200, {"access_token": "T", "expires_in": 3600})
        def get(url, **k):
            if url.endswith(self.ID) and "tracks" not in url:
                return _resp(200, {"name": "Premium"})
            items = [{"track": {"name": "t", "artists": [{"name": "A"}], "album": {"name": "Al"}, "duration_ms": 1000,
                                "external_ids": {"isrc": "I"}}} for _ in range(50)]
            return _resp(200, {"items": items, "next": "https://api.spotify.com/v1/x?offset=50"})
        with patch.object(web, "_spotify_credenciales", return_value=("id", "sec")), \
             patch.object(web.requests, "post", side_effect=post), patch.object(web.requests, "get", side_effect=get):
            nombre, filas, aviso = web.spotify_lista(f"playlist:{self.ID}")
        self.assertEqual((nombre, len(filas), aviso), ("Premium", 1500, ""))
        self.assertEqual(filas[0]["isrc"], "I")

    def test_id_invalido_y_endpoint(self):
        with self.assertRaises(ValueError):
            web.spotify_lista("playlist:corto")
        tmp = tempfile.TemporaryDirectory()
        fila = {"titulo": "Api", "artista": "Odiseo", "artistas": ["Odiseo", "X"], "album": "", "dur": 376, "isrc": ""}
        with patch.object(web, "IMPORTAR_DIR", Path(tmp.name)), patch.object(web, "cola", web.queue.Queue()), \
             patch.object(web, "spotify_lista", return_value=("Mi lista", [fila], "AVISO")):
            with web.trabajos_lock:
                web.trabajos.clear()
            c = web.app.test_client()
            r = c.post("/api/importar", json={"url": f"https://open.spotify.com/playlist/{self.ID}?si=1", "silencio": True})
            self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
            self.assertEqual(r.get_json()["aviso"], "AVISO")
            t = web.trabajos[0]
            self.assertEqual((t["modo"], t["extra"], t["silencio"]), ("takeout", ["Mi lista"], True))
            f = yi.leer_csv(t["ref"])[0]
            self.assertEqual((f["titulo"], f["artistas"], f["dur"]), ("Api", ["Odiseo", "X"], 376))
            self.assertEqual(c.get("/api/importar/" + r.get_json()["id"]).get_json()["aviso"], "AVISO")
            with web.trabajos_lock:
                web.trabajos.clear()
        tmp.cleanup()


def time_now():
    import time
    return time.time()


class TestCSV(unittest.TestCase):
    def test_exportify(self):
        r = yi.leer_csv(csv_tmp('"Track URI","Track Name","Album Name","Artist Name(s)","Duration (ms)"\n'
                                '"u","Hello","25","Adele","295000"\n"u","Dos, coma","X","A;B","200000"\n'))
        self.assertEqual(r[0], {"titulo": "Hello", "artista": "Adele", "artistas": ["Adele"], "album": "25", "dur": 295})
        self.assertEqual(r[1]["artistas"], ["A", "B"])
        self.assertEqual(r[1]["titulo"], "Dos, coma")

    def test_tunemymusic_cabeceras_mixtas(self):
        r = yi.leer_csv(csv_tmp("TRACK NAME,artist name,Album\nHola,Pepe,Disco\n"))
        self.assertEqual((r[0]["titulo"], r[0]["artista"], r[0]["album"], r[0]["dur"]), ("Hola", "Pepe", "Disco", None))

    def test_generico_punto_y_coma_y_duracion(self):
        r = yi.leer_csv(csv_tmp("Title;Artist;Duration\nUno;Yo;3:25\nDos;Tu;180\n"))
        self.assertEqual([x["dur"] for x in r], [205, 180])

    def test_takeout_ids(self):
        r = yi.leer_csv(csv_tmp("Video ID,Timestamp\nabcdefghijk,2020\nbad,2020\n"))
        self.assertEqual(r, [{"id": "abcdefghijk"}])
        r = yi.leer_csv(csv_tmp("abcdefghijk\nzzzzzzzzzzz\n"))
        self.assertEqual(len(r), 2)

    def test_limites(self):
        filas = "Track Name,Artist\n" + "".join(f"t{i},a\n" for i in range(yi.MAX_FILAS_CSV + 1))
        with self.assertRaises(ValueError):
            yi.leer_csv(csv_tmp(filas))
        with self.assertRaises(ValueError):
            yi.leer_csv(csv_tmp("a,b\n\x00"))


class TestEmparejamiento(unittest.TestCase):
    C = [
        {"videoId": "live", "title": "Hello (Live)", "artists": [{"name": "Adele"}], "duration_seconds": 310},
        {"videoId": "ok", "title": "Hello", "artists": [{"name": "Adele"}], "duration_seconds": 296},
        {"videoId": "kara", "title": "Hello (Karaoke)", "artists": [{"name": "Otros"}], "duration_seconds": 295},
    ]

    def test_prefiere_duracion_y_original(self):
        c, _, estado = yi.elegir_candidato(self.C, "Hello", ["Adele"], 295)
        self.assertEqual((c["videoId"], estado), ("ok", "seguro"))

    def test_penaliza_live_si_original_no_lo_lleva(self):
        c, _, estado = yi.elegir_candidato([self.C[0]], "Hello", ["Adele"], 295)
        self.assertIn(estado, ("dudoso", "no"))
        # si el original ya es live, no penaliza
        c2, p2, _ = yi.elegir_candidato([self.C[0]], "Hello (Live)", ["Adele"], 310)
        self.assertGreater(p2, 0.9)

    def test_parentesis(self):
        orig = {"videoId": "o", "title": "Hello", "artists": [{"name": "Adele"}], "duration_seconds": 295}
        ins = {"videoId": "i", "title": "Hello (From the Inside)", "artists": [{"name": "Adele"}], "duration_seconds": 298}
        c, _, _ = yi.elegir_candidato([ins, orig], "Hello", ["Adele"], 295)
        self.assertEqual(c["videoId"], "o")
        c, _, estado = yi.elegir_candidato([ins], "Hello", ["Adele"], 295)
        self.assertEqual(estado, "dudoso")
        # sufijo tras " - " y leves
        rem = dict(orig, videoId="r", title="Hello - Remastered 2015")
        self.assertGreater(yi.puntuar_candidato(rem, "Hello", ["Adele"], 295), yi.UMBRAL_SEGURO)
        self.assertLess(yi.puntuar_candidato(rem, "Hello", ["Adele"], 295), yi.puntuar_candidato(orig, "Hello", ["Adele"], 295))
        ac = dict(orig, title="Hello - Acoustic")
        self.assertLess(yi.puntuar_candidato(ac, "Hello", ["Adele"], 295), yi.UMBRAL_SEGURO)
        # si el original ya lo lleva, no penaliza
        self.assertGreater(yi.puntuar_candidato(ins, "Hello (From the Inside)", ["Adele"], 298), 0.9)

    def test_no_encontrado(self):
        c, _, estado = yi.elegir_candidato([self.C[2]], "Otra cosa distinta", ["Adele"], 100)
        self.assertEqual((c, estado), (None, "no"))
        self.assertEqual(yi.elegir_candidato([], "x", [], None)[2], "no")


if __name__ == "__main__":
    unittest.main()
