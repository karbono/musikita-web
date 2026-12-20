import pathlib
import unittest

APP = pathlib.Path(__file__).resolve().parent.parent / "static" / "app.js"


class TestDescubrirUI(unittest.TestCase):
    """Descubrir no debe quedar tapado por lo de seguidos (igual que la APK)."""

    def setUp(self):
        self.src = APP.read_text()
        ini = self.src.index("async function renderDiscover")
        self.fn = self.src[ini:self.src.index("// --- Vista: BUSCAR YT ---", ini)]

    def test_seguidos_limitados_con_ver_todo(self):
        self.assertIn("SEG_MAX = 10", self.fn)
        self.assertIn("seg.slice(0, SEG_MAX)", self.fn)
        self.assertIn("btn-seg-todo", self.fn)

    def test_novedades_por_genero_y_relacionados(self):
        self.assertIn("Novedades de lo que escuchas", self.fn)
        self.assertIn("novGrupos", self.fn)
        self.assertIn("Artistas relacionados con lo que escuchas", self.fn)

    def test_orden_secciones(self):
        self.assertIn("segHTML + novHTML + simHTML", self.fn)


if __name__ == "__main__":
    unittest.main()
