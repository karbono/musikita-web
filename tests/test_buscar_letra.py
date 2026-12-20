import sqlite3
from unittest.mock import patch

import web


def test_buscar_letra(tmp_path):
    ruta = tmp_path / "nav.db"
    letra = '[{"line":[{"value":"Música,"},{"value":"en casa"}]}]'
    with sqlite3.connect(ruta) as db:
        db.execute("CREATE TABLE media_file(id,artist,title,album,lyrics,library_id,missing)")
        db.executemany("INSERT INTO media_file VALUES(?, 'A', 'T', 'D', ?, ?, ?)", [
            ("oculta", letra, 2, 0), ("ausente", letra, 1, 1), ("mala", "[null]", 1, 0),
            ("visible", letra, 1, 0)])
    c = web.app.test_client()
    url = "/api/buscar-letra"
    with patch.object(web, "usuario_verificado", return_value=None):
        assert c.post(url, json={"texto": "musica en"}).status_code == 401
    with patch.object(web, "NAVIDROME", str(ruta)), patch.object(
            web, "usuario_verificado", return_value="ana"), patch.object(
            web, "filtro_bibliotecas", return_value=(" AND library_id=?", (1,))) as filtro:
        for texto in [None, "ab", "_____", "x"*121]:
            assert c.post(url, json={"texto": texto}).status_code == 400
        r = c.post(url, json={"texto": "MUSICA en"})
        assert r.cache_control.no_store
        assert r.get_json()["temas"] == [dict(id="visible", artista="A", titulo="T", album="D")]
        filtro.assert_called_once_with("ana")
        assert c.post(url, json={"texto": "otra letra"}).get_json()["temas"] == []


def test_video_ahorro():
    assert 360 in web.VIDEO_ALTOS


def test_sin_espacio_no_pierde_resultados():
    import buscar_letra
    with patch.object(buscar_letra, "_MAX_BYTES", 0), patch.dict(buscar_letra._indice, clear=True):
        assert buscar_letra.versiones('[{"line":[{"value":"Canción"}]}]') == b"cancion"
        assert not buscar_letra._indice
