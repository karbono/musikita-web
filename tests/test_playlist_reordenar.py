import hashlib
import json
import re
import unittest
from pathlib import Path
from unittest import mock

import web
import web_session

ROOT = Path(__file__).resolve().parent.parent


def _fp(ids):
    return hashlib.sha256(
        json.dumps(ids, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


class PlaylistReorderTests(unittest.TestCase):
    def setUp(self):
        self.client = web.app.test_client()
        self.auth = {"u": "admin", "t": "tok", "s": "salt"}

    def _post(self, payload):
        with web.app.test_request_context():
            return self.client.post(
                "/api/web/playlist/reordenar",
                json=payload,
                headers={"X-Real-IP": "127.0.0.1"},
            )

    def test_rejects_invalid_payload(self):
        with web.app.test_request_context(
            "/api/web/playlist/reordenar",
            method="POST",
            json={"playlistId": "", "fingerprint": "x", "ids": []},
        ):
            web.g.web_auth = self.auth
            resp, status = web.reordenar_playlist()
            self.assertEqual(status, 400)
            self.assertIn("error", resp.get_json())

    def test_conflict_on_stale_fingerprint(self):
        current = ["s1", "s2", "s3"]
        fake_pl = {"playlist": {"id": "pl1", "songCount": 3, "entry": [{"id": x} for x in current]}}
        with mock.patch.object(web, "_playlist_request", return_value=fake_pl):
            with web.app.test_request_context(
                "/api/web/playlist/reordenar",
                method="POST",
                json={"playlistId": "pl1", "fingerprint": _fp(["s1", "s2"]), "ids": ["s2", "s1", "s3"]},
            ):
                web.g.web_auth = self.auth
                resp, status = web.reordenar_playlist()
                self.assertEqual(status, 409)
                self.assertIn("cambiado", resp.get_json()["error"])

    def test_conflict_on_multiset_mismatch(self):
        current = ["s1", "s2", "s2"]
        fake_pl = {"playlist": {"id": "pl1", "songCount": 3, "entry": [{"id": x} for x in current]}}
        with mock.patch.object(web, "_playlist_request", return_value=fake_pl):
            with web.app.test_request_context(
                "/api/web/playlist/reordenar",
                method="POST",
                json={"playlistId": "pl1", "fingerprint": _fp(current), "ids": ["s1", "s1", "s2"]},
            ):
                web.g.web_auth = self.auth
                resp, status = web.reordenar_playlist()
                self.assertEqual(status, 409)

    def test_noop_when_order_unchanged(self):
        current = ["s1", "s2", "s3"]
        fake_pl = {"playlist": {"id": "pl1", "songCount": 3, "entry": [{"id": x} for x in current]}}
        with mock.patch.object(web, "_playlist_request", return_value=fake_pl), \
             mock.patch.object(web.requests, "post") as post_mock:
            with web.app.test_request_context(
                "/api/web/playlist/reordenar",
                method="POST",
                json={"playlistId": "pl1", "fingerprint": _fp(current), "ids": list(current)},
            ):
                web.g.web_auth = self.auth
                resp = web.reordenar_playlist()
                data = resp.get_json()
                self.assertTrue(data["ok"])
                self.assertFalse(data["changed"])
                self.assertEqual(data["fingerprint"], _fp(current))
                post_mock.assert_not_called()

    def test_reorders_in_single_post_preserving_duplicates(self):
        current = ["s1", "s2", "s1", "s3"]
        target = ["s3", "s1", "s2", "s1"]
        fake_pl = {"playlist": {"id": "pl1", "songCount": 4, "entry": [{"id": x} for x in current]}}
        fake_res = mock.Mock()
        fake_res.raise_for_status.return_value = None
        fake_res.json.return_value = {"subsonic-response": {"status": "ok"}}
        with mock.patch.object(web, "_playlist_request", return_value=fake_pl), \
             mock.patch.object(web.requests, "post", return_value=fake_res) as post_mock:
            with web.app.test_request_context(
                "/api/web/playlist/reordenar",
                method="POST",
                json={"playlistId": "pl1", "fingerprint": _fp(current), "ids": target},
            ):
                web.g.web_auth = self.auth
                resp = web.reordenar_playlist()
                data = resp.get_json()
                self.assertTrue(data["ok"])
                self.assertTrue(data["changed"])
                self.assertEqual(data["fingerprint"], _fp(target))
                post_mock.assert_called_once()
                form = post_mock.call_args.kwargs["data"]
                self.assertEqual(form["playlistId"], "pl1")
                self.assertEqual(form["songIndexToRemove"], [0, 1, 2, 3])
                self.assertEqual(form["songIdToAdd"], target)


class LayoutAndAssetsTests(unittest.TestCase):
    def test_v81_assets_and_dual_panels(self):
        self.assertEqual(web_session.VERSION, "v81")
        api_js = (ROOT / "static" / "api.js").read_text(encoding="utf-8")
        vc_js = (ROOT / "static" / "videoclip.js").read_text(encoding="utf-8")
        self.assertIn("String(p.owner).trim().toLowerCase() === user", api_js)
        self.assertNotIn("if (!si && enCompleta()) document.exitFullscreen()", vc_js)
        self.assertIn("np-video-waiting", vc_js)
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        sw = (ROOT / "static" / "sw.js").read_text(encoding="utf-8")
        view_css = (ROOT / "static" / "view.css").read_text(encoding="utf-8")
        style_css = (ROOT / "static" / "style.css").read_text(encoding="utf-8")
        app_js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")

        self.assertIn('data-np-tab="both"', html)
        self.assertIn("np-side-panels", html)
        self.assertIn("reorder.js", sw)
        self.assertIn("#queue-drawer:not(.hidden)):has(#lyrics-drawer:not(.hidden)", view_css)
        self.assertIn(".drag-handle", view_css)
        self.assertIn("canShowDualDrawers", app_js)
        self.assertIn("bindDragReorder", app_js)
        self.assertIn("reorderPlaylist", app_js)
        self.assertIn("moveQueueItem", app_js)

        weights = [int(w) for w in re.findall(r"font-weight\s*:\s*(\d{3})", style_css)]
        self.assertTrue(all(w <= 600 for w in weights), f"font-weight > 600 en style.css: {weights}")
        self.assertFalse(re.search(r"font-weight\s*:\s*bold\b", style_css))


if __name__ == "__main__":
    unittest.main()
