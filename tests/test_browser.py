"""Pruebas con identidades, SQLite y credenciales ficticias."""
import gzip
import hashlib
import json
import re
import sqlite3
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

import pytest

import fiesta
import web
import web_session

TEST_HOST = "music.example.com"
BASE = "https://" + TEST_HOST
H = {"X-MusiKita": "web", "Origin": BASE, "Sec-Fetch-Site": "same-origin"}
DATA = dict(u="otro", s="0"*32, t="1"*32)


def call(c, path, method="GET", headers=H, **opts):
    return c.open(path, method=method, base_url=BASE, headers=headers, **opts)


def login(c, user="otro"):
    response = call(c, "/sesion", "POST", json={**DATA, "u": user})
    assert response.status_code == 200
    cookie = response.headers["Set-Cookie"]
    for field in ("Secure", "HttpOnly", "SameSite=Strict", "Path=/"):
        assert field in cookie
    assert "Domain=" not in cookie
    assert DATA["t"] not in response.text and DATA["t"] not in cookie
    return response.json["view"]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(web_session, "HOST", TEST_HOST)
    monkeypatch.setattr(web_session, "SESSIONS", {})
    monkeypatch.setattr(web_session, "ATTEMPTS", deque(maxlen=web_session.ATTEMPTS.maxlen))
    monkeypatch.setattr(web, "ping_navidrome", lambda auth: True)
    monkeypatch.setattr(fiesta, "ROOMS", {})
    return web.app.test_client()


def test_exige_sesion_incluso_en_lan(client):
    assert call(client, "/api/web/catalogo").status_code == 401
    assert call(client, "/api/cola?mk=viejo").status_code == 401
    assert call(client, "/sesion", "POST", json=DATA, headers={}).status_code == 403
    assert call(client, "/sesion", "POST", json=DATA, headers={**H, "Origin": "https://evil.example.com"}).status_code == 403
    assert call(client, "/sesion", "POST", json={}).status_code == 400
    assert call(client, "/sesion", "POST", json=DATA, environ_overrides={"REMOTE_ADDR": "192.0.2.1"}).status_code == 403
    assert call(client, "/sesion").json == {"user": None}


def test_sesion_invalida_o_servidor_temporalmente_caido(client, monkeypatch):
    view = login(client)
    item = next(iter(web_session.SESSIONS.values()))
    item["verified"] -= 80
    monkeypatch.setattr(web, "ping_navidrome", lambda auth: None)
    assert call(client, "/sesion").status_code == 503
    assert len(web_session.SESSIONS) == 1
    monkeypatch.setattr(web, "ping_navidrome", lambda auth: False)
    assert call(client, "/api/cola?mk="+view).status_code == 401
    assert call(client, "/sesion", "POST", json=DATA).status_code == 401
    assert not web_session.SESSIONS


def test_frenar_fallos_sin_contar_indisponibilidad_ni_afectar_a_otra_cuenta(client, monkeypatch):
    ping = Mock(return_value=None)
    monkeypatch.setattr(web, "ping_navidrome", ping)

    def attempt(user):
        return call(client, "/sesion", "POST", json={**DATA, "u": user})

    assert attempt("otro").status_code == 503
    assert not web_session.ATTEMPTS
    ping.return_value = False
    for _ in range(15):
        assert attempt("otro").status_code == 401
    limited = attempt("OTRO")
    assert limited.status_code == 429 and limited.headers["Retry-After"] == "60"
    assert ping.call_count == 16
    ping.return_value = True
    assert attempt("otra").status_code == 200
    monkeypatch.setattr(web_session, "LOGIN_WINDOW", 0)
    assert attempt("otro").status_code == 200
    assert not web_session.ATTEMPTS


def test_sesion_caducada(client):
    login(client)
    item = next(iter(web_session.SESSIONS.values()))
    assert call(client, "/sesion").json["user"] == "otro"
    item["expires"] = 0
    assert call(client, "/sesion").json["user"] is None
    assert not web_session.SESSIONS


def test_rotacion_por_cuenta_y_orden_de_alta(client):
    login(client, "otra")
    tabs = [web.app.test_client() for _ in range(web_session.PER_USER + 1)]
    for i, c in enumerate(tabs):
        login(c, "OTRO" if i % 2 else "otro")
    assert call(tabs[0], "/sesion").json["user"] is None
    assert call(client, "/sesion").json["user"] == "otra"
    assert all(call(c, "/sesion").json["user"] for c in tabs[1:])
    login(tabs[-1])
    assert call(tabs[1], "/sesion").json["user"] == "OTRO"
    assert len(web_session.SESSIONS) == web_session.PER_USER + 1


def test_altas_concurrentes_de_una_cuenta_no_saturan_el_servicio(client):
    def create(i):
        return login(web.app.test_client(), "Prueba" if i % 2 else "prueba")
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(create, range(web_session.MAX_SESSIONS + 1)))
    assert len(web_session.SESSIONS) == web_session.PER_USER
    login(client, "otra")
    assert call(client, "/sesion").json["user"] == "otra"


def test_tope_global_y_limpieza_de_caducadas(client, monkeypatch):
    monkeypatch.setattr(web_session, "MAX_SESSIONS", 2)
    login(client, "uno")
    login(web.app.test_client(), "dos")
    extra = web.app.test_client()
    assert call(extra, "/sesion", "POST", json=DATA).status_code == 503
    assert call(client, "/sesion").json["user"] == "uno"
    login(extra, "dos")
    assert len(web_session.SESSIONS) == 2
    next(v for v in web_session.SESSIONS.values() if v["owner"] == "dos")["expires"] = 0
    login(web.app.test_client(), "tres")
    assert call(client, "/sesion").json["user"] == "uno"
    assert len(web_session.SESSIONS) == 2


def test_sesion_usuario_y_proxy(client):
    view = login(client)
    assert call(client, "/sesion").json["user"] == "otro"
    assert call(client, "/api/cola?mk="+view, headers={}).status_code == 403
    assert call(client, "/api/cola?mk="+view+"&u=admin").status_code == 400
    r = call(client, "/api/resumen?mk="+view, headers={**H, "X-Real-IP": "127.0.0.1"})
    assert r.json["usuario"] == "otro"
    assert "no-store" in r.headers["Cache-Control"]
    assert call(client, "/rest/star.view?mk="+view, headers={}).status_code == 403
    assert call(client, "/rest/otro.view?mk="+view).status_code == 403
    rsp = Mock(status_code=200, headers={"content-type":"application/json"}, content=b"{}")
    with patch.object(web.requests, "request", return_value=rsp) as req:
        assert call(client, "/rest/createPlaylist.view?songId=1&songId=2&mk="+view).status_code == 200
        args = req.call_args.kwargs["params"]
        assert [v for k, v in args if k == "songId"] == ["1", "2"]
        assert all((k, v) in args for k, v in DATA.items())
        assert "mk" not in dict(args)
        assert call(client, "/rest/getCoverArt.view?mk="+view, headers={}).status_code == 200
    current = login(client, "otra")
    assert call(client, "/api/cola?mk="+view).status_code == 401
    assert call(client, "/sesion?mk="+view, "DELETE").status_code == 401
    assert call(client, "/sesion", "DELETE").status_code == 401
    assert call(client, "/sesion").json["user"] == "otra"
    assert call(client, "/sesion?mk="+current, "DELETE").status_code == 200
    assert not web_session.SESSIONS


def test_cache_solo_estaticos(client):
    asset = f"/static/{web_session.VERSION}/app.js"
    with client.get(asset, headers={"Accept-Encoding": "gzip"}) as res:
        assert gzip.decompress(res.data) == (web.STATIC_DIR/"app.js").read_bytes()
        assert "immutable" in res.cache_control
        assert "Accept-Encoding" in res.vary
        etag = res.headers["ETag"]
    with client.get(asset, headers={"Accept-Encoding":"gzip", "If-None-Match":etag}) as res:
        assert res.status_code == 304
    with client.get(asset, headers={"Accept-Encoding":"gzip;q=0"}) as res:
        assert "Content-Encoding" not in res.headers
    for url in ("/", "/sw.js"):
        with client.get(url) as res:
            assert "no-cache" in res.cache_control
    assert client.get(f"/static/{web_session.VERSION}/web.py").status_code == 404


def test_gzip_no_confunde_subcarpetas_con_la_raiz(client, tmp_path, monkeypatch):
    (tmp_path / "otra").mkdir()
    (tmp_path / "otra" / "app.js").write_bytes(b"// recurso anidado")
    monkeypatch.setattr(web.app, "static_folder", str(tmp_path))
    with client.get("/static/otra/app.js", headers={"Accept-Encoding": "gzip"}) as res:
        assert res.status_code == 200
        data = gzip.decompress(res.data) if res.headers.get("Content-Encoding") == "gzip" else res.data
        assert data == b"// recurso anidado"


def test_arranque_y_recursos_versionados(client):
    version = web_session.VERSION
    sw = client.get("/sw.js").text
    html = client.get("/").text
    assert "musiquita-shell-" + version in sw and "/static/" + version + "/" in sw
    for name in ("app.js", "style.css", "view.css", "skins.css"):
        assert f"/static/{version}/{name}" in html
    for url in ("/", "/static/icon.svg", "/static/icon-192.png", "/manifest.webmanifest"):
        with client.get(url) as res:
            assert res.status_code == 200 and json.dumps(url) in sw
    scripts = {}
    for name in ("app.js", "api.js", "player.js", "widgets.js", "style.css", "view.css",
                 "sync.js", "atmosphere.js", "listening.js", "library.js", "search.js", "explore.js",
                 "videoclip.js", "party.js", "qr.js", "insights.js", "karaoke.js", "reorder.js", "stage.js", "skins.css", "light.css", "mode.js", "updates.js", "guide.js", "finish.js", "shared-settings.js"):
        with client.get(f"/static/{version}/{name}") as res:
            assert res.status_code == 200
            assert res.data == (web.STATIC_DIR / name).read_bytes()
            scripts[name] = res.text
    for name in ("app.js", "api.js", "player.js", "widgets.js", "style.css", "view.css", "insights.js", "karaoke.js"):
        assert name in sw
    assert "await restoreAuth()" in scripts["app.js"]
    assert "await setAuth(user, input.value)" in scripts["app.js"]
    assert "await clearAuth()" in scripts["app.js"]
    assert "authQuery" not in "".join(scripts.values())
    for name, body in scripts.items():
        if name.endswith(".js"):
            for link in re.findall(r'(?:from\s*|import\()["\x27]\./([a-z0-9-]+\.js)["\x27]', body):
                assert link in scripts, (name, link)
    for filename, symbol in (("player.js", "setQueueKey"), ("listening.js", "initListening"),
                             ("library.js", "renderLibrary"), ("party.js", "joinParty"),
                             ("widgets.js", "esc"), ("search.js", "renderSearch")):
        assert symbol in scripts["app.js"]
        assert re.search(r"export (?:async )?function " + symbol + r"\(", scripts[filename])


def test_qr_conserva_el_modulo_publicado_de_uqr():
    # uqr 0.1.2, dist/index.mjs tal cual, tras la cabecera con la licencia MIT.
    code = (web.STATIC_DIR / "qr.js").read_bytes().split(b"*/\n", 1)[1]
    assert hashlib.sha256(code).hexdigest() == "4b96346fc4d721f23e3cab19c06e201577d26f03c5d3dc6decc1468cd0a0d6c0"


def selection(ids, *indices):
    snapshot = json.dumps(ids, separators=(",", ":"), ensure_ascii=False).encode()
    return dict(playlistId="lista", fingerprint=hashlib.sha256(snapshot).hexdigest(),
                changes=[dict(index=i, id=ids[i]) for i in indices])


def test_retirada_verifica_lista_completa(client):
    view = login(client)
    target = "/api/web/playlist/quitar?mk=" + view
    ids = ["a", "b", "a", "c"]
    assert call(client, "/api/web/playlist/quitar", "POST", json=selection(ids, 1)).status_code == 401
    assert call(client, target, "POST", json=selection(ids, -1)).status_code == 400
    assert call(client, "/rest/updatePlaylist.view?songIndexToRemove=1&mk="+view).status_code == 400
    rsp = Mock()
    rsp.json.return_value = {"subsonic-response": {
        "status":"ok", "playlist":dict(id="lista", entry=[dict(id=x) for x in ids])}}
    with patch.object(web.requests, "get", return_value=rsp) as get:
        assert call(client, target, "POST", json=selection(["b","a","a","c"], 2)).status_code == 409
        assert get.call_count == 1
        result = call(client, target, "POST", json=selection(ids, 1, 2, 2))
        assert result.json == dict(ok=True, removed=2)
        assert get.call_count == 3 and get.call_args.args[0].endswith("/updatePlaylist.view")
        assert get.call_args.kwargs["params"]["songIndexToRemove"] == [2, 1]
        # Una pista no visible puede desplazar las posiciones que usa el servidor.
        rsp.json.return_value["subsonic-response"]["playlist"]["songCount"] = len(ids) + 1
        assert call(client, target, "POST", json=selection(ids, 1)).status_code == 409
        assert get.call_count == 4 and get.call_args.args[0].endswith("/getPlaylist.view")


def test_dos_retiradas_simultaneas(monkeypatch, client):
    ids = ["a", "b", "a", "c"]
    second = web.app.test_client()
    views = [login(client), login(second)]
    ready = threading.Barrier(2)
    calls = []

    def fake(endpoint, **kwargs):
        calls.append(endpoint)
        if endpoint == "getPlaylist":
            entries = [dict(id=x) for x in ids]
            time.sleep(.025)
            return dict(playlist=dict(id="lista", entry=entries))
        for i in kwargs["songIndexToRemove"]:
            ids.pop(i)
        return {}

    def take(i):
        payload = selection(ids, i)
        ready.wait(timeout=3)
        res = call([client, second][i], "/api/web/playlist/quitar?mk="+views[i], "POST", json=payload)
        return res.status_code

    monkeypatch.setattr(web, "_playlist_request", fake)
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(take, (0, 1)))
    assert sorted(codes) == [200, 409]
    assert calls == ["getPlaylist", "updatePlaylist", "getPlaylist"]
    assert ids == (["b", "a", "c"] if codes[0] == 200 else ["a", "a", "c"])


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "music.db"
    with sqlite3.connect(path) as con:
        con.executescript("""
        CREATE TABLE user(id, user_name);
        INSERT INTO user VALUES (1,'otro'),(2,'privado');
        CREATE TABLE user_library(user_id, library_id);
        INSERT INTO user_library VALUES (1,10),(2,20);
        CREATE TABLE annotation(item_id, user_id, item_type, play_count, play_date, starred);
        INSERT INTO annotation VALUES ('a',1,'media_file',5,'2020-01-01',1),('b',2,'media_file',2,'2020-01-01',1);
        CREATE TABLE media_file(id,title,artist,artist_id,album,album_id,duration,year,genre,suffix,bit_rate,bpm,created_at,album_artist,library_id,missing);
        INSERT INTO media_file VALUES
          ('a','Sol','Ana','1','Debut','al',180,2022,'','flac',900,120,'2022-01-01','Ana',10,0),
          ('b','Luna','Ana','1','Debut','al',220,0,'pop','opus',125,80,'2022-01-01','Ana',10,0),
          ('c','Mar','Otro','2','Cielo','bl',120,0,'','opus',220,80,'2023-01-01','Otro',20,0),
          ('d','Falta','Ana','1','Debut','al',220,0,'pop','opus',125,80,'2022-01-01','Ana',10,1);
        CREATE TABLE generos(artista, genero);
        INSERT INTO generos VALUES('Ana','rock');
        CREATE TABLE escuchas(ts,usuario,artistas,titulo);
        """)
        con.executemany("INSERT INTO escuchas VALUES (?,?,?,?)", [
            (int(time.time()),"otro","Ana","Sol"),(int(time.time()),"privado","Otro","Mar"),
            (int(time.time()),"otro","Ana","Sin duración")])
    monkeypatch.setattr(web, "NAVIDROME", f"file:{path}?mode=ro")
    monkeypatch.setattr(web, "ESCUCHAS", path)
    monkeypatch.setattr(web, "gustos", lambda user: {})


def test_catalogo_filtra_usuario_y_calidad(client, db):
    view = login(client)
    def catalog(args):
        return call(client, f"/api/web/catalogo?mk={view}&{args}").json
    assert catalog("")["total"] == 2
    assert catalog("kind=albums")["total"] == 1
    assert catalog("year=0")["items"][0]["id"] == "b"
    for cond in ("quality=lossless", "genre=rock", "rule=starred", "rule=rediscover", "quality=high"):
        assert [s["id"] for s in catalog(cond)["items"]] == ["a"]
    assert catalog("sort=alphabeticalByName&limit=1&offset=1")["items"][0]["title"] == "Sol"
    assert catalog("rule=unplayed")["items"][0]["id"] == "b"
    assert catalog("genre=otro")["items"] == []


@pytest.mark.parametrize("order", ["alphabeticalByName", "alphabeticalByArtist"])
def test_orden_de_albumes_independiente_del_tema_y_su_interprete(client, db, order):
    view = login(client)
    with sqlite3.connect(web.ESCUCHAS) as con:
        con.execute("UPDATE media_file SET title='Cero',artist='Ana',album='Zeta',album_artist='Zoe' WHERE id='a'")
        con.execute("UPDATE media_file SET title='Zeta',artist='Zoe',album='Cero',album_artist='Ana',album_id='otro' WHERE id='b'")
    def page(kind, offset):
        url = f"/api/web/catalogo?mk={view}&kind={kind}&sort={order}&offset={offset}&limit=1"
        return call(client, url).json["items"][0]["id"]
    assert [page("songs", i) for i in range(2)] == ["a", "b"]
    assert [page("albums", i) for i in range(2)] == ["otro", "al"]


def test_paginacion_estable_y_total_sin_materializar_toda_la_biblioteca(client, db):
    view = login(client)
    def page(options):
        return call(client, "/api/web/catalogo?mk=" + view + "&limit=1&" + options).json
    for order in ("newest", "byYear", "frequent", "recent", "alphabeticalByArtist", "alphabeticalByName"):
        first = page("sort=" + order)
        second = page("sort=" + order + "&offset=1&meta=0")
        assert first["total"] == second["total"] == 2
        assert {first["items"][0]["id"], second["items"][0]["id"]} == {"a", "b"}
        assert first["genres"] == ["pop", "rock"] and first["years"] == [2022, 0]
        assert "genres" not in second and "years" not in second
    album = page("kind=albums&sort=frequent")
    assert album["total"] == 1 and album["items"][0]["plays"] == 5
    assert page("kind=albums&offset=1")["items"] == []
    assert page("offset=100")["total"] == 2
    assert page("rule=recent")["total"] == 1
    assert page("year=sin-anio")["total"] == 0
    assert page("year=" + "9"*40)["total"] == 0
    assert page("quality=compressed")["items"][0]["id"] == "b"


def test_coherencia_genero_del_tema_entre_cifras_sesion_y_catalogo(client, db):
    view = login(client)
    with sqlite3.connect(web.ESCUCHAS) as con:
        con.execute("UPDATE media_file SET genre = '  Electrónica ' WHERE id='a'")
    stats = call(client, "/api/web/estadisticas?mk=" + view).json
    assert sorted(stats["genres"]) == [["electronica",1], ["rock",1]]
    for target in ("catalogo", "sesion"):
        data = call(client, f"/api/web/{target}?mk={view}&genre=Electronica").json
        assert [x["id"] for x in data["items"]] == ["a"]
        assert data["items"][0]["genre"] == "electronica"


def test_catalogo_y_sesion_admiten_varios_generos(client, db):
    view = login(client)
    for target in ("catalogo", "sesion"):
        def ids(query):
            return {x["id"] for x in call(client, f"/api/web/{target}?mk={view}&{query}").json["items"]}
        assert ids("genre=rock") == {"a"}
        assert ids("genre=Rock&genre=pop&genre=rock") == {"a", "b"}
        assert ids("genre=pop&genre=inventado") == {"b"}
        assert ids("genre=") == {"a", "b"}
    meta = call(client, f"/api/web/catalogo?mk={view}&limit=1").json
    assert meta["genreCounts"] == {"pop": 1, "rock": 1}


def test_sesion_para_la_app_con_credenciales_subsonic(client, db, monkeypatch):
    auth = "u=otro&t=abc&s=def"
    meta = client.get("/api/sesion/generos?" + auth)
    assert meta.json == {"genres": ["pop", "rock"], "genreCounts": {"pop": 1, "rock": 1}}
    assert "no-store" in meta.headers["Cache-Control"]
    got = client.get(f"/api/sesion?{auth}&minutes=15&genre=rock&genre=pop").json
    assert {s["id"] for s in got["items"]} == {"a", "b"} and got["seconds"] == 400
    assert [s["id"] for s in client.get(f"/api/sesion?{auth}&genre=rock").json["items"]] == ["a"]
    # Cada cuenta ve solo su biblioteca.
    assert [s["id"] for s in client.get("/api/sesion?u=privado&t=abc&s=def").json["items"]] == ["c"]
    assert client.get("/api/sesion/estadisticas?" + auth).status_code == 404
    monkeypatch.setattr(web, "ping_navidrome", lambda auth: False)
    for path in ("/api/sesion", "/api/sesion/generos"):
        assert client.get(path).status_code == 401
        assert client.get(path + "?" + auth).status_code == 401


def test_sesion_reparte_el_tiempo_entre_generos():
    def song(genre, i, plays=1):
        return dict(id=f"{genre}{i}", title=f"T{i}", artist=f"{genre} {i % 9}", duration=200,
                    plays=plays, starred=False, bpm=0, genre=genre)

    def session(query, songs):
        with web.app.test_request_context("/?" + query):
            items = web.catalogo.mix(list(songs), set())["items"]
        assert len({s["id"] for s in items}) == len(items)
        return [s["genre"] for s in items]

    library = [song("rap", i) for i in range(700)] + [song("rock", i) for i in range(60)]
    both = "minutes=60&genre=rap&genre=rock"
    # Ni el tamaño, ni el ambiente, ni el descubrimiento dejan fuera a un género.
    for extra in ("", "&mood=calma", "&discovery=100", "&discovery=0"):
        got = session(both + extra, library)
        assert len(got) == 18 and got.count("rap") == got.count("rock") == 9
    fresh = [song("rap", i, 0) for i in range(700)] + [song("rock", i) for i in range(60)]
    assert session(both + "&discovery=100", fresh).count("rock") == 9
    # Al agotarse un género pequeño, el resto completa la duración.
    got = session(both, library[:700] + library[700:703])
    assert got.count("rock") == 3 and len(got) == 18


def test_mezcla_web_resuelta_en_una_peticion(client, db, monkeypatch):
    view = login(client)
    monkeypatch.setattr(web, "MIN_TEMAS_FAMILIA", 1)
    result = call(client, "/api/mixup?familia=Rock&mk=" + view)
    assert result.status_code == 200
    data = {t["id"]: t for t in result.json["temas"]}
    assert set(data) == {"a", "b"}
    assert data["a"]["coverArt"] == "al-al"
    assert data["a"]["duration"] == 180
    assert data["a"]["starred"] and not data["b"]["starred"]
    assert web.catalogo.ordered_tracks(web.NAVIDROME, "otro", web.filtro_bibliotecas, ["c", "d"]) == []


def test_sesion_y_estadisticas(client, db, monkeypatch):
    view = login(client)
    mix = call(client, f"/api/web/sesion?mk={view}&minutes=15&discovery=100").json
    assert [s["id"] for s in mix["items"]] == ["b", "a"]
    assert mix["seconds"] == 400
    monkeypatch.setattr(web, "gustos", lambda user: {"a":dict(gusto="dislike", titulo="Sol", artista="Ana")})
    assert call(client, f"/api/web/sesion?mk={view}").json["seconds"] == 220
    stats = call(client, f"/api/web/estadisticas?mk={view}").json
    assert (stats["minutes"], stats["plays"], stats["matched"]) == (3, 2, 1)
    assert stats["artists"] == [["Ana",2]]
    assert stats["genres"] == [["rock",2]]


def test_fiesta_aislada_y_votos(client):
    view = login(client)
    host = "/api/web/fiesta?mk=" + view
    key = call(client, host, "POST", json={"action":"start"}).json["room"]
    guest = web.app.test_client()
    other = web.app.test_client()
    def vote(c, action, **opts):
        return call(c, "/fiesta/votar", "POST", json=dict(room=key, action=action, **opts))
    assert call(guest, host, "POST", json={"action":"read"}).status_code == 401
    assert vote(guest, "close").status_code == 400
    assert vote(guest, "propose", text="Sol").status_code == 428
    assert vote(guest, "read").status_code == 200
    assert vote(guest, "propose", text=" ").status_code == 400
    assert vote(guest, "vote", id="no existe", yes=True).status_code == 404
    assert not fiesta.ROOMS[key]["guests"]
    song = vote(guest, "propose", text="Sol").json["items"][0]
    assert set(song) == {"text","votes","id","mine"}
    assert vote(guest, "propose", text="Segundo").status_code == 429
    assert vote(other,"vote",id=song["id"],yes=True).status_code == 428
    assert vote(other,"read").status_code == 200
    for _ in range(2):
        assert vote(other,"vote",id=song["id"],yes=True).json["items"][0]["votes"] == 2
    assert vote(other,"vote",id=song["id"],yes=False).json["items"][0]["votes"] == 1
    assert call(client, host, "POST", json=dict(action="remove",room=key,id=song["id"])).json["items"] == []
    assert call(client, host, "POST", json=dict(action="close",room=key)).status_code == 200
    assert vote(guest, "read").status_code == 410
    new = call(client, host, "POST", json={"action":"start"}).json["room"]
    assert new != key
    assert call(client, host, "POST", json=dict(action="close",room=key)).status_code == 409
    assert call(client, host, "POST", json=dict(action="read")).json["room"] == new


def test_fiesta_limita_altas_y_propuestas_por_direccion(client, monkeypatch):
    view = login(client)
    key = call(client, "/api/web/fiesta?mk=" + view, "POST", json={"action": "start"}).json["room"]
    monkeypatch.setattr(fiesta, "GUESTS_PER_ADDRESS", 2)
    monkeypatch.setattr(fiesta, "SONGS_PER_ADDRESS", 1)

    def propose(c, text, ip="192.0.2.1"):
        assert call(c, "/fiesta/votar", "POST", headers={**H, "X-Real-IP": ip},
                    json=dict(room=key, action="read")).status_code == 200
        return call(c, "/fiesta/votar", "POST", headers={**H, "X-Real-IP": ip},
                    json=dict(room=key, action="propose", text=text))

    guest = web.app.test_client()
    assert propose(guest, "🎶").status_code == 400
    assert propose(guest, "Sol").status_code == 200
    again = propose(guest, "Sol")
    assert again.json["items"][0]["votes"] == 1
    assert f"Max-Age={fiesta.HOURS * 3600}" in again.headers["Set-Cookie"]
    assert propose(web.app.test_client(), "Noche").status_code == 429
    assert propose(web.app.test_client(), "Sol").json["items"][0]["votes"] == 2
    assert propose(web.app.test_client(), "Sol").status_code == 429
    assert propose(web.app.test_client(), "Noche", "192.0.2.2").status_code == 200
    assert len(fiesta.ROOMS[key]["guests"]) == 3


def test_vinculo_publico_anonimo_sin_importar(client, monkeypatch):
    path = "/api/web/vinculo"
    assert call(client, path, "POST", json={}).status_code == 401
    path += "?mk=" + login(client)
    monkeypatch.setattr(web, "encolar", lambda *_: pytest.fail("no descargar"))
    monkeypatch.setattr(web, "spotify_lista", lambda key: ("Mix", [{"titulo":"Sol","artista":"Luz"}], ""))
    url = "https://open.spotify.com/playlist/" + "A"*22
    r = call(client,path,"POST",json={"url":url+"?si=privado"})
    assert r.status_code == 200 and r.json["url"] == url
    assert r.json["temas"] == [{"titulo":"Sol","artista":"Luz"}]
    for bad in [None, [], "https://invalid.example", url.replace("playlist","album")]:
        assert call(client,path,"POST",json={"url":bad}).status_code == 400


def test_salud_limitada_a_cuenta(client, db):
    path = "/api/web/salud"
    assert call(client,path).status_code == 401
    url = path + "?mk=" + login(client)
    assert call(client,url).json == dict(total=2, lossless=1, low=1, incomplete=0, duplicates=[])
    with sqlite3.connect(web.ESCUCHAS) as con:
        con.execute("INSERT INTO media_file SELECT 'z',title,artist,artist_id,album,album_id,duration,year,genre,suffix,bit_rate,bpm,created_at,album_artist,library_id,missing FROM media_file WHERE id='a'")
    assert call(client,url).json["duplicates"] == [["Ana","Sol",2]]


def test_guardar_cola_larga_por_formulario(client, monkeypatch):
    path = "/api/web/playlist/guardar"
    ids = ["track-"+str(i%500) for i in range(600)]
    data = dict(name=" Mi lista ", ids=ids)
    assert call(client,path,"POST",json=data).status_code == 401
    url = path + "?mk=" + login(client)
    post = Mock()
    monkeypatch.setattr(web.requests,"post",post)
    for bad in [None, {}, dict(name=" ",ids=ids), dict(name="A",ids=[""]), dict(name="A",ids=["a"]*5001)]:
        assert call(client,url,"POST",json=bad).status_code == 400
    post.assert_not_called()
    post.return_value.json.return_value = {"subsonic-response":{"status":"ok"}}
    assert call(client,url,"POST",json=data).json == {"ok":True}
    post.assert_called_once()
    assert post.call_args.args[0].endswith("/rest/createPlaylist.view")
    form = post.call_args.kwargs["data"]
    assert form["name"] == "Mi lista" and form["songId"] == ids and form["u"] == "otro"
    post.return_value.json.return_value = {"subsonic-response":{"status":"failed"}}
    assert call(client,url,"POST",json=data).status_code == 502
