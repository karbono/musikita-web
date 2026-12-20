import sqlite3
from unittest.mock import patch

import web


def test_descubrir_ediciones(tmp_path):
    ruta = tmp_path / "nav.db"
    with sqlite3.connect(ruta) as db:
        db.execute("CREATE TABLE media_file(artist,title,album_artist,album,album_id,missing,library_id,disc_number,track_number)")
        grupo = "Faro y Río • Bruma K • Los del Alba"
        db.executemany("INSERT INTO media_file VALUES(?,?,?,?,?,?,?,1,NULL)", [
            (grupo, "LUZ FRÍA", grupo, "Vol. 7", "A", 0, 1),
            (grupo, "COSTA", grupo, "Vol. 7", "A", 0, 1),
            (grupo, "Otra", grupo, "Vol. 7", "B", 0, 1),
            (grupo, "Ausente", grupo, "Vol. 7", "A", 1, 1),
            (grupo, "Privada", grupo, "Vol. 7", "A", 0, 2),
        ])

    def fila(titulo, total=1, artista="Bruma K"):
        return (artista, titulo, 2026, "id", "", "cancion" if total == 1 else "album", total, "rap")

    visibles = [fila("Vol. 7", 3), fila("Vol. 7", None), fila("LUZ FRÍA", 1, "Otro"),
                fila("Ausente"), fila("Privada"), fila("LUZ FRÍA (directo)")]
    with patch.dict(web.temas_cache, clear=True), patch.object(web, "NAVIDROME", str(ruta)), patch.object(
            web, "filtro_bibliotecas", return_value=(" AND library_id=?", (1,))) as filtro:
        assert web.faltantes_novedades([fila("Vol. 7", 2), fila("Luz fria")] + visibles, "ana") == visibles
        filtro.assert_called_once_with("ana")

        ficha = {"temas": [{"titulo": t, "artista": "Bruma K"} for t in ["LUZ FRÍA", "COSTA"]]}
        with patch.dict(web.temas_cache, {"id": ficha}):
            assert web.faltantes_novedades([fila("Vol. 7", None)], "ana") == []
            ficha["temas"][1]["titulo"] = "Ausente"
            assert web.faltantes_novedades([fila("Vol. 7", 2)], "ana") == [fila("Vol. 7", 2)]
