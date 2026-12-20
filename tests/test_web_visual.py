import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, __import__("os").environ.get("YTM_DIR", str(__import__("pathlib").Path(__file__).resolve().parent.parent)))
import web  # noqa: E402

G = "https://lh3.googleusercontent.com/"


def ficha():
    return {
        "name": "Rels B",
        "thumbnails": [{"url": G + "AAA=w540-h225-p-l90-rj"}, {"url": G + "AAA=w1920-h800-p-l90-rj"}],
        "videos": {"results": [
            {"thumbnails": [{"url": "https://i.ytimg.com/vi/x1/small.jpg"}, {"url": "https://i.ytimg.com/vi/x1/hq.jpg"}]},
            {"thumbnails": [{"url": "https://evil.example.com/a.jpg"}]},
        ]},
        "albums": {"results": [{"thumbnails": [{"url": G + "ALB=w226-h226-l90-rj"}]}]},
        "singles": {"results": [{"thumbnails": [{"url": G + "SNG=w226-h226-l90-rj"}]}]},
    }


class TestVisual(unittest.TestCase):
    def setUp(self):
        self.client = web.app.test_client()
        web.visual_cache.clear()

    def get(self, nombre):
        return self.client.get("/api/visual", query_string={"artista": nombre})

    def test_vacio_400(self):
        self.assertEqual(self.get("").status_code, 400)
        self.assertEqual(self.get("   ").status_code, 400)
        self.assertEqual(self.get("!!!").status_code, 400)

    def test_fotos_y_portadas(self):
        yt = MagicMock()
        yt.get_artist.return_value = ficha()
        with patch("web._resolver_canal_por_nombre", return_value="UCabcdefghij"), patch("web.api", return_value=yt):
            r = self.get("Rels B")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertEqual(d["artista"], "Rels B")
        self.assertIn(G + "AAA=w1920-h800-p-l90-rj", d["fotos"])
        self.assertIn("https://i.ytimg.com/vi/x1/hq.jpg", d["fotos"])
        self.assertTrue(all("evil.example.com" not in u for u in d["fotos"] + d["portadas"]))
        self.assertEqual(len(d["portadas"]), 2)
        self.assertTrue(all("=w544-h544" in u for u in d["portadas"]))

    def test_avatar_canal(self):
        yt = MagicMock()
        yt.get_artist.return_value = ficha()
        with patch("web._resolver_canal_por_nombre") as resolver, patch("web.api", return_value=yt):
            for _ in range(2):
                res = self.client.get("/api/visual?canal=UCabcdefghij")
                self.assertIn("=w160-h160", res.get_json()["avatar"])
            self.assertEqual(self.client.get("/api/visual?canal=../").status_code, 400)
            resolver.assert_not_called()
            yt.get_artist.assert_called_once_with("UCabcdefghij")
            yt.get_artist.return_value = {"thumbnails": [{"url": "https://evil.example.com/x"}]}
            self.assertNotIn("avatar", self.client.get("/api/visual?canal=UCabcdefghik").get_json())

    def test_cache(self):
        yt = MagicMock()
        yt.get_artist.return_value = ficha()
        with patch("web._resolver_canal_por_nombre", return_value="UCabcdefghij"), patch("web.api", return_value=yt):
            self.get("Rels B")
            self.get("rels b")
        self.assertEqual(yt.get_artist.call_count, 1)

    def test_sin_resolver(self):
        with patch("web._resolver_canal_por_nombre", return_value=None):
            r = self.get("Nadie Conocido")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["fotos"], [])
        self.assertEqual(r.get_json()["portadas"], [])

    def test_feat_resuelve_primer_artista(self):
        yt = MagicMock()
        yt.get_artist.return_value = ficha()

        def res(n):
            return "UCabcdefghij" if n == "Rels B" else None
        with patch("web._resolver_canal_por_nombre", side_effect=res), patch("web.api", return_value=yt):
            r = self.get("Rels B feat. Otro")
        self.assertTrue(r.get_json()["fotos"])

    def test_excepcion_no_cachea(self):
        yt = MagicMock()
        yt.get_artist.side_effect = RuntimeError("boom")
        with patch("web._resolver_canal_por_nombre", return_value="UCabcdefghij"), patch("web.api", return_value=yt):
            r = self.get("Rels B")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["fotos"], [])
        self.assertEqual(web.visual_cache, {})


if __name__ == "__main__":
    unittest.main()
