import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

sys.path.insert(0, __import__("os").environ.get("YTM_DIR", str(__import__("pathlib").Path(__file__).resolve().parent.parent)))
import web  # noqa: E402
import web_session


class TestWebUI(unittest.TestCase):
    def setUp(self):
        self.client = web.app.test_client()

    def test_static_shell_and_assets(self):
        for path, ctype in [
            ("/", "text/html"),
            ("/manifest.webmanifest", "application/manifest+json"),
            ("/sw.js", "application/javascript"),
            ("/static/style.css", "text/css"),
            ("/static/api.js", "javascript"),
            ("/static/player.js", "javascript"),
            ("/static/app.js", "javascript"),
        ]:
            with self.client.get(path) as resp:
                self.assertEqual(resp.status_code, 200, f"failed {path}")
                self.assertIn(ctype, resp.content_type, f"bad content-type on {path}")

    def test_index_html_modern_elements(self):
        with self.client.get("/") as resp:
            html = resp.get_data(as_text=True)
        self.assertIn('id="modal-dialog"', html)
        self.assertIn('closedby="any"', html)
        self.assertIn('class="mobile-topbar"', html)
        self.assertIn('id="btn-downloads-mob"', html)
        self.assertIn('id="btn-mute"', html)
        self.assertIn('id="btn-q-shuffle"', html)
        self.assertIn('id="btn-q-repeat"', html)
        self.assertIn('id="seek-bar"', html)
        self.assertIn('id="vol-bar"', html)

    def test_style_css_design_and_slider_rules(self):
        with self.client.get("/static/style.css") as resp:
            css = resp.get_data(as_text=True)
        # Design rules: system-ui font, max font-weight 600, background on html
        self.assertIn("system-ui", css)
        self.assertIsNone(
            re.search(r"font-weight\s*:\s*(700|800|900|bold|bolder)", css),
            "style.css must not exceed font-weight 600",
        )
        # Modern Web Guidance: slider rules & fallbacks
        self.assertIn("::-webkit-slider-runnable-track", css)
        self.assertIn("::-webkit-slider-thumb", css)
        self.assertIn("::-moz-range-track", css)
        self.assertIn("::-moz-range-progress", css)
        self.assertIn("::-moz-range-thumb", css)
        self.assertIn("@supports not (opacity: progress(1, 0, 100))", css)
        self.assertIn("text-wrap: balance", css)
        self.assertIn("env(safe-area-inset-bottom, 0px)", css)

    def test_js_in_place_updates_and_features(self):
        with self.client.get("/static/app.js") as resp:
            app_js = resp.get_data(as_text=True)
        with self.client.get("/static/player.js") as resp:
            player_js = resp.get_data(as_text=True)
        self.assertIn("HTMLDialogElement.prototype", app_js)
        self.assertIn('insertAdjacentHTML("beforeend"', app_js)
        self.assertIn("ALBUM_SORTS", app_js)
        self.assertIn("updateDownloadsListInPlace", app_js)
        self.assertIn("syncSliderValue", player_js)
        self.assertIn("startRadioFromSong", player_js)
        self.assertIn("playShuffled", player_js)
        self.assertIn("toggleMute", player_js)

    def test_artist_follow_ui_and_no_voseo(self):
        with self.client.get("/") as resp:
            html = resp.get_data(as_text=True)
        with self.client.get("/static/api.js") as resp:
            api_js = resp.get_data(as_text=True)
        with self.client.get("/static/app.js") as resp:
            app_js = resp.get_data(as_text=True)
        with self.client.get("/static/style.css") as resp:
            css = resp.get_data(as_text=True)

        self.assertIn("artistaPorNombre", api_js)
        for token in (
            "Seguir (solo novedades)",
            "Seguir y bajar todo",
            "Bajar todo",
            "art-follow-controls",
            "art-yt-section",
            "fol-add-all",
            "renderFollowButtonsHTML",
            "findArtistFollowState",
            "artistRenderSeq",
        ):
            self.assertIn(token, app_js)

        for voseo in ("usás", "seguís", "tenés"):
            self.assertNotIn(voseo, html)
            self.assertNotIn(voseo, app_js)

        self.assertIn("var(--target-size)", css)

    def test_api_artista_por_nombre_and_id(self):
        web.artistas_cache.clear()
        web.artistas_nombre_cache.clear()
        fake_yt = MagicMock()
        fake_yt.get_artist.return_value = {
            "name": "Marta Santos",
            "thumbnails": [],
            "albums": {"results": []},
            "singles": {"results": []},
        }
        with tempfile.TemporaryDirectory() as tmp:
            subs_file = Path(tmp) / "suscripciones.json"
            subs_file.write_text(
                json.dumps(
                    [{"tipo": "artista", "id": "UCE07iF5fbvZTKdRFyq_IABQ", "nombre": "Marta Santos"}]
                )
            )
            with patch.object(web, "SUSCRIPCIONES", subs_file), \
                 patch.object(web, "api", return_value=fake_yt), \
                 patch.object(web, "artistas_de") as mock_search, \
                 patch.object(web, "albumes_en_biblioteca", return_value=set()), \
                 patch.object(web, "canciones_en_biblioteca", return_value=set()), \
                 patch.object(web, "ids_descargados", return_value=set()):
                with self.client.get("/api/artista?nombre=Marta+Santos") as resp:
                    self.assertEqual(resp.status_code, 200)
                    data = json.loads(resp.data)
                    self.assertEqual(data["id"], "UCE07iF5fbvZTKdRFyq_IABQ")
                mock_search.assert_not_called()

                with self.client.get("/api/artista?id=UCE07iF5fbvZTKdRFyq_IABQ") as resp:
                    self.assertEqual(resp.status_code, 200)

            with patch.object(web, "SUSCRIPCIONES", subs_file), \
                 patch.object(web, "api", return_value=fake_yt), \
                 patch.object(web, "artistas_de", return_value=[
                     {"id": "UC_OTRO_12345", "nombre": "Otro", "portada": ""},
                     {"id": "UC_EXACTO_1234", "nombre": "Artista Nuevo", "portada": ""},
                 ]), \
                 patch.object(web, "albumes_en_biblioteca", return_value=set()), \
                 patch.object(web, "canciones_en_biblioteca", return_value=set()), \
                 patch.object(web, "ids_descargados", return_value=set()):
                with self.client.get("/api/artista?nombre=Artista+Nuevo") as resp:
                    self.assertEqual(resp.status_code, 200)
                    data = json.loads(resp.data)
                    self.assertEqual(data["id"], "UC_EXACTO_1234")

            with patch.object(web, "SUSCRIPCIONES", subs_file), \
                 patch.object(web, "artistas_de", return_value=[{"id": "UC_OTRO_12345", "nombre": "Otro", "portada": ""}]):
                with self.client.get("/api/artista?nombre=InexistenteXYZ") as resp:
                    self.assertEqual(resp.status_code, 404)

        with self.client.get("/api/artista") as resp:
            self.assertEqual(resp.status_code, 400)
        with self.client.get("/api/artista?id=bad") as resp:
            self.assertEqual(resp.status_code, 400)

    def test_api_cola_includes_todo_flag(self):
        with web.trabajos_lock:
            saved = list(web.trabajos)
            web.trabajos[:] = [
                {
                    "id": "UC12345678",
                    "titulo": "Artista",
                    "artista": "",
                    "portada": "",
                    "modo": "seguir",
                    "estado": "bajando",
                    "hechos": 0,
                    "ultima": "",
                    "extra": ["--todo"],
                },
                {
                    "id": "UC87654321",
                    "titulo": "Artista 2",
                    "artista": "",
                    "portada": "",
                    "modo": "seguir",
                    "estado": "en cola",
                    "hechos": 0,
                    "ultima": "",
                    "extra": [],
                },
            ]
        try:
            with self.client.get("/api/cola") as resp:
                self.assertEqual(resp.status_code, 200)
                items = json.loads(resp.data)
                self.assertTrue(items[0]["todo"])
                self.assertFalse(items[1]["todo"])
        finally:
            with web.trabajos_lock:
                web.trabajos[:] = saved

    def test_api_gustos_and_resumen(self):
        with self.client.get("/api/gustos") as resp:
            self.assertEqual(resp.status_code, 200)
            data = json.loads(resp.data)
            self.assertIsInstance(data, dict)

        with self.client.get("/api/resumen") as resp_res:
            self.assertEqual(resp_res.status_code, 200)
            res_data = json.loads(resp_res.data)
            self.assertIn("temas", res_data)
            self.assertIn("escuchas", res_data)

    def test_subsonic_proxy_ping(self):
        fake = Mock(status_code=200, content=b'{"subsonic-response":{"status":"ok"}}',
                    headers={"Content-Type": "application/json"})
        with patch.object(web.requests, "request", return_value=fake):
            with self.client.get("/rest/ping.view?f=json") as resp:
                self.assertEqual(resp.status_code, 200)
                data = json.loads(resp.data)
                self.assertIn("subsonic-response", data)

    def test_redesign_assets_favicon_and_lyrics_drawer(self):
        with self.client.get("/favicon.ico") as resp:
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.data[:4], b"\x00\x00\x01\x00")
        with self.client.get("/static/atmosphere.js") as resp:
            self.assertEqual(resp.status_code, 200)
            self.assertIn("javascript", resp.content_type)
            atm_js = resp.get_data(as_text=True)
            self.assertIn("detectTasteProfile", atm_js)
            self.assertIn("extractColorsFromCover", atm_js)

        with self.client.get("/") as resp:
            html = resp.get_data(as_text=True)
        for token in ('id="ambient-bg"', 'id="lyrics-drawer"', 'id="btn-lyrics"', 'id="btn-user-pill"', '/favicon.ico'):
            self.assertIn(token, html)

        with self.client.get("/static/api.js") as resp:
            self.assertIn("letra:", resp.get_data(as_text=True))

        with self.client.get("/static/app.js") as resp:
            app_js = resp.get_data(as_text=True)
        for token in ("atmosphere", "toggleLyricsDrawer", "home-hero", "theme-swatches"):
            self.assertIn(token, app_js)

        with self.client.get("/static/style.css") as resp:
            css = resp.get_data(as_text=True)
        self.assertNotIn("background-clip: text", css)
        self.assertIn("backdrop-filter", css)
        self.assertIn("prefers-reduced-motion", css)

        with self.client.get("/sw.js") as resp:
            self.assertIn(f"musiquita-shell-{web_session.VERSION}", resp.get_data(as_text=True))

    def test_app_polish_sidebar_player_and_now_playing(self):
        with self.client.get("/") as resp:
            html = resp.get_data(as_text=True)
        for token in (
            'id="btn-quick-search"',
            'id="sidebar-playlists"',
            'id="btn-sb-new-pl"',
            'id="btn-now-playing"',
            'id="now-playing-view"',
            'id="np-seek-bar"',
            'id="np-lyrics-body"',
            'id="np-queue-list"',
        ):
            self.assertIn(token, html)

        with self.client.get("/static/app.js") as resp:
            app_js = resp.get_data(as_text=True)
        for token in ("refreshSidebarPlaylists", "openNowPlaying", "toggleNowPlaying", "np-radio", "openQueueDrawer"):
            self.assertIn(token, app_js)

        with self.client.get("/static/style.css") as resp:
            css = resp.get_data(as_text=True)
        for token in (".now-playing", ".sb-pl-item", ".quick-search-btn"):
            self.assertIn(token, css)
        self.assertIsNone(re.search(r"font-weight\s*:\s*(700|800|900|bold|bolder)", css))
        self.assertNotIn("background-clip: text", css)

    def test_now_playing_views_and_cover_shapes(self):
        with self.client.get("/") as resp:
            html = resp.get_data(as_text=True)
        for token in ('id="np-form"', 'id="np-ring"', 'popovertarget="np-look"', "/skins.css"):
            self.assertIn(token, html)
        with self.client.get("/static/stage.js") as resp:
            stage = resp.get_data(as_text=True)
        with self.client.get("/static/skins.css") as resp:
            css = resp.get_data(as_text=True)
        # Cada forma y vista ofrecida tiene icono y diseño propios.
        for block, attr in (("VIEWS", "view"), ("COVERS", "cover")):
            body = re.search(r"export const %s = \{(.*?)\};" % block, stage, re.S).group(1)
            ids = re.findall(r"(\w+):\"", body)
            self.assertGreaterEqual(len(ids), 4)
            for name in ids:
                self.assertIn(f".np-pick-{name} ", css)
                if name not in ("classic", "skin"):
                    self.assertIn(f"[data-{attr}={name}]", css)
        for skin in ("material", "crystal", "amoled", "nordic", "hifi", "neon", "minimal"):
            self.assertIn(f"html[data-skin={skin}] .np-controls", css)
            self.assertIn(f".skin-preview[data-skin={skin}]", css)
        with self.client.get("/static/sw.js") as resp:
            worker = resp.get_data(as_text=True)
        self.assertIn('"skins.css", "stage.js"', worker)

    def test_light_mode_covers_every_skin(self):
        with self.client.get("/") as resp:
            html = resp.get_data(as_text=True)
        # El modo se decide antes de pintar y la paleta clara va después de los estilos.
        self.assertLess(html.index("/skins.css"), html.index("/light.css"))
        self.assertLess(html.index("/mode.js"), html.index("<body>"))
        with self.client.get("/static/light.css") as resp:
            css = resp.get_data(as_text=True)
        for skin in ("material", "crystal", "amoled", "nordic", "hifi", "neon", "minimal"):
            self.assertIn(f"html[data-mode=light][data-skin={skin}], html[data-mode=light] .skin-preview[data-skin={skin}]", css)
        with self.client.get("/static/sw.js") as resp:
            self.assertIn('"light.css", "mode.js"', resp.get_data(as_text=True))

    def test_scenes_and_visual_assets(self):
        with self.client.get("/") as resp:
            self.assertIn('id="ambient-images"', resp.get_data(as_text=True))
        with self.client.get("/static/atmosphere.js") as resp:
            atm = resp.get_data(as_text=True)
        for token in ("SCENES", "moodForGenre", "pickScene", "/api/visual"):
            self.assertIn(token, atm)
        with self.client.get("/static/app.js") as resp:
            self.assertIn("data-scene", resp.get_data(as_text=True))
        with self.client.get("/static/style.css") as resp:
            css = resp.get_data(as_text=True)
        self.assertIn("amb-kenburns", css)
        self.assertNotIn("background-clip: text", css)

    def test_playlist_delete_flow_refreshes_and_no_native_confirm(self):
        with self.client.get("/static/app.js") as r:
            js = r.get_data(as_text=True)
        self.assertIn("async function refreshPlaylists()", js)
        self.assertIn("function confirmDeletePlaylist(", js)
        self.assertNotIn('confirm("¿Borrar playlist?")', js)
        i = js.index("function confirmDeletePlaylist(")
        body = js[i:i + 2500]
        self.assertIn("sub.deletePlaylist(id)", body)
        self.assertIn("refreshPlaylists()", body)
        self.assertIn("confirmModal(", body)
        self.assertIn('const prefix = playlist ? "pl" : "alb"', js)
        self.assertIn('id="${prefix}-delete"', js)
        self.assertIn('button("delete").onclick = () => playlist ? confirmDeletePlaylist(', js)
        self.assertIn("contextmenu", js)
        with self.client.get("/static/style.css") as r:
            self.assertIn("(hover: none)", r.get_data(as_text=True))


    def test_no_native_confirm_and_longpress(self):
        with self.client.get("/static/app.js") as r:
            js = r.get_data(as_text=True)
        self.assertNotIn("confirm(", js.replace("confirmModal(", "").replace("confirmDeletePlaylist(", ""))
        self.assertIn("function confirmModal(", js)
        self.assertIn("touchstart", js)
        self.assertIn("}, 500);", js)

    def test_frontend_manda_auth_en_toda_la_api(self):
        with self.client.get("/static/api.js") as resp:
            api = resp.get_data(as_text=True)
        self.assertIn('if (path.startsWith("/api/")) path = conAuth(path);', api)
        self.assertIn('webFetch(conAuth("/api/importar")', api)
        self.assertNotIn("localStorage.setItem(AUTH_KEY", api)
        self.assertIn('url.searchParams.set("mk", account.view)', api)
        self.assertIn("oirUrl: (videoId) => conAuth(", api)
        with self.client.get("/static/atmosphere.js") as resp:
            atm = resp.get_data(as_text=True)
        self.assertIn('fetch(withAuth("/api/visual?artista="', atm)
        with self.client.get("/static/app.js") as resp:
            app_js = resp.get_data(as_text=True)
        self.assertIn("setApiAuth(conAuth);", app_js)

    def test_musikita_rebrand_and_brand_assets(self):
        with self.client.get("/") as resp:
            html = resp.get_data(as_text=True)
        self.assertIn("<title>MusiKita</title>", html)
        self.assertIn("<span>MusiKita</span>", html)
        self.assertIn("/static/icon-192.png", html)

        with self.client.get("/manifest.webmanifest") as resp:
            manifest = json.loads(resp.get_data(as_text=True))
        self.assertEqual(manifest["name"], "MusiKita")
        self.assertEqual(manifest["short_name"], "MusiKita")
        srcs = {i["src"] for i in manifest["icons"]}
        for expected in (
            "/static/icon.svg",
            "/static/icon-192.png",
            "/static/icon-512.png",
            "/static/icon-512-maskable.png",
        ):
            self.assertIn(expected, srcs)

        for asset_path, ctype in [
            ("/favicon.ico", "image/x-icon"),
            ("/static/icon.svg", "image/svg+xml"),
            ("/static/icon-192.png", "image/png"),
            ("/static/icon-512.png", "image/png"),
            ("/static/icon-512-maskable.png", "image/png"),
            ("/static/brand/musikita-dark.svg", "image/svg+xml"),
            ("/static/brand/musikita-light.svg", "image/svg+xml"),
            ("/static/brand/musikita-1024.png", "image/png"),
        ]:
            with self.client.get(asset_path) as resp:
                self.assertEqual(resp.status_code, 200, f"failed {asset_path}")
                self.assertIn(ctype, resp.content_type, f"bad content-type on {asset_path}")

    def test_headings_leave_room_for_descenders(self):
        with self.client.get("/static/view.css") as resp:
            view_css = resp.get_data(as_text=True)
        with self.client.get("/static/style.css") as resp:
            style_css = resp.get_data(as_text=True)

        def line_height_for(css: str, selector: str) -> float:
            match = re.search(rf"{re.escape(selector)}\s*\{{([^}}]*)\}}", css)
            self.assertIsNotNone(match, f"missing rule for {selector}")
            lh = re.search(r"line-height\s*:\s*([0-9.]+)", match.group(1))
            self.assertIsNotNone(lh, f"missing line-height for {selector}")
            return float(lh.group(1))

        for selector in (".spot-info h2", ".collection h1", ".np-track-info h2"):
            self.assertGreaterEqual(line_height_for(view_css, selector), 1.24, selector)
        self.assertGreaterEqual(line_height_for(style_css, ".hero-header h1"), 1.24, ".hero-header h1")
        compact = re.search(r"\.compact-player\s*\{([^}]*)\}", view_css)
        self.assertIsNotNone(compact, "missing rule for .compact-player")
        self.assertIn("font:15px/1.35 system-ui", compact.group(1))


if __name__ == "__main__":
    unittest.main()
