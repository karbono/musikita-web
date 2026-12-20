"""UI de importacion / cola: textos legibles, estados traducidos, tarjetas con progreso."""
import unittest
from pathlib import Path

STATIC = Path(__import__("os").environ.get("YTM_DIR", str(__import__("pathlib").Path(__file__).resolve().parent.parent))) / "static"


class TestImportarUi(unittest.TestCase):
    def setUp(self):
        self.js = (STATIC / "app.js").read_text()
        self.css = (STATIC / "style.css").read_text()

    def test_estados_traducidos(self):
        for txt in ('"en cola": "En cola"', 'bajando: "Descargando"', 'listo: "Terminado"', 'error: "Error"'):
            self.assertIn(txt, self.js)

    def test_lineas_de_log_legibles(self):
        self.assertIn("function lineaLegible(", self.js)
        for txt in ("Descargado: ", "Ya estaba en la biblioteca: ", "No encontrado: ", "Dudoso: ",
                    "Fallo al descargar: ", "El proceso terminó con error"):
            self.assertIn(txt, self.js)

    def test_no_vuelca_estado_crudo(self):
        self.assertNotIn("${j.estado} (${j.hechos || 0})", self.js)
        self.assertNotIn("${esc(st.estado)}… ${st.hechos}", self.js)

    def test_tarjetas_y_barra(self):
        self.assertIn("function pintarImportacion(", self.js)
        self.assertIn("function jobRowInner(", self.js)
        for sel in (".imp-card", ".imp-bar", ".imp-bar.indet", ".job-pill-err", ".imp-chip.warn", ".job-row"):
            self.assertIn(sel, self.css)

    def test_estado_junto_al_paso(self):
        self.assertIn("paso.after(box)", self.js)

    def test_generos_con_nombre(self):
        self.assertIn("function nombreGenero(", self.js)
        for txt in ('electronica: "Electrónica"', 'clasica: "Clásica"', 'reggaeton: "Reggaetón"', 'otros: "Otros"'):
            self.assertIn(txt, self.js)
        self.assertNotIn('<h3 class="muted">${esc(g.genero)}</h3>', self.js)
        self.assertNotIn("${esc(n.artista)} · ${esc(n.genero)}", self.js)
        for sel in (".genre-group + .genre-group", ".genre-head", ".genre-title", ".genre-tag"):
            self.assertIn(sel, self.css)


if __name__ == "__main__":
    unittest.main()
