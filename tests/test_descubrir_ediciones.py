import sqlite3
from unittest.mock import patch

import web


def test_descubrir_ediciones(tmp_path):
    ruta = tmp_path / "nav.db"
    with sqlite3.connect(ruta) as db:
        db.execute("CREATE TABLE media_file(artist,title,album_artist,album,album_id,missing,library_id,disc_number,track_number)")
        grupo = "Natos y Waor • Recycled J • Hijos de la Ruina"
        db.executemany("INSERT INTO media_file VALUES(?,?,?,?,?,?,?,1,NULL)", [
            (grupo, "NO SÉ", grupo, "Vol. 4", "A", 0, 1),
            (grupo, "MADRIZ", grupo, "Vol. 4", "A", 0, 1),
            (grupo, "Otra", grupo, "Vol. 4", "B", 0, 1),
            (grupo, "Ausente", grupo, "Vol. 4", "A", 1, 1),
            (grupo, "Privada", grupo, "Vol. 4", "A", 0, 2),
        ])

    def fila(titulo, total=1, artista="Recycled J"):
        return (artista, titulo, 2026, "id", "", "cancion" if total == 1 else "album", total, "rap")

    visibles = [fila("Vol. 4", 3), fila("Vol. 4", None), fila("NO SÉ", 1, "Otro"),
                fila("Ausente"), fila("Privada"), fila("NO SÉ (directo)")]
    with patch.dict(web.temas_cache, clear=True), patch.object(web, "NAVIDROME", str(ruta)), patch.object(
            web, "filtro_bibliotecas", return_value=(" AND library_id=?", (1,))) as filtro:
        assert web.faltantes_novedades([fila("Vol. 4", 2), fila("No se")] + visibles, "ana") == visibles
        filtro.assert_called_once_with("ana")

        ficha = {"temas": [{"titulo": t, "artista": "Recycled J"} for t in ["NO SÉ", "MADRIZ"]]}
        with patch.dict(web.temas_cache, {"id": ficha}):
            assert web.faltantes_novedades([fila("Vol. 4", None)], "ana") == []
            ficha["temas"][1]["titulo"] = "Ausente"
            assert web.faltantes_novedades([fila("Vol. 4", 2)], "ana") == [fila("Vol. 4", 2)]
