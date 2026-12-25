"""Lo que protege a MusiKita cuando se publica en internet."""
from unittest import mock

import pytest

import config
import web
import web_session

PROXY = {"X-Real-IP": "203.0.113.7"}
BIEN = "u=ana&t=ok&s=1"


@pytest.fixture(autouse=True)
def limpio(monkeypatch):
    for guardado in (web_session.VALID, web_session.REJECTED, web_session.FAILURES):
        guardado.clear()
    monkeypatch.setattr(web, "ping_navidrome", lambda a: a.get("t") == "ok")
    monkeypatch.setattr(config, "EDITORS", frozenset())


@pytest.fixture
def navidrome(monkeypatch):
    resp = mock.Mock(status_code=200, headers={"content-type": "application/json"}, content=b"{}", text="{}")
    pedido = mock.Mock(return_value=resp)
    monkeypatch.setattr(web.requests, "request", pedido)
    return pedido


@pytest.mark.parametrize("ruta", ["%2e%2e/api/user", "../api/user", "%2e%2e/auth/login", "ping.view/%2e%2e/%2e%2e/api/user",
                                  "%252e%252e/api/user", "ping.view%3Fx=1", "ping.view%23", "a%5c..%5capi"])
def test_rest_no_sale_de_la_api_subsonic(navidrome, ruta):
    assert web.app.test_client().get(f"/rest/{ruta}").status_code == 404
    navidrome.assert_not_called()


def test_rest_admite_metodos_con_y_sin_view(navidrome):
    c = web.app.test_client()
    assert c.get("/rest/ping").status_code == c.get("/rest/getAlbumList2.view").status_code == 200


def test_fuerza_bruta_en_rest_se_corta_por_direccion(navidrome):
    c = web.app.test_client()
    codigos = [c.get(f"/rest/ping.view?u=admin&t=mal{i}&s=1", headers=PROXY).status_code for i in range(35)]
    assert codigos[:30] == [200] * 30 and set(codigos[30:]) == {429}
    # tampoco por POST ni por /api, y otra dirección no paga por ello
    assert c.post("/rest/ping.view", data={"u": "admin", "p": "otra"}, headers=PROXY).status_code == 429
    assert c.get("/api/cola?u=admin&t=mas&s=1", headers=PROXY).status_code == 429
    assert c.get(f"/api/cola?{BIEN}", headers={"X-Real-IP": "203.0.113.8"}).status_code == 200


def test_el_mismo_fallo_repetido_cuenta_una_vez(navidrome):
    """Una app con la contraseña antigua insiste: no debe bloquear el acceso con la nueva."""
    c = web.app.test_client()
    for _ in range(60):
        assert c.get("/api/cola?u=ana&t=vieja&s=1", headers=PROXY).status_code == 401
    assert c.get(f"/api/cola?{BIEN}", headers=PROXY).status_code == 200


def test_post_de_subsonic_llega_entero(navidrome):
    web.app.test_client().post("/rest/createPlaylist.view", data="u=ana&t=ok&s=1&name=x&songId=a&songId=b",
                               content_type="application/x-www-form-urlencoded", headers=PROXY)
    assert navidrome.call_args.kwargs["data"] == b"u=ana&t=ok&s=1&name=x&songId=a&songId=b"


def test_navidrome_caido_no_cuenta_como_fallo(monkeypatch):
    monkeypatch.setattr(web, "ping_navidrome", lambda a: None)
    assert web.app.test_client().get(f"/api/cola?{BIEN}", headers=PROXY).status_code == 503
    assert not web_session.FAILURES and not web_session.REJECTED


@pytest.mark.parametrize("ruta", sorted(web.SOLO_EDITORES))
def test_solo_los_editores_cambian_la_biblioteca(monkeypatch, ruta):
    monkeypatch.setattr(config, "EDITORS", frozenset({"admin", "lulu"}))
    c = web.app.test_client()
    assert c.post(f"{ruta}?{BIEN}", json={}).status_code == 403
    assert c.post(f"{ruta}/?{BIEN}", json={}).status_code in (403, 404, 405)


def test_editor_y_modo_abierto_siguen_pudiendo(monkeypatch):
    c = web.app.test_client()
    assert c.post(f"/api/bajar?{BIEN}", json={}).status_code == 400      # pasa el permiso; falta el id
    monkeypatch.setattr(config, "EDITORS", frozenset({"ana"}))
    assert c.post(f"/api/bajar?{BIEN}", json={}).status_code == 400
    assert c.post("/api/bajar?u=admin&t=ok&s=1", json={}).status_code == 400


@pytest.mark.strict_auth
def test_todo_api_exige_cuenta():
    c = web.app.test_client()
    for regla in web.app.url_map.iter_rules():
        if regla.rule.startswith("/api/"):
            ruta = regla.rule
            for arg in regla.arguments:
                ruta = ruta.replace(f"<{arg}>", "abcdefgh")
            metodo = "POST" if "POST" in regla.methods else "GET"
            assert c.open(ruta, method=metodo, headers=PROXY).status_code == 401, ruta


@pytest.mark.parametrize("conexion,ip", [("127.0.0.1", "203.0.113.7"), ("192.0.2.50", "192.0.2.50")])
def test_navidrome_recibe_la_ip_real(monkeypatch, navidrome, conexion, ip):
    """Su bloqueo es por IP y usuario; la que diga un cliente que no es el proxy no vale."""
    monkeypatch.undo()
    pings = []
    monkeypatch.setattr(web.requests, "request", navidrome)
    monkeypatch.setattr(web.requests, "get", lambda *a, **k: pings.append(k["headers"]) or mock.Mock(
        json=lambda: {"subsonic-response": {"status": "ok"}}))
    web.app.test_client().get(f"/rest/ping.view?{BIEN}", headers=PROXY, environ_base={"REMOTE_ADDR": conexion})
    assert pings == [{"X-Real-IP": ip}]
    assert navidrome.call_args.kwargs["headers"]["X-Real-IP"] == ip


def test_las_redirecciones_no_bajan_a_http(navidrome):
    """La petición lleva el token en la URL: nunca puede acabar en http://."""
    c = web.app.test_client()
    r = c.get("/rest//ping.view?u=ana&t=ok&s=1", headers={**PROXY, "X-Forwarded-Proto": "https"}, base_url="http://musica.example")
    assert r.status_code == 308
    assert r.headers["Location"] == "/rest/ping.view?u=ana&t=ok&s=1"
