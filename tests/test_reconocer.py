import io
import web


def test_reconocer_sin_fichero(monkeypatch):
    client = web.app.test_client()
    r = client.post("/api/reconocer")
    assert r.status_code == 400


def test_reconocer_vacio(monkeypatch):
    client = web.app.test_client()
    r = client.post("/api/reconocer", data={"audio": (io.BytesIO(b""), "clip.m4a")}, content_type="multipart/form-data")
    assert r.status_code == 400


def test_reconocer_no_encontrado(monkeypatch):
    monkeypatch.setattr(web, "reconocer_audio", lambda datos, ext=".m4a": {})
    client = web.app.test_client()
    r = client.post("/api/reconocer", data={"audio": (io.BytesIO(b"1234"), "clip.m4a")}, content_type="multipart/form-data")
    assert r.status_code == 200
    assert r.get_json() == {"encontrado": False}


def test_reconocer_encontrado_y_en_navidrome(monkeypatch):
    monkeypatch.setattr(
        web,
        "reconocer_audio",
        lambda datos, ext=".m4a": {
            "track": {
                "title": "Tema Test",
                "subtitle": "Artista Test",
                "images": {"coverarthq": "https://img/shazam.jpg"},
            }
        },
    )
    monkeypatch.setattr(web, "ids_descargados", lambda: {"vid1"})
    monkeypatch.setattr(
        web,
        "pagina_temas",
        lambda q, p, ya, u: (
            [{"id": "vid1", "titulo": "Tema Test", "artista": "Artista Test", "album": "Album X", "duracion": "3:10", "portada": "https://img/yt.jpg", "ya": True}],
            False,
        ),
    )
    client = web.app.test_client()
    r = client.post("/api/reconocer", data={"audio": (io.BytesIO(b"abcd"), "clip.m4a")}, content_type="multipart/form-data")
    assert r.status_code == 200
    assert r.get_json() == {
        "encontrado": True,
        "titulo": "Tema Test",
        "artista": "Artista Test",
        "album": "Album X",
        "portada": "https://img/yt.jpg",
        "duracion": "3:10",
        "id": "vid1",
        "ya": True,
    }
