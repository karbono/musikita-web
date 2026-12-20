"""Tests de configuración portable, modo HTTP directo, fallback OpenSubsonic y scrobble."""
import sqlite3
from collections import deque
from unittest.mock import Mock

import pytest

import catalogo
import config
import porusuario
import web
import web_session


def test_config_env_file_y_prioridad(tmp_path, monkeypatch):
    env_file = tmp_path / "musikita.env"
    env_file.write_text(
        "# comentario\n"
        "MUSIKITA_SUBSONIC_URL=http://from-file:4533\n"
        "MUSIKITA_PUBLIC_HOST=from-file.example.com\n"
        "MUSIKITA_USER_ALIASES=old:admin,otro:admin\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("MUSIKITA_SUBSONIC_URL", raising=False)
    monkeypatch.setenv("MUSIKITA_PUBLIC_HOST", "from-env.example.com")
    config._parse_env_file(env_file)
    assert config.env("MUSIKITA_SUBSONIC_URL") == "http://from-file:4533"
    assert config.env("MUSIKITA_PUBLIC_HOST") == "from-env.example.com"
    assert config._parse_aliases(config.env("MUSIKITA_USER_ALIASES")) == {"old": "admin", "otro": "admin"}


def test_config_defaults_limpios():
    assert config.USER_ALIASES == {}
    assert config.ADMIN_LIBRARY_PATH == ""
    assert config.ADMIN_MUSIC_FOLDER_ID == ""
    assert config.is_trusted_proxy("127.0.0.1", ["127.0.0.1", "::1"])
    assert config.is_trusted_proxy("10.0.0.5", ["10.0.0.0/8"])
    assert not config.is_trusted_proxy("192.0.2.1", ["127.0.0.1", "::1"])


def test_http_directo_sin_public_host(monkeypatch):
    monkeypatch.setattr(web_session, "HOST", "")
    monkeypatch.setattr(web_session, "TRUSTED_PROXIES", ("127.0.0.1", "::1"))
    monkeypatch.setattr(web_session, "SESSIONS", {})
    monkeypatch.setattr(web_session, "ATTEMPTS", deque(maxlen=web_session.ATTEMPTS.maxlen))
    monkeypatch.setattr(web, "ping_navidrome", lambda auth: True)
    client = web.app.test_client()

    base = "http://localhost:8088"
    headers = {"X-MusiKita": "web", "Origin": base, "Sec-Fetch-Site": "same-origin"}
    data = {"u": "alice", "s": "0" * 32, "t": "1" * 32}

    res = client.post("/sesion", base_url=base, headers=headers, json=data)
    assert res.status_code == 200
    cookie = res.headers["Set-Cookie"]
    assert cookie.startswith("musikita_session=")
    assert "Secure" not in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=Strict" in cookie

    bad_origin = client.post(
        "/sesion",
        base_url=base,
        headers={**headers, "Origin": "http://evil.example.com"},
        json=data,
    )
    assert bad_origin.status_code == 403

    bad_fetch = client.post(
        "/sesion",
        base_url=base,
        headers={**headers, "Sec-Fetch-Site": "cross-site"},
        json=data,
    )
    assert bad_fetch.status_code == 403

    # X-Forwarded-Proto: https desde proxy confiable activa cookie __Host-musikita + Secure
    https_res = client.post(
        "/sesion",
        base_url=base,
        headers={
            "X-MusiKita": "web",
            "Origin": "https://localhost:8088",
            "Sec-Fetch-Site": "same-origin",
            "X-Forwarded-Proto": "https",
        },
        environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
        json=data,
    )
    assert https_res.status_code == 200
    https_cookie = https_res.headers["Set-Cookie"]
    assert https_cookie.startswith("__Host-musikita=")
    assert "Secure" in https_cookie

    # X-Forwarded-Proto: https desde IP NO confiable se ignora
    untrusted_res = client.post(
        "/sesion",
        base_url=base,
        headers={
            "X-MusiKita": "web",
            "Origin": "https://localhost:8088",
            "Sec-Fetch-Site": "same-origin",
            "X-Forwarded-Proto": "https",
        },
        environ_overrides={"REMOTE_ADDR": "192.0.2.99"},
        json=data,
    )
    assert untrusted_res.status_code == 403


def test_catalogo_fallback_opensubsonic_sin_navidrome_db(monkeypatch):
    monkeypatch.setattr(web, "NAVIDROME", "")
    monkeypatch.setattr(web, "ESCUCHAS", web.ESCUCHAS.with_name("no-existe-escuchas.db"))
    monkeypatch.setattr(web_session, "HOST", "")
    monkeypatch.setattr(web_session, "SESSIONS", {})
    monkeypatch.setattr(web, "ping_navidrome", lambda auth: True)

    fake_song = {
        "id": "s1",
        "title": "Demo Song",
        "artist": "Demo Artist",
        "artistId": "ar1",
        "album": "Demo Album",
        "albumId": "al1",
        "duration": 180,
        "year": 2025,
        "genre": "Rock",
        "bitRate": 320,
        "suffix": "flac",
        "created": "2026-01-01T10:00:00Z",
        "playCount": 3,
        "starred": "2026-01-02T10:00:00Z",
    }

    def fake_get(url, params=None, **kwargs):
        resp = Mock()
        resp.raise_for_status.return_value = None
        if url.endswith("/getAlbumList2.view"):
            resp.json.return_value = {
                "subsonic-response": {
                    "status": "ok",
                    "albumList2": {"album": [{"id": "al1", "name": "Demo Album", "artist": "Demo Artist", "year": 2025}]},
                }
            }
        elif url.endswith("/getGenres.view"):
            resp.json.return_value = {
                "subsonic-response": {"status": "ok", "genres": {"genre": [{"value": "Rock"}]}}
            }
        elif url.endswith("/getRandomSongs.view"):
            resp.json.return_value = {"subsonic-response": {"status": "ok", "randomSongs": {"song": [fake_song]}}}
        elif url.endswith("/getStarred2.view"):
            resp.json.return_value = {"subsonic-response": {"status": "ok", "starred2": {"song": [fake_song]}}}
        else:
            resp.json.return_value = {"subsonic-response": {"status": "ok"}}
        return resp

    monkeypatch.setattr(catalogo.requests, "get", fake_get)

    client = web.app.test_client()
    base = "http://localhost:8088"
    headers = {"X-MusiKita": "web", "Origin": base, "Sec-Fetch-Site": "same-origin"}
    view = client.post("/sesion", base_url=base, headers=headers, json={"u": "alice", "s": "0" * 32, "t": "1" * 32}).json["view"]

    r_alb = client.get(f"/api/web/catalogo?kind=albums&mk={view}", base_url=base, headers=headers)
    assert r_alb.status_code == 200
    assert r_alb.json["items"][0]["id"] == "al1"
    assert "rock" in r_alb.json["genres"]

    r_songs = client.get(f"/api/web/catalogo?kind=songs&mk={view}", base_url=base, headers=headers)
    assert r_songs.status_code == 200
    assert r_songs.json["items"][0]["id"] == "s1"
    assert r_songs.json["items"][0]["quality"] == "lossless"

    r_ses = client.get(f"/api/web/sesion?minutes=15&mk={view}", base_url=base, headers=headers)
    assert r_ses.status_code == 200
    assert r_ses.json["items"][0]["id"] == "s1"

    r_stats = client.get(f"/api/web/estadisticas?mk={view}", base_url=base, headers=headers)
    assert r_stats.status_code == 200
    assert r_stats.json["plays"] == 0


def test_registrar_scrobble_y_dedup(tmp_path, monkeypatch):
    db = tmp_path / "escuchas.db"
    monkeypatch.setattr(web, "ESCUCHAS", db)
    monkeypatch.setattr(web, "NAVIDROME", "")
    monkeypatch.setattr(porusuario, "ALIAS", {})

    fake_resp = Mock()
    fake_resp.json.return_value = {
        "subsonic-response": {"status": "ok", "song": {"artist": "Alpha", "title": "Track One"}}
    }
    monkeypatch.setattr(web.requests, "get", lambda *a, **kw: fake_resp)

    auth = {"u": "alice", "s": "0" * 32, "t": "1" * 32}
    web._registrar_scrobble("song1", "alice", auth)
    web._registrar_scrobble("song1", "alice", auth)

    con = sqlite3.connect(db)
    rows = con.execute("SELECT usuario, artistas, titulo, fuente FROM escuchas").fetchall()
    con.close()
    assert rows == [("alice", "Alpha", "Track One", "scrobble")]


@pytest.mark.strict_auth
def test_auth_estricta_por_defecto(monkeypatch):
    monkeypatch.setattr(web, "AUTH_ESTRICTA", True)
    client = web.app.test_client()
    assert client.get("/api/resumen").status_code == 401


def test_cmd_tool_usa_venv_para_bin_propios():
    import sys
    local_bin = str(config.APP_DIR / "bin" / "ytm-import")
    assert web._cmd_tool(local_bin, "revisar") == [sys.executable, str((config.APP_DIR / "bin" / "ytm-import").resolve()), "revisar"]
    assert web._cmd_tool("/usr/local/bin/otro", "arg") == ["/usr/local/bin/otro", "arg"]


def test_scrobble_ignora_usuarios_configurados(tmp_path, monkeypatch):
    db = tmp_path / "escuchas.db"
    monkeypatch.setattr(web, "ESCUCHAS", db)
    monkeypatch.setattr(web, "NAVIDROME", "")
    monkeypatch.setattr(config, "IGNORE_USERS", frozenset({"speaker"}))
    monkeypatch.setattr(web.requests, "get", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not query")))

    auth = {"u": "Speaker", "s": "0" * 32, "t": "1" * 32}
    web._registrar_scrobble("song1", "Speaker", auth)
    assert not db.exists()


def test_ytm_escuchas_ignora_usuarios(tmp_path, monkeypatch):
    import importlib.machinery
    import importlib.util

    path = str(config.APP_DIR / "bin" / "ytm-escuchas")
    loader = importlib.machinery.SourceFileLoader("ytm_escuchas_test", path)
    spec = importlib.util.spec_from_loader("ytm_escuchas_test", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)

    db = tmp_path / "escuchas.db"
    monkeypatch.setattr(mod, "DB", db)
    monkeypatch.setattr(mod, "IGNORAR", frozenset({"speaker"}))
    monkeypatch.setattr(
        mod,
        "lineas_journal",
        lambda cursor: [
            {"__CURSOR": "c1", "__REALTIME_TIMESTAMP": "1700000000000000", "MESSAGE": 'msg="Now Playing" artist="A" title="T1" user=Speaker'},
            {"__CURSOR": "c2", "__REALTIME_TIMESTAMP": "1700000001000000", "MESSAGE": 'msg="Now Playing" artist="B" title="T2" user=alice'},
        ],
    )
    mod.main()

    con = sqlite3.connect(db)
    rows = con.execute("SELECT usuario, artistas, titulo FROM escuchas").fetchall()
    con.close()
    assert rows == [("alice", "B", "T2")]


def test_find_bin_en_venv_con_symlink(tmp_path, monkeypatch):
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    real_py = real_dir / "python3"
    real_py.write_text("#!/bin/sh\n", encoding="utf-8")
    real_py.chmod(0o755)

    venv_dir = tmp_path / "venv"
    venv_bin = venv_dir / "bin"
    venv_bin.mkdir(parents=True)
    venv_py = venv_bin / "python"
    venv_py.symlink_to(real_py)
    tool = venv_bin / "demo-tool"
    tool.write_text("#!/bin/sh\n", encoding="utf-8")
    tool.chmod(0o755)

    monkeypatch.setattr(config.sys, "executable", str(venv_py))
    monkeypatch.setattr(config.sys, "prefix", str(venv_dir))
    assert config._find_bin("demo-tool") == str(tool)
