"""Me gusta / no me gusta de artistas y novedades de suscripciones sin el fondo de catálogo."""
import pathlib

import pytest

import web


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(web, "GUSTOS", tmp_path / "gustos.json")
    monkeypatch.setattr(web, "usuario_peticion", lambda: "ana")
    return web.app.test_client()


def poner(client, artista, gusto):
    return client.post("/api/gusto-artista", json={"artista": artista, "gusto": gusto})


def test_se_guarda_cambia_y_se_quita(client, tmp_path):
    assert poner(client, "Rels B", "like").status_code == 200
    assert client.get("/api/gusto-artista").json["relsb"]["gusto"] == "like"
    poner(client, "Rels B", "dislike")
    assert web.artistas_con("ana", "dislike") == {"relsb"}
    assert web.artistas_con("otro", "dislike") == set()
    poner(client, "Rels B", "nada")
    assert client.get("/api/gusto-artista").json == {}
    assert (tmp_path / "gustos-artistas-ana.json").exists()


def test_rechaza_datos_malos_y_anonimos(client, monkeypatch):
    assert poner(client, "", "like").status_code == 400
    assert poner(client, "Rels B", "amor").status_code == 400
    monkeypatch.setattr(web, "usuario_peticion", lambda: None)
    assert poner(client, "Rels B", "like").status_code == 401


def test_coincide_con_cualquiera_de_los_artistas(client):
    assert web.de_artista("Delaossa • Rels B", {"relsb"})
    assert not web.de_artista("Delaossa", {"relsb"})


def test_el_catalogo_de_seguir_con_todo_no_cuenta_como_novedad():
    fuente = (pathlib.Path(web.__file__).parent / "bin" / "ytm-import").read_text()
    assert "if ok and not completo and len(NUEVOS) > nuevos_antes:" in fuente
