"""Adaptador YouTube Data API v3 (cuentayt.YTDataAPI) y seleccion oauth/cookies en importaciones."""
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

WEB_DIR = os.environ.get("YTM_WEB_DIR", os.environ.get("YTM_DIR", str(__import__("pathlib").Path(__file__).resolve().parent.parent)))
sys.path.insert(0, WEB_DIR)
import cuentayt  # noqa: E402

TOKEN = {"scope": "s", "token_type": "Bearer", "access_token": "AT", "refresh_token": "RT",
         "expires_at": int(time.time()) + 3600, "expires_in": 3600}


class Resp:
    def __init__(self, datos, status=200):
        self._d, self.status_code = datos, status

    def json(self):
        return self._d


class FakeHttp:
    """GET -> respuesta segun recurso; POST -> refresco de token. Guarda las llamadas."""
    def __init__(self, rutas):
        self.rutas, self.gets, self.posts = rutas, [], []

    def get(self, url, params=None, headers=None):
        recurso = url.rsplit("/", 1)[1]
        self.gets.append((recurso, dict(params or {}), dict(headers or {})))
        r = self.rutas[recurso]
        return r.pop(0) if isinstance(r, list) else r

    def post(self, url, data=None):
        self.posts.append((url, dict(data or {})))
        return Resp({"access_token": "NUEVO", "expires_in": 3600})


def item(vid, titulo, canal, iid=None):
    return {"id": iid or "i" + vid, "snippet": {"title": titulo, "videoOwnerChannelTitle": canal,
                                                 "videoOwnerChannelId": "UC" + vid,
                                                 "resourceId": {"videoId": vid}},
            "contentDetails": {"videoId": vid}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.etc = Path(self.tmp.name)
        (self.etc / "oauth").mkdir()
        (self.etc / "google-oauth.env").write_text("GOOGLE_CLIENT_ID=id\nGOOGLE_CLIENT_SECRET=sec\n")
        self.p = [patch.object(cuentayt, "ETC", self.etc),
                  patch.object(cuentayt, "GOOGLE_ENV", self.etc / "google-oauth.env")]
        for p in self.p:
            p.start()
        self.tok = self.etc / "oauth" / "admin.json"
        self.tok.write_text(json.dumps(TOKEN))

    def tearDown(self):
        for p in self.p:
            p.stop()
        self.tmp.cleanup()

    def api(self, rutas):
        http = FakeHttp(rutas)
        return cuentayt.YTDataAPI(self.tok, sesion=http), http


class TestAdaptador(Base):
    def test_library_playlists_con_paginacion(self):
        a, http = self.api({"playlists": [
            Resp({"items": [{"id": "PL1", "snippet": {"title": "Uno"}, "contentDetails": {"itemCount": 3}}],
                  "nextPageToken": "P2"}),
            Resp({"items": [{"id": "PL2", "snippet": {"title": "Dos"}, "contentDetails": {"itemCount": 5}}]})]})
        listas = a.get_library_playlists(limit=200)
        self.assertEqual([(p["playlistId"], p["title"], p["count"]) for p in listas],
                         [("PL1", "Uno", 3), ("PL2", "Dos", 5)])
        self.assertEqual(http.gets[0][1]["mine"], "true")
        self.assertEqual(http.gets[1][1]["pageToken"], "P2")
        self.assertEqual(http.gets[0][2]["Authorization"], "Bearer AT")
        self.assertFalse(http.posts)            # token vigente: sin refrescar

    def test_liked_songs_forma_ytmusicapi(self):
        a, http = self.api({
            "playlistItems": [Resp({"items": [item("v1", "Tema", "Artista - Topic"),
                                              item("v2", "Private video", "x"),
                                              item("v3", "Otro", "")], "nextPageToken": "N"}),
                              Resp({"items": [item("v4", "Cuarto", "Banda")]})],
            "videos": [Resp({"items": [{"id": "v1", "contentDetails": {"duration": "PT3M45S"}},
                                       {"id": "v4", "contentDetails": {"duration": "PT1H2M3S"}}]})]})
        datos = a.get_liked_songs(limit=5000)
        self.assertEqual(http.gets[0][1]["playlistId"], "LL")
        tr = datos["tracks"]
        self.assertEqual([t["videoId"] for t in tr], ["v1", "v3", "v4"])   # sin el privado
        self.assertEqual(tr[0]["artists"], [{"name": "Artista", "id": "UCv1"}])   # sin " - Topic"
        self.assertEqual(tr[0]["duration_seconds"], 225)
        self.assertEqual(tr[0]["duration"], "3:45")
        self.assertEqual(tr[1]["artists"], [])
        self.assertIsNone(tr[1]["duration_seconds"])
        self.assertEqual(tr[2]["duration_seconds"], 3723)
        self.assertIsNone(tr[0]["album"])

    def test_limite_y_lotes_de_50_videos(self):
        items = [item(f"v{i:03d}", f"T{i}", "A") for i in range(50)]
        a, http = self.api({"playlistItems": [Resp({"items": items, "nextPageToken": "N"}),
                                              Resp({"items": [item("vzzz", "Z", "A")]})],
                            "videos": Resp({"items": []}),
                            "playlists": Resp({"items": [{"snippet": {"title": "Mi lista"}}]})})
        d = a.get_playlist("VLPLabc", limit=None)
        self.assertEqual(len(d["tracks"]), 51)
        self.assertEqual(d["title"], "Mi lista")
        vids = [g for g in http.gets if g[0] == "videos"]
        self.assertEqual(len(vids), 2)                       # 50 + 1
        self.assertEqual(len(vids[0][1]["id"].split(",")), 50)
        self.assertEqual(http.gets[1][1]["playlistId"], "PLabc")   # sin el prefijo VL
        a2, _ = self.api({"playlistItems": Resp({"items": items}), "videos": Resp({"items": []})})
        self.assertEqual(len(a2.get_playlist("LL", limit=10)["tracks"]), 10)

    def test_refresca_token_caducado_y_lo_cachea(self):
        self.tok.write_text(json.dumps(dict(TOKEN, expires_at=int(time.time()) - 10)))
        a, http = self.api({"playlists": Resp({"items": []})})
        a.get_library_playlists()
        a.get_library_playlists()
        self.assertEqual(len(http.posts), 1)
        self.assertEqual(http.posts[0][1]["grant_type"], "refresh_token")
        self.assertEqual(http.posts[0][1]["refresh_token"], "RT")
        self.assertEqual(http.gets[1][2]["Authorization"], "Bearer NUEVO")

    def test_401_reintenta_con_token_nuevo(self):
        a, http = self.api({"playlists": [Resp({}, 401), Resp({"items": []})]})
        self.assertEqual(a.get_library_playlists(), [])
        self.assertEqual(len(http.posts), 1)

    def test_error_http(self):
        a, _ = self.api({"playlists": Resp({}, 403)})
        with self.assertRaises(RuntimeError):
            a.get_library_playlists()

    def test_otros_metodos_van_a_ytmusic_anonimo(self):
        a, _ = self.api({})
        with patch("ytmusicapi.YTMusic") as yt:
            yt.return_value.search.return_value = ["r"]
            self.assertEqual(a.search("x"), ["r"])
            yt.assert_called_once_with()      # sin sesion
        with self.assertRaises(AttributeError):
            a._privado


class TestSeleccion(Base):
    def test_oauth_si_existe(self):
        self.assertIsInstance(cuentayt.abrir_import("admin"), cuentayt.YTDataAPI)
        self.assertIsInstance(cuentayt.abrir_import(""), cuentayt.YTDataAPI)

    def test_cookies_si_no_hay_oauth(self):
        (self.etc / "auth-alice.json").write_text(json.dumps({"Cookie": "c"}))
        with patch("ytmusicapi.YTMusic") as yt:
            cuentayt.abrir_import("alice")
            yt.assert_called_once_with(str(self.etc / "auth-alice.json"))

    def test_anonimo_sin_nada(self):
        with patch("ytmusicapi.YTMusic") as yt:
            cuentayt.abrir_import("nadie")
            yt.assert_called_once_with()

    def test_tiene_cuenta(self):
        self.assertTrue(cuentayt.tiene_cuenta("admin"))              # oauth/admin.json
        self.assertFalse(cuentayt.tiene_cuenta("alice"))
        (self.etc / "auth-alice.json").write_text(json.dumps({"Cookie": "c"}))
        self.assertTrue(cuentayt.tiene_cuenta("alice"))
        self.tok.unlink()
        self.assertFalse(cuentayt.tiene_cuenta("admin"))
        (self.etc / "auth.json").write_text(json.dumps({"Cookie": "c"}))
        self.assertTrue(cuentayt.tiene_cuenta("admin"))

    def test_abrir_con_fichero_oauth_no_rompe(self):
        self.assertIsInstance(cuentayt.abrir(self.tok), cuentayt.YTDataAPI)


class TestYtmImport(unittest.TestCase):
    def setUp(self):
        loader = importlib.machinery.SourceFileLoader("ytm_import_d", str(__import__("pathlib").Path(__file__).resolve().parent.parent / "bin" / "ytm-import"))
        spec = importlib.util.spec_from_loader("ytm_import_d", loader)
        self.yi = importlib.util.module_from_spec(spec)
        loader.exec_module(self.yi)
        self.tmp = tempfile.TemporaryDirectory()
        self.etc = Path(self.tmp.name)
        (self.etc / "oauth").mkdir()
        (self.etc / "google-oauth.env").write_text("GOOGLE_CLIENT_ID=id\nGOOGLE_CLIENT_SECRET=sec\n")
        self.env = patch.dict(os.environ, {"YTM_ETC": str(self.etc)})
        self.env.start()
        self.p = [patch.object(cuentayt, "ETC", self.etc),
                  patch.object(cuentayt, "GOOGLE_ENV", self.etc / "google-oauth.env")]
        for p in self.p:
            p.start()
        self.yi.AUTH = self.etc / "auth.json"
        self.yi.CUENTA = ""

    def tearDown(self):
        for p in self.p:
            p.stop()
        self.env.stop()
        self.tmp.cleanup()

    def test_importacion_usa_oauth_y_el_resto_cookies(self):
        (self.etc / "oauth" / "admin.json").write_text(json.dumps(TOKEN))
        self.assertIsInstance(self.yi.yt(importacion=True), cuentayt.YTDataAPI)
        with patch.object(self.yi, "YTMusic") as yt:      # modos que no son de importacion: sin cambios
            self.yi.yt()
            yt.assert_called_once_with()                  # no hay auth.json -> anonimo

    def test_sin_oauth_cookies(self):
        self.yi.AUTH.write_text(json.dumps({"Cookie": "c"}))
        with patch.object(cuentayt, "abrir", return_value="COOKIES") as ab:
            self.assertEqual(self.yi.yt(importacion=True), "COOKIES")
            ab.assert_called_once_with(self.yi.AUTH)

    def test_cuenta_alice_oauth(self):
        self.yi.CUENTA = "alice"
        self.yi.AUTH = self.etc / "auth-alice.json"
        self.assertNotIsInstance(self.yi.yt(importacion=True), cuentayt.YTDataAPI)
        (self.etc / "oauth" / "alice.json").write_text(json.dumps(TOKEN))
        self.assertIsInstance(self.yi.yt(importacion=True), cuentayt.YTDataAPI)

    def test_con_sesion_acepta_oauth(self):
        with self.assertRaises(SystemExit):
            self.yi.con_sesion()
        (self.etc / "oauth" / "admin.json").write_text(json.dumps(TOKEN))
        self.yi.con_sesion()
        # normaliza lee la forma del adaptador
        t = self.yi.normaliza([{"videoId": "v", "title": "T", "artists": [{"name": "A"}], "album": None,
                                "duration_seconds": 10}])
        self.assertEqual((t[0]["artista"], t[0]["duracion"]), ("A", 10))


if __name__ == "__main__":
    unittest.main()
