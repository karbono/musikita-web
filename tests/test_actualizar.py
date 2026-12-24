"""Aviso de versiones: comparación con el repositorio, permisos y script del anfitrión."""
import io
import json
import os
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import pytest
import requests

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
import actualizar  # noqa: E402
import porusuario  # noqa: E402
import web  # noqa: E402


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """Una instalación pequeña y un GitHub de mentira con tres versiones."""
    app, datos = tmp_path / "app", tmp_path / "data"
    (app / "static").mkdir(parents=True)
    (app / "bin").mkdir()
    datos.mkdir()
    versiones = [{"web.py": b"v3", "static/app.js": b"js2", "README.md": b"c"},
                 {"web.py": b"v2", "static/app.js": b"js1", "README.md": b"b"},
                 {"web.py": b"v1", "static/app.js": b"js1", "README.md": b"a"}]
    pedidas = []

    def api(url, limite):
        pedidas.append(url)
        if "info/refs" in url:
            return b"001e# service=git-upload-pack\n0000015a" + api.cabeza.encode() + b" HEAD\0multi_ack\n"
        if url.endswith("commits.atom"):
            return ('<feed xmlns="http://www.w3.org/2005/Atom">' + "".join(
                f"<entry><id>tag:github.com,2008:Grit::Commit/{str(i) * 40}</id><title>\n Cambio {i} &amp; más\n</title>"
                "<updated>2026-12-23T10:00:00Z</updated></entry>" for i in range(len(versiones))) + "</feed>").encode()
        salida = io.BytesIO()
        with tarfile.open(fileobj=salida, mode="w:gz") as tar:
            for ruta, d in versiones[int(url[-1])].items():
                info = tarfile.TarInfo("musikita-web-x/" + ruta)
                info.size = len(d)
                tar.addfile(info, io.BytesIO(d))
        return salida.getvalue()

    def instalar(i):
        for p, d in versiones[i].items():
            if p != "README.md":
                (app / p).write_bytes(d)

    monkeypatch.setattr(actualizar, "RAIZ", app)
    monkeypatch.setattr(actualizar, "_bajar", api)
    monkeypatch.setattr(actualizar, "ACTIVO", True)
    for nombre, fichero in (("ESTADO", "actualizacion.json"), ("PEDIDO", "actualizador.pedido"),
                            ("LISTO", "actualizador.listo"), ("RESULTADO", "actualizador.json")):
        monkeypatch.setattr(actualizar, nombre, datos / fichero)
    api.cabeza = "0" * 40
    api.instalar, api.pedidas, api.versiones, api.datos, api.app = instalar, pedidas, versiones, datos, app
    return api


def test_blob_es_el_de_git():
    assert actualizar.blob(b"hola\n") == subprocess.run(
        ["git", "hash-object", "--stdin"], input=b"hola\n", capture_output=True, check=True).stdout.decode().strip()


def test_compara_y_no_repite_consultas(repo):
    repo.instalar(0)
    assert actualizar.comprobar()["estado"] == "al_dia"
    n = len(repo.pedidas)
    actualizar.comprobar()
    actualizar.comprobar(forzar=True)
    assert len(repo.pedidas) == n
    # Al instalar otra versión el aviso guardado deja de valer sin esperar 12 horas.
    repo.instalar(2)
    datos = actualizar.comprobar()
    assert datos["estado"] == "nueva"
    assert [c["titulo"] for c in datos["cambios"]] == ["Cambio 0 & más", "Cambio 1 & más"]


def test_recuerda_la_instalada_y_descarga_solo_lo_nuevo(repo):
    repo.instalar(2)
    assert actualizar.comprobar()["instalado"] == "2" * 40
    repo.pedidas.clear()
    actualizar.ESTADO.write_text(json.dumps({**json.loads(actualizar.ESTADO.read_text()), "intento": 0}))
    assert len(actualizar.comprobar()["cambios"]) == 2
    assert len(repo.pedidas) == 3       # el canal, la referencia y la última versión


def test_recien_publicado_aunque_el_canal_no_lo_liste(repo):
    repo.versiones.append({"web.py": b"v4", "static/app.js": b"js3"})
    api_canal = actualizar._bajar
    repo.cabeza = "e" * 39 + "3"
    actualizar._bajar = lambda url, limite: (api_canal(url, limite).replace(b"3" * 40, b"no") if url.endswith("atom") else api_canal(url, limite))
    repo.instalar(3)
    assert actualizar.comprobar()["estado"] == "al_dia"
    repo.instalar(0)
    assert [c["titulo"] for c in actualizar.comprobar()["cambios"]] == ["Cambios recién publicados"]


def test_muy_antigua_pero_reconocida_sigue_siendo_nueva(repo):
    repo.instalar(2)
    actualizar.comprobar()
    guardado = json.loads(actualizar.ESTADO.read_text())
    actualizar.ESTADO.write_text(json.dumps({**guardado, "intento": 0, "instalado": "f" * 40}))
    datos = actualizar.comprobar()
    assert datos["estado"] == "nueva" and len(datos["cambios"]) == 3


def test_solo_documentacion_no_es_version_nueva(repo):
    repo.versiones[0].update({"web.py": b"v2", "static/app.js": b"js1", "README.md": b"otra"})
    repo.instalar(1)
    assert actualizar.comprobar()["estado"] == "al_dia"


def test_con_cambios_propios_avisa_sin_inventar(repo):
    repo.instalar(0)
    (repo.app / "web.py").write_bytes(b"mio")
    datos = actualizar.comprobar()
    assert datos["estado"] == "distinta" and datos["instalado"] == ""


def test_sin_red_conserva_lo_sabido(repo, monkeypatch):
    repo.instalar(1)
    assert actualizar.comprobar()["estado"] == "nueva"
    def caido(*_):
        raise requests.ConnectionError
    monkeypatch.setattr(actualizar, "_bajar", caido)
    viejo = json.loads(actualizar.ESTADO.read_text())
    actualizar.ESTADO.write_text(json.dumps({**viejo, "intento": 0}))
    datos = actualizar.comprobar()
    assert datos["estado"] == "nueva" and datos["fallo"]


def test_no_sale_de_la_carpeta(repo):
    (repo.app.parent / "secreto.py").write_bytes(b"x")
    assert actualizar._blob_local("../secreto.py") is None


@pytest.fixture
def cliente(repo, monkeypatch):
    repo.user = porusuario.ADMIN
    monkeypatch.setattr(web, "usuario_verificado", lambda: repo.user)
    return web.app.test_client()


def test_solo_el_admin_ve_y_actualiza(repo, cliente):
    repo.instalar(1)
    repo.user = "invitada"
    assert cliente.get("/api/actualizacion").json == {"visible": False}
    assert cliente.post("/api/actualizacion").status_code == 403
    repo.user = None
    assert cliente.post("/api/actualizacion").status_code in (401, 403)
    assert not repo.pedidas


def test_pedir_la_actualizacion(repo, cliente):
    repo.instalar(1)
    datos = cliente.get("/api/actualizacion").json
    assert datos["estado"] == "nueva" and not datos["automatica"] and datos["orden"]
    assert cliente.post("/api/actualizacion").status_code == 409      # sin vigilante en el anfitrión
    actualizar.LISTO.write_text("1")
    assert cliente.post("/api/actualizacion").status_code == 202
    assert actualizar.PEDIDO.exists()
    assert cliente.get("/api/actualizacion").json["instalando"]
    actualizar.PEDIDO.unlink()
    actualizar.RESULTADO.write_text(json.dumps({"estado": "error", "cuando": time.time(), "detalle": "sin espacio"}))
    datos = cliente.get("/api/actualizacion").json
    assert datos["error"] == "sin espacio" and not datos["instalando"]
    repo.instalar(0)
    assert cliente.post("/api/actualizacion").status_code == 409


def _anfitrion(tmp_path, falla=""):
    """Clon con un commit pendiente y un docker que solo apunta lo que le piden."""
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    git = lambda *a, **k: subprocess.run(["git", *a], env=env, check=True, capture_output=True, **k)
    origen, clon, bin_ = tmp_path / "origen", tmp_path / "clon", tmp_path / "bin"
    (origen / "deploy").mkdir(parents=True)
    (origen / "deploy/actualizador.sh").write_bytes((RAIZ / "deploy/actualizador.sh").read_bytes())
    (origen / "deploy/actualizador.sh").chmod(0o755)
    (origen / "v").write_text("1")
    git("init", "-qb", "main", cwd=origen); git("add", ".", cwd=origen); git("commit", "-qm", "1", cwd=origen)
    git("clone", "-q", str(origen), str(clon))
    (origen / "v").write_text("2")
    git("commit", "-qam", "2", cwd=origen)
    bin_.mkdir()
    (bin_ / "docker").write_text(f'#!/bin/sh\necho "$@" >> "{tmp_path}/docker.log"\n[ "$1" = ps ] && echo id\n'
                                 f'[ -n "{falla}" ] && [ "$2" = "{falla}" ] && exit 1\nexit 0\n')
    (bin_ / "docker").chmod(0o755)
    datos = clon / "data"
    datos.mkdir()
    (datos / "actualizador.pedido").write_text('{"orden":"rm -rf /"}')
    env["PATH"] = f"{bin_}:{env['PATH']}"
    env.pop("MUSIKITA_STATE_DIR", None)
    res = subprocess.run([str(clon / "deploy/actualizador.sh"), "run"], env=env, capture_output=True, text=True, timeout=30)
    return res, clon, datos, (tmp_path / "docker.log").read_text() if (tmp_path / "docker.log").exists() else ""


def test_anfitrion_actualiza_con_docker(tmp_path):
    res, clon, datos, log = _anfitrion(tmp_path)
    assert res.returncode == 0, res.stderr
    assert (clon / "v").read_text() == "2"
    assert "compose build musikita" in log and "compose up -d musikita" in log
    assert not (datos / "actualizador.pedido").exists()
    assert json.loads((datos / "actualizador.json").read_text())["estado"] == "ok"


def test_anfitrion_no_cambia_el_contenedor_si_no_construye(tmp_path):
    res, _, datos, log = _anfitrion(tmp_path, "build")
    assert res.returncode != 0 and "up -d" not in log
    assert json.loads((datos / "actualizador.json").read_text())["estado"] == "error"


def test_escribir_no_sigue_enlaces(tmp_path):
    victima = tmp_path / "victima"
    victima.write_text("intacta")
    (tmp_path / "salida").symlink_to(victima)
    guion = (RAIZ / "deploy/actualizador.sh").read_text().split('case "${1:-}" in')[0]
    subprocess.run(["bash", "-c", guion + f'\necho x | escribir "{tmp_path}/salida"'], check=True)
    assert victima.read_text() == "intacta" and (tmp_path / "salida").read_text() == "x\n"


def test_app_android(tmp_path, monkeypatch):
    """La app instalada se actualiza desde su propio servidor, con sesión y solo esos dos ficheros."""
    monkeypatch.setattr(actualizar, "APP", tmp_path)
    monkeypatch.setattr(web, "AUTH_ESTRICTA", True)
    monkeypatch.setattr(web, "ping_navidrome", lambda auth: auth.get("t") == "bien")
    c = web.app.test_client()
    ok = "?u=lulu&t=bien&s=x"
    assert c.get("/api/app/version.json" + ok).status_code == 404
    (tmp_path / "version.json").write_text('{"versionCode": 7}')
    (tmp_path / "musikita.apk").write_bytes(b"0123456789")
    (tmp_path / "otro.txt").write_text("no")
    assert c.get("/api/app/version.json").status_code == 401
    assert c.get("/api/app/version.json" + ok).get_json() == {"versionCode": 7}
    r = c.get("/api/app/musikita.apk" + ok)
    assert r.data == b"0123456789" and r.mimetype == "application/vnd.android.package-archive"
    assert c.get("/api/app/musikita.apk" + ok, headers={"Range": "bytes=2-4"}).data == b"234"
    assert c.get("/api/app/otro.txt" + ok).status_code == 404
