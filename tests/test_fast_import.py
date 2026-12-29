import importlib.machinery
import importlib.util
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

loader = importlib.machinery.SourceFileLoader(
    "ytm_import_fast",
    os.environ.get(
        "YTM_IMPORT_BIN",
        str(Path(__file__).resolve().parent.parent / "bin" / "ytm-import"),
    ),
)
spec = importlib.util.spec_from_loader("ytm_import_fast", loader)
yi = importlib.util.module_from_spec(spec)
loader.exec_module(yi)


class TestFastImport(unittest.TestCase):
    def test_staging_dir_same_device_uses_global_staging(self):
        with tempfile.TemporaryDirectory() as tmp:
            music = Path(tmp) / "music"
            stg = Path(tmp) / "staging"
            music.mkdir()
            stg.mkdir()
            with patch.object(yi, "MUSIC", music), patch.object(yi, "STAGING", stg):
                self.assertEqual(yi.staging_dir(), stg)

    def test_staging_dir_cross_device_uses_local_hidden_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            music = Path(tmp) / "lulu"
            stg = Path(tmp) / "nfs-staging"
            music.mkdir()
            stg.mkdir()
            fake_stat = MagicMock()
            def stat_side(p, **kwargs):
                m = MagicMock()
                m.st_dev = 100 if Path(p) == music else 200
                return m
            with patch.object(yi, "MUSIC", music), patch.object(yi, "STAGING", stg), \
                 patch("os.stat", side_effect=stat_side):
                res = yi.staging_dir()
                self.assertEqual(res, music / ".ytm-staging")
            self.assertTrue(res.is_dir())

    def test_bajar_varios_preserves_order_and_dedups_same_id(self):
        temas = [
            {"id": "vid1", "titulo": "Uno"},
            {"id": "vid2", "titulo": "Dos"},
            {"id": "vid1", "titulo": "Uno rep"},
            {"id": "vid3", "titulo": "Tres"},
        ]
        llamadas = []
        lock = threading.Lock()

        def fake_bajar(t, mapa, api=None, *, diferir_post=False):
            with lock:
                llamadas.append((t["id"], diferir_post))
            time.sleep(0.02)
            return Path(f"/fake/{t['id']}.opus")

        with patch.object(yi, "HILOS", 3), patch.object(yi, "bajar", side_effect=fake_bajar):
            rutas = yi.bajar_varios(temas, {}, None, diferir_post=True)

        self.assertEqual(
            rutas,
            [
                Path("/fake/vid1.opus"),
                Path("/fake/vid2.opus"),
                Path("/fake/vid1.opus"),
                Path("/fake/vid3.opus"),
            ],
        )
        self.assertEqual(sorted(c[0] for c in llamadas), ["vid1", "vid2", "vid3"])
        self.assertTrue(all(c[1] is True for c in llamadas))

    def test_cmd_ytdlp_omits_sponsorblock_when_sin_sb(self):
        cmd_con = yi._cmd_ytdlp("abcDEF12345", sin_sb=False)
        cmd_sin = yi._cmd_ytdlp("abcDEF12345", sin_sb=True)
        self.assertIn("--sponsorblock-remove", cmd_con)
        self.assertNotIn("--sponsorblock-remove", cmd_sin)
        self.assertIn("--cache-dir", cmd_sin)

    def test_ejecutar_ytdlp_falls_back_to_subprocess_if_no_ytdlp(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "ok.opus"
            out.write_bytes(b"ok")
            fake_res = MagicMock(stdout=str(out) + "\n", stderr="", returncode=0)
            with patch.object(yi, "_ejecutar_ytdlp_inproc", return_value=(None, "__NO_YTDLP__")), \
                 patch.object(yi.subprocess, "run", return_value=fake_res) as mock_run:
                ruta, motivo = yi._ejecutar_ytdlp("abcDEF12345", sin_sb=True)
            self.assertEqual(ruta, out)
            self.assertEqual(motivo, "")
            mock_run.assert_called_once()


    def test_descargar_fails_fast_on_unavailable_video(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(yi, "COOKIES_DL", Path(tmp) / "no.txt"), \
                 patch.object(yi, "STAGING", Path(tmp)), \
                 patch.object(yi, "MUSIC", Path(tmp)), \
                 patch.object(yi, "_ejecutar_ytdlp",
                              return_value=(None, "ERROR: [youtube] abc: Video unavailable. This video is not available")) as m_yt, \
                 patch.object(yi.time, "sleep") as m_sleep:
                ruta, motivo = yi._descargar("abc")
            self.assertIsNone(ruta)
            self.assertIn("Video unavailable", motivo)
            self.assertEqual(m_yt.call_count, 1)
            m_sleep.assert_not_called()

    def test_obtener_ydl_builds_valid_ytdlp_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            stg = Path(tmp) / "stg"
            state = Path(tmp) / "state"
            stg.mkdir()
            state.mkdir()
            with patch.object(yi, "STAGING", stg), patch.object(yi, "MUSIC", stg), \
                 patch.object(yi, "STATE", state):
                yi._YDL_LOCAL = threading.local()
                ydl_sb = yi._obtener_ydl(sin_sb=False)
                ydl_nosb = yi._obtener_ydl(sin_sb=True)
                self.assertIsNotNone(ydl_sb)
                self.assertIsNotNone(ydl_nosb)
                self.assertIsNot(ydl_sb, ydl_nosb)
                self.assertIs(yi._obtener_ydl(sin_sb=False), ydl_sb)


if __name__ == "__main__":
    unittest.main()
