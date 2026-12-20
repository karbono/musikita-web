import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, __import__("os").environ.get("YTM_DIR", str(__import__("pathlib").Path(__file__).resolve().parent.parent)))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import avisos_tg  # noqa: E402


class TestAvisosTgFormat(unittest.TestCase):
    def test_single_item_formats(self):
        self.assertEqual(
            avisos_tg.formatear([{"tipo": "tema", "titulo": "Tengo", "artista": "Marta Santos", "origen": "manual"}]),
            ["🎵 <b>Tengo</b> — Marta Santos"],
        )
        self.assertEqual(
            avisos_tg.formatear([{"tipo": "album", "titulo": "Por Ti", "artista": "Marta Santos", "origen": "novedad"}]),
            ["🔔 💿 <b>Por Ti</b> — Marta Santos"],
        )
        self.assertEqual(
            avisos_tg.formatear([{"tipo": "lista", "titulo": "Favoritos", "nuevos": 4}]),
            ["📃 <b>Favoritos</b> — 4 temas nuevos"],
        )

    def test_single_artist_many_releases_grouped(self):
        items = [
            {"tipo": "album", "titulo": "Abril", "artista": "Marta Santos", "origen": "novedad"},
            {"tipo": "album", "titulo": "Por Ti", "artista": "Marta Santos", "origen": "novedad"},
            *[{"tipo": "sencillo", "titulo": f"Sencillo {i}", "artista": "Marta Santos", "origen": "novedad"} for i in range(18)],
        ]
        chunks = avisos_tg.formatear(items)
        self.assertEqual(len(chunks), 1)
        txt = chunks[0]
        self.assertIn("Música añadida · Marta Santos", txt)
        self.assertIn("2 discos · 18 sencillos", txt)
        self.assertIn("💿 <b>Álbumes</b>", txt)
        self.assertIn("🎵 <b>Sencillos</b>", txt)

    def test_multi_artist_and_lists_and_dedupe(self):
        items = [
            {"tipo": "album", "titulo": "Disco A", "artista": "Artista 1"},
            {"tipo": "album", "titulo": "disco a", "artista": "artista 1"},
            {"tipo": "sencillo", "titulo": "Tema B", "artista": "Artista 2"},
            {"tipo": "lista", "titulo": "Mix", "nuevos": 2},
            {"tipo": "lista", "titulo": "Mix", "nuevos": 3},
        ]
        chunks = avisos_tg.formatear(items)
        self.assertEqual(len(chunks), 1)
        txt = chunks[0]
        self.assertIn("2 artistas · 2 lanzamientos · 1 lista", txt)
        self.assertIn("👤 <b>Artista 1</b>", txt)
        self.assertIn("👤 <b>Artista 2</b>", txt)
        self.assertIn("📃 <b>Listas</b>", txt)
        self.assertIn("5 temas nuevos", txt)

    def test_chunking_over_max_chars(self):
        items = [
            {"tipo": "sencillo", "titulo": f"Tema muy largo número {i} " + ("x" * 120), "artista": "Marta Santos"}
            for i in range(40)
        ]
        chunks = avisos_tg.formatear(items)
        self.assertGreater(len(chunks), 1)
        for c in chunks:
            self.assertLessEqual(len(c), avisos_tg.MAX_CHARS)


class TestAvisosTgQueueAndEdit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        p = Path(self.tmp.name)
        self.env = p / "tg.env"
        self.env.write_text("BOT_TOKEN=fake_token\nCHAT_ID=12345\n")
        self.cola = p / "cola.jsonl"
        self.lock = p / "avisos.lock"
        self.ultimo = p / "ultimo.json"

    def tearDown(self):
        self.tmp.cleanup()

    def _patches(self):
        return patch.multiple(
            avisos_tg,
            TELEGRAM_ENV=self.env,
            COLA=self.cola,
            LOCK=self.lock,
            ULTIMO=self.ultimo,
            ESPERA=90,
            MAXIMO=600,
            VENTANA_EDICION=1800,
        )

    def test_silencio_skips_encolar(self):
        with self._patches(), patch.dict(os.environ, {"YTM_SILENCIO": "1"}):
            self.assertFalse(avisos_tg.encolar("tema", "Hola", "Artista"))
            self.assertFalse(self.cola.exists())

    def test_wait_window_vs_max_window(self):
        with self._patches():
            avisos_tg.encolar("tema", "T1", "Artista")
            with patch.object(avisos_tg, "_tg_call") as mock_tg:
                self.assertEqual(avisos_tg.enviar(forzar=False), 0)
                mock_tg.assert_not_called()

            # Simular primer_t antiguo > MAXIMO aunque ultimo_t sea reciente
            now = time.time()
            self.cola.write_text(
                json.dumps({"t": now - 700, "tipo": "tema", "titulo": "T1", "artista": "A"}) + "\n"
                + json.dumps({"t": now - 10, "tipo": "tema", "titulo": "T2", "artista": "A"}) + "\n"
            )
            with patch.object(avisos_tg, "_tg_call", return_value=(True, 99, "")) as mock_tg:
                sent = avisos_tg.enviar(forzar=False)
                self.assertEqual(sent, 2)
                mock_tg.assert_called_once()
                self.assertEqual(mock_tg.call_args[0][1], "sendMessage")
                self.assertEqual(self.cola.read_text().strip(), "")

    def test_edit_within_window_and_not_modified_and_fallback(self):
        with self._patches():
            self.ultimo.write_text(json.dumps({
                "message_id": 777,
                "ts": time.time() - 60,
                "items": [{"tipo": "album", "titulo": "Abril", "artista": "Marta Santos", "origen": "novedad"}],
            }))
            avisos_tg.encolar("sencillo", "Por Ti", "Marta Santos", origen="novedad")
            with patch.object(avisos_tg, "_tg_call", return_value=(True, 777, "not_modified")) as mock_tg:
                sent = avisos_tg.enviar(forzar=True)
                self.assertEqual(sent, 1)
                self.assertEqual(mock_tg.call_args[0][1], "editMessageText")
                self.assertEqual(self.cola.read_text().strip(), "")

            # Fallback a sendMessage si editMessageText falla
            avisos_tg.encolar("sencillo", "Tengo", "Marta Santos", origen="novedad")
            with patch.object(avisos_tg, "_tg_call", side_effect=[(False, None, "err"), (True, 888, "")]) as mock_tg:
                sent = avisos_tg.enviar(forzar=True)
                self.assertEqual(sent, 1)
                self.assertEqual([c[0][1] for c in mock_tg.call_args_list], ["editMessageText", "sendMessage"])
                self.assertEqual(json.loads(self.ultimo.read_text())["message_id"], 888)

    def test_network_failure_preserves_queue(self):
        with self._patches():
            avisos_tg.encolar("tema", "Tengo", "Marta Santos")
            with patch.object(avisos_tg, "_tg_call", return_value=(False, None, "timeout")):
                sent = avisos_tg.enviar(forzar=True)
                self.assertEqual(sent, 0)
                self.assertIn("Tengo", self.cola.read_text())


if __name__ == "__main__":
    unittest.main()
