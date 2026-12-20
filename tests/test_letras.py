import sys, json, os
sys.path.insert(0, os.environ.get("YTM_WEB_DIR", os.environ.get("YTM_DIR", str(__import__("pathlib").Path(__file__).resolve().parent.parent))))
import pytest
import letras
REAL_DE_YTMUSIC = letras.de_ytmusic
REAL_DE_YTMUSIC_VID = letras.de_ytmusic_vid


class R:
    def __init__(self, code=200, data=None):
        self.status_code, self._d, self.ok = code, data, code == 200
    def json(self):
        return self._d


@pytest.fixture(autouse=True)
def aislar(tmp_path, monkeypatch):
    monkeypatch.setattr(letras, "DB_CACHE", str(tmp_path / "c.db"))
    monkeypatch.setattr(letras, "NAVIDROME_DB", "file:/nonexistent.db?mode=ro")
    monkeypatch.setattr(letras, "de_ytmusic", lambda *a, **kw: None)
    monkeypatch.setattr(letras, "de_ytmusic_vid", lambda *a, **kw: None)
    monkeypatch.setattr(letras, "INDEX_TSV", str(tmp_path / "no-index.tsv"))


def test_parse_lrc():
    ls, s = letras.parse_lrc("[ar:x]\n[00:12.50]hola\n[01:02.5][00:01.00]dos\n")
    assert s and [l["t"] for l in ls] == [1000, 12500, 62500]
    assert ls[1]["texto"] == "hola"


def test_parse_plano():
    ls, s = letras.parse_lrc("a\nb")
    assert not s and ls[0]["t"] is None


def test_limpiar():
    assert letras.limpiar_titulo("Song (Official Video)") == "Song"
    assert letras.limpiar_titulo("Song - 2011 Remaster") == "Song"
    assert letras.limpiar_titulo("Song (feat. X)") == "Song"
    assert letras.limpiar_titulo("Song (Acoustic)") == "Song (Acoustic)"
    assert letras.limpiar_artista("A • B") == "A"


def test_validar():
    assert letras.validar({"id": "a" * 65})[1]
    assert letras.validar({"artista": "x"})[1]
    assert letras.validar({"artista": "x", "titulo": "y", "duracion": "abc"})[1]
    p, e = letras.validar({"artista": "x", "titulo": "y", "duracion": "200"})
    assert not e and p["duracion"] == 200.0


def test_lrclib_get_y_cache(monkeypatch):
    n = []
    def get(url, **kw):
        n.append(url)
        return R(200, {"syncedLyrics": "[00:01.00]hey\n[00:02.00]you", "duration": 200})
    monkeypatch.setattr(letras.requests, "get", get)
    p, _ = letras.validar({"artista": "A", "titulo": "T (Official Video)", "duracion": "200"})
    r = letras.buscar(p)
    assert r["fuente"] == "lrclib" and r["sincronizada"] and r["lineas"][0] == {"t": 1000, "texto": "hey"}
    assert r["plano"] == "hey\nyou"
    letras.buscar(p)
    assert len(n) == 1


def test_search_duracion(monkeypatch):
    def get(url, **kw):
        if url.endswith("/get"):
            return R(404, {})
        return R(200, [{"duration": 300, "plainLyrics": "mala"},
                       {"duration": 201, "plainLyrics": "buena"},
                       {"duration": 120, "syncedLyrics": "[00:01.00]x"}])
    monkeypatch.setattr(letras.requests, "get", get)
    r = letras.buscar(letras.validar({"artista": "A", "titulo": "T", "duracion": "200"})[0])
    assert r["plano"] == "buena" and not r["sincronizada"]


def test_ninguna_y_negativo_cacheado(monkeypatch):
    n = []
    def get(url, **kw):
        n.append(1)
        return R(404, [])
    monkeypatch.setattr(letras.requests, "get", get)
    p = letras.validar({"artista": "A", "titulo": "T"})[0]
    assert letras.buscar(p) == letras.vacio()
    k = len(n)
    letras.buscar(p)
    assert len(n) == k


def test_error_red_no_cachea(monkeypatch):
    def get(url, **kw):
        raise letras.requests.Timeout()
    monkeypatch.setattr(letras.requests, "get", get)
    p = letras.validar({"artista": "A", "titulo": "T"})[0]
    assert letras.buscar(p)["fuente"] == "ninguna"
    assert letras.cache_get("v2:t:a|t|0") is None


def test_navidrome_estructurado():
    blob = json.dumps([{"lang": "xxx", "line": [{"start": 2000, "value": "b"}, {"start": 1000, "value": "a"}]}])
    r = letras._de_estructurado(blob)
    assert r["fuente"] == "navidrome" and r["sincronizada"] and r["lineas"][0]["texto"] == "a"
    r = letras._de_estructurado(json.dumps([{"line": [{"value": "x"}]}]))
    assert not r["sincronizada"] and r["lineas"][0]["t"] is None


def test_endpoint(monkeypatch):
    import web
    monkeypatch.setattr(letras, "buscar", lambda p, a=None: letras.vacio())
    c = web.app.test_client()
    assert c.get("/api/letra").status_code == 400
    r = c.get("/api/letra?artista=a&titulo=b")
    assert r.status_code == 200 and r.json["fuente"] == "ninguna"


PLANA = letras._resultado("navidrome", [{"t": None, "texto": "plana"}], False)
SINC = letras._resultado("navidrome", [{"t": 1000, "texto": "sinc"}], True)
P = {"id": "", "artista": "A", "titulo": "T", "album": "", "duracion": 200.0}


def _lr(monkeypatch, sinc, calls):
    def f(*a):
        calls.append(1)
        return letras._resultado("lrclib", [{"t": 5, "texto": "x"}], True) if sinc else \
            letras._resultado("lrclib", [{"t": None, "texto": "x"}], False)
    monkeypatch.setattr(letras, "de_lrclib", f)


def test_navidrome_plana_lrclib_sincronizada(monkeypatch):
    c = []
    monkeypatch.setattr(letras, "de_navidrome_db", lambda *a: PLANA)
    _lr(monkeypatch, True, c)
    r = letras.buscar(dict(P))
    assert r["fuente"] == "lrclib" and r["sincronizada"] and c


def test_navidrome_plana_lrclib_plana_o_error(monkeypatch):
    c = []
    monkeypatch.setattr(letras, "de_navidrome_db", lambda *a: PLANA)
    _lr(monkeypatch, False, c)
    r = letras.buscar(dict(P))
    assert r["fuente"] == "navidrome" and not r["sincronizada"]
    def boom(*a):
        raise RuntimeError("x")
    monkeypatch.setattr(letras, "de_lrclib", boom)
    assert letras.buscar(dict(P, titulo="T2"))["fuente"] == "navidrome"


def test_navidrome_sincronizada_no_consulta_lrclib(monkeypatch):
    c = []
    monkeypatch.setattr(letras, "de_navidrome_db", lambda *a: SINC)
    _lr(monkeypatch, True, c)
    r = letras.buscar(dict(P))
    assert r["fuente"] == "navidrome" and not c


def test_lrclib_get_plano_busca_search_sincronizada(monkeypatch):
    def get(url, **kw):
        if url.endswith("/get"):
            return R(200, {"plainLyrics": "plana", "duration": 200})
        return R(200, [
            {"duration": 200, "plainLyrics": "plana 0s"},
            {"duration": 202, "syncedLyrics": "[00:01.00]sinc 2s"},
        ])
    monkeypatch.setattr(letras.requests, "get", get)
    r = letras.buscar(letras.validar({"artista": "A", "titulo": "T", "duracion": "200"})[0])
    assert r["fuente"] == "lrclib" and r["sincronizada"] and r["plano"] == "sinc 2s"


def test_lrclib_search_prefiere_sincronizada_sobre_plana_exacta(monkeypatch):
    def get(url, **kw):
        if url.endswith("/get"):
            return R(404, {})
        return R(200, [
            {"duration": 200, "plainLyrics": "plana exacta"},
            {"duration": 204, "syncedLyrics": "[00:01.00]sinc 4s"},
        ])
    monkeypatch.setattr(letras.requests, "get", get)
    r = letras.buscar(letras.validar({"artista": "A", "titulo": "T", "duracion": "200"})[0])
    assert r["sincronizada"] and r["plano"] == "sinc 4s"


def test_lrclib_fallback_titulo_base(monkeypatch):
    titulos_vistos = []
    def get(url, params=None, **kw):
        if url.endswith("/get"):
            return R(404, {})
        titulos_vistos.append((params or {}).get("track_name"))
        if (params or {}).get("track_name") == "Todo de mí":
            return R(200, [{"duration": 169, "syncedLyrics": "[00:03.00]Me he despertado"}])
        return R(200, [])
    monkeypatch.setattr(letras.requests, "get", get)
    r = letras.buscar(letras.validar({"artista": "Marta Santos", "titulo": "Todo de mí (Versión Pop)", "duracion": "167"})[0])
    assert "Todo de mí" in titulos_vistos
    assert r["sincronizada"] and r["plano"] == "Me he despertado"


def test_ytmusic_actualiza_navidrome_plana(monkeypatch):
    class FakeLine:
        def __init__(self, start_time, text):
            self.start_time, self.text = start_time, text
    class FakeYTM:
        def search(self, q, filter=None, limit=5):
            return [{"videoId": "vid123", "title": "Júlia", "artists": [{"name": "Lia Kali"}], "duration_seconds": 154}]
        def get_watch_playlist(self, videoId=None, limit=1):
            return {"lyrics": "browse123"}
        def get_lyrics(self, bid, timestamps=False):
            assert timestamps is True
            return {"hasTimestamps": True, "lyrics": [FakeLine(1200, "linea 1"), FakeLine(3400, "linea 2")]}
    monkeypatch.setattr(letras, "de_navidrome_db", lambda *a: PLANA)
    monkeypatch.setattr(letras, "de_lrclib", lambda *a: None)
    monkeypatch.setattr(letras, "de_ytmusic", REAL_DE_YTMUSIC)
    monkeypatch.setattr(letras, "de_ytmusic_vid", REAL_DE_YTMUSIC_VID)
    monkeypatch.setattr(letras, "_get_ytm_anon", lambda: FakeYTM())
    r = letras.buscar({"id": "", "artista": "Lia Kali", "titulo": "Júlia", "album": "", "duracion": 154.0})
    assert r["fuente"] == "ytmusic" and r["sincronizada"]
    assert r["lineas"] == [{"t": 1200, "texto": "linea 1"}, {"t": 3400, "texto": "linea 2"}]


def test_ytmusic_error_no_cachea_plana(monkeypatch):
    monkeypatch.setattr(letras, "de_navidrome_db", lambda *a: PLANA)
    monkeypatch.setattr(letras, "de_lrclib", lambda *a: None)
    def boom(*a):
        raise RuntimeError("ytm down")
    monkeypatch.setattr(letras, "de_ytmusic", boom)
    r = letras.buscar({"id": "", "artista": "A", "titulo": "T_err", "album": "", "duracion": 150.0})
    assert r["fuente"] == "navidrome" and not r["sincronizada"]
    assert letras.cache_get("v2:t:a|t err|30") is None


def test_lrclib_get_plano_conservado_si_search_falla(monkeypatch):
    def get(url, **kw):
        if url.endswith("/get"):
            return R(200, {"plainLyrics": "plana guardada", "duration": 200})
        raise letras.requests.Timeout()
    monkeypatch.setattr(letras.requests, "get", get)
    r = letras.buscar(letras.validar({"artista": "A", "titulo": "T_parcial", "duracion": "200"})[0])
    assert r["plano"] == "plana guardada" and not r["sincronizada"]
    assert letras.cache_get("v2:t:a|t parcial|40") is None


def test_norm_unicode():
    assert letras.norm("東京 (Tokyo)!") == "東京 tokyo"
    assert letras.norm("Пётр") == "петр"


# ---------------- cambios 2026-12-06 ----------------
import sqlite3
import unicodedata

VID = "abcDEF12345"
YT_SINC = letras._resultado("ytmusic", [{"t": 1000, "texto": "ytm"}], True)
YT_PLANA = letras._resultado("ytmusic", [{"t": None, "texto": "ytm plana"}], False)
PV = dict(P, vid=VID)


def test_validar_vid():
    assert letras.validar({"artista": "x", "titulo": "y", "vid": "corto"})[1] == "vid invalido"
    assert letras.validar({"artista": "x", "titulo": "y", "vid": "a" * 12})[1] == "vid invalido"
    p, e = letras.validar({"artista": "x", "titulo": "y", "vid": VID})
    assert not e and p["vid"] == VID
    assert letras.validar({"artista": "x", "titulo": "y"})[0]["vid"] == ""


def test_endpoint_pasa_vid(monkeypatch):
    import web
    vistos = []
    monkeypatch.setattr(letras, "buscar", lambda p, a=None: vistos.append(p) or letras.vacio())
    c = web.app.test_client()
    assert c.get("/api/letra?artista=a&titulo=b&vid=" + VID).status_code == 200
    assert vistos[0]["vid"] == VID
    assert c.get("/api/letra?artista=a&titulo=b&vid=mal").status_code == 400


def _mk_nav(tmp_path, monkeypatch, rel, id_="idx1"):
    db = tmp_path / "nav.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE media_file (id TEXT, path TEXT, artist TEXT, title TEXT, album TEXT, duration REAL, lyrics TEXT)")
    con.execute("INSERT INTO media_file VALUES (?,?,?,?,?,?,?)", (id_, rel, "A", "T", "", 200, None))
    con.commit(); con.close()
    monkeypatch.setattr(letras, "NAVIDROME_DB", f"file:{db}?mode=ro")
    monkeypatch.setattr(letras, "MUSIC_ROOT", "/musica")


def test_vid_por_id_nfc_ultima_gana(tmp_path, monkeypatch):
    rel = "Beyoncé/Álbum/Tema.opus"
    _mk_nav(tmp_path, monkeypatch, unicodedata.normalize("NFD", rel))
    idx = tmp_path / "idx.tsv"
    ruta = unicodedata.normalize("NFC", "/musica/" + rel)
    idx.write_text(f"OLDVID12345\t{ruta}\n{VID}\t{ruta}\nOTROVID1234\t/otra\n", encoding="utf-8")
    monkeypatch.setattr(letras, "INDEX_TSV", str(idx))
    assert letras.vid_por_id("idx1") == VID
    assert letras.vid_por_id("noexiste") is None
    assert letras.vid_por_id("") is None
    # cache por mtime: se recarga al cambiar el fichero
    import os as _os
    idx.write_text(f"NUEVOVID123\t{ruta}\n", encoding="utf-8")
    st = idx.stat(); _os.utime(idx, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    assert letras.vid_por_id("idx1") == "NUEVOVID123"


def test_de_ytmusic_vid_y_refactor(monkeypatch):
    class L:
        def __init__(s, t, x): s.start_time, s.text = t, x
    class Y:
        def search(self, *a, **k):
            return [{"videoId": VID, "title": "T", "artists": [{"name": "A"}], "duration_seconds": 200}]
        def get_watch_playlist(self, videoId=None, limit=1):
            assert videoId == VID
            return {"lyrics": "b"}
        def get_lyrics(self, b, timestamps=False):
            return {"hasTimestamps": True, "lyrics": [L(2000, "dos"), L(1000, "uno")]}
    monkeypatch.setattr(letras, "_get_ytm_anon", lambda: Y())
    monkeypatch.setattr(letras, "de_ytmusic_vid", REAL_DE_YTMUSIC_VID)
    r = letras.de_ytmusic_vid(VID)
    assert r["fuente"] == "ytmusic" and r["sincronizada"] and r["lineas"][0] == {"t": 1000, "texto": "uno"}
    assert REAL_DE_YTMUSIC("A", "T", 200) == r
    assert letras.de_ytmusic_vid("") is None


def _cadena(monkeypatch, vid=None, nav=None, ysearch=None, lr=None, log=None):
    log = log if log is not None else []
    def mk(nombre, val):
        def f(*a, **k):
            log.append(nombre)
            if isinstance(val, Exception):
                raise val
            return dict(val) if val else None
        return f
    monkeypatch.setattr(letras, "de_ytmusic_vid", mk("vid", vid))
    monkeypatch.setattr(letras, "de_navidrome_db", mk("nav", nav))
    monkeypatch.setattr(letras, "de_navidrome_http", mk("http", None))
    monkeypatch.setattr(letras, "de_ytmusic", mk("ysearch", ysearch))
    monkeypatch.setattr(letras, "de_lrclib", mk("lr", lr))
    return log


LR_SINC = letras._resultado("lrclib", [{"t": 5, "texto": "lr"}], True)
LR_PLANA = letras._resultado("lrclib", [{"t": None, "texto": "lr"}], False)
YS_SINC = letras._resultado("ytmusic", [{"t": 7, "texto": "ys"}], True)


def test_orden_vid_sincronizada_gana_y_corta(monkeypatch):
    log = _cadena(monkeypatch, vid=YT_SINC, nav=SINC)
    r = letras.buscar(dict(PV))
    assert r["fuente"] == "ytmusic" and r["sincronizada"] and log == ["vid"]
    assert letras.cache_get("v2:vid:" + VID)["sincronizada"]
    assert letras.cache_get("v2:t:a|t|40")["sincronizada"]


def test_orden_sincronizada_gana_a_plana(monkeypatch):
    log = _cadena(monkeypatch, vid=YT_PLANA, nav=PLANA, ysearch=None, lr=LR_SINC)
    r = letras.buscar(dict(PV))
    assert r["fuente"] == "lrclib" and r["sincronizada"] and log == ["vid", "nav", "ysearch", "lr"]


def test_orden_navidrome_sinc_antes_que_busqueda(monkeypatch):
    log = _cadena(monkeypatch, vid=None, nav=SINC, ysearch=YS_SINC, lr=LR_SINC)
    r = letras.buscar(dict(PV))
    assert r["fuente"] == "navidrome" and "ysearch" not in log and "lr" not in log


def test_orden_planas_prioridad(monkeypatch):
    _cadena(monkeypatch, vid=YT_PLANA, nav=PLANA, lr=LR_PLANA)
    assert letras.buscar(dict(PV))["fuente"] == "ytmusic"
    _cadena(monkeypatch, vid=None, nav=PLANA, ysearch=YT_PLANA, lr=LR_PLANA)
    assert letras.buscar(dict(P, titulo="T2"))["fuente"] == "navidrome"
    _cadena(monkeypatch, vid=None, nav=None, ysearch=YT_PLANA, lr=LR_PLANA)
    assert letras.buscar(dict(P, titulo="T3"))["fuente"] == "ytmusic"
    _cadena(monkeypatch, vid=None, nav=None, ysearch=None, lr=LR_PLANA)
    assert letras.buscar(dict(P, titulo="T4"))["fuente"] == "lrclib"


def test_vid_del_indice_si_no_viene(monkeypatch):
    monkeypatch.setattr(letras, "vid_por_id", lambda i: VID)
    log = _cadena(monkeypatch, vid=YT_SINC)
    r = letras.buscar(dict(P, id="abc"))
    assert r["fuente"] == "ytmusic" and log == ["vid"]
    assert letras.cache_get("v2:vid:" + VID)


def test_error_ytm_vid_no_cachea_plano_ni_negativo(monkeypatch):
    _cadena(monkeypatch, vid=RuntimeError("x"), nav=PLANA)
    r = letras.buscar(dict(PV, titulo="Te"))
    assert r["fuente"] == "navidrome" and not r["sincronizada"]
    assert letras.cache_get("v2:vid:" + VID) is None
    _cadena(monkeypatch, vid=RuntimeError("x"))
    assert letras.buscar(dict(PV, titulo="Tf"))["fuente"] == "ninguna"
    assert letras.cache_get("v2:vid:" + VID) is None
    assert letras.cache_get("v2:t:a|tf|40") is None


def test_cache_viejo_ignorado(monkeypatch):
    letras.cache_put("t:a|t|40", SINC)
    letras.cache_put("id:abc", SINC)
    _cadena(monkeypatch, lr=LR_SINC)
    assert letras.buscar(dict(P))["fuente"] == "lrclib"


def test_lrclib_search_exige_titulo_y_artista(monkeypatch):
    def get(url, **kw):
        if url.endswith("/get"):
            return R(404, {})
        return R(200, [
            {"duration": 200, "trackName": "Otra cancion", "artistName": "A", "syncedLyrics": "[00:01.00]mal titulo"},
            {"duration": 200, "trackName": "T", "artistName": "Zzz", "syncedLyrics": "[00:01.00]mal artista"},
            {"duration": 200, "trackName": "T", "artistName": "A feat. B", "syncedLyrics": "[00:01.00]bien"},
        ])
    monkeypatch.setattr(letras.requests, "get", get)
    r = letras.buscar(letras.validar({"artista": "A", "titulo": "T", "duracion": "200"})[0])
    assert r["plano"] == "bien"


def test_lrclib_search_base_y_get_incompatible(monkeypatch):
    def get(url, params=None, **kw):
        if url.endswith("/get"):
            return R(200, {"trackName": "Otra", "artistName": "A", "syncedLyrics": "[00:01.00]get mal"})
        if (params or {}).get("track_name") == "T":
            return R(200, [{"duration": 200, "trackName": "T", "artistName": "A", "plainLyrics": "base"}])
        return R(200, [{"duration": 200, "trackName": "T (Live)", "artistName": "A", "plainLyrics": "mal"}])
    monkeypatch.setattr(letras.requests, "get", get)
    r = letras.buscar(letras.validar({"artista": "A", "titulo": "T (Versión X)", "duracion": "200"})[0])
    assert r["plano"] == "base" and not r["sincronizada"]


def test_sanidad_sincronizada():
    f = letras.sincronizada_sana
    mk = lambda *ts: letras._resultado("x", [{"t": t, "texto": "l"} for t in ts], True)
    assert f(mk(1000, 200000), 200)
    assert f(mk(1000, 209000), 200)
    assert not f(mk(1000, 211000), 200)
    assert not f(mk(130000, 150000), 200)
    assert f(mk(130000, 999999999), None)
    assert f(PLANA, 200)


def test_sanidad_descarta_en_buscar(monkeypatch):
    mala = letras._resultado("lrclib", [{"t": 1000, "texto": "a"}, {"t": 900000, "texto": "b"}], True)
    _cadena(monkeypatch, nav=mala, lr=LR_PLANA)
    r = letras.buscar(dict(P))
    assert r["fuente"] == "lrclib" and not r["sincronizada"]
    # ytm-vid no pasa por la sanidad
    _cadena(monkeypatch, vid=dict(mala, fuente="ytmusic"))
    assert letras.buscar(dict(PV, titulo="Tz"))["fuente"] == "ytmusic"


def test_de_ytmusic_vid_cuerange_cae_a_plana(monkeypatch):
    class Y:
        def get_watch_playlist(self, videoId=None, limit=1):
            return {"lyrics": "b"}
        def get_lyrics(self, b, timestamps=False):
            if timestamps:
                raise KeyError("cueRange")
            return {"hasTimestamps": False, "lyrics": "uno\ndos"}
    monkeypatch.setattr(letras, "_get_ytm_anon", lambda: Y())
    monkeypatch.setattr(letras, "de_ytmusic_vid", REAL_DE_YTMUSIC_VID)
    r = letras.de_ytmusic_vid(VID)
    assert r["fuente"] == "ytmusic" and not r["sincronizada"] and r["plano"] == "uno\ndos"


def test_error_ytm_vid_sincronizada_otra_fuente_no_va_a_clave_vid(monkeypatch):
    _cadena(monkeypatch, vid=RuntimeError("x"), lr=LR_SINC)
    r = letras.buscar(dict(PV, titulo="Tg"))
    assert r["fuente"] == "lrclib" and r["sincronizada"]
    assert letras.cache_get("v2:vid:" + VID) is None      # se reintentara YTM por vid la proxima vez


def test_lrclib_compatible_titulo_base_del_item():
    it = {"trackName": "Tema - Remaster 2011", "artistName": "Ana"}
    assert letras._lrclib_compatible(it, ["Tema"], "Ana")
    assert not letras._lrclib_compatible({"trackName": "Otro", "artistName": "Ana"}, ["Tema"], "Ana")


def test_lrclib_compatible_titulo_vacio_no_cuadra():
    assert not letras._lrclib_compatible({"trackName": "(Live)", "artistName": "Ana"}, ["()"], "Ana")


# ---- ajuste de tiempos para ficheros bajados del videoclip ----
def _con_vid(monkeypatch, vid="TG1dBa_4Vbo"):
    monkeypatch.setattr(letras, "_buscar", lambda p, auth=None: (
        {"fuente": "navidrome", "sincronizada": True,
         "lineas": [{"t": 10260, "texto": "a"}, {"t": 20930, "texto": "b"}]}, vid))
    monkeypatch.setattr(letras, "ruta_por_id", lambda i: __file__)
    monkeypatch.setattr(letras, "vid_por_id", lambda i: vid)
    monkeypatch.setattr(letras, "meta_por_id", lambda i: ("Delaossa", "Mal Agüero", "", 227))


def _esperar_ajuste():
    import time as _t
    for _ in range(200):
        if letras._aj_hilo["t"] is None:
            return
        _t.sleep(0.01)


def test_ajuste_pendiente_y_luego_desplazada(monkeypatch):
    _con_vid(monkeypatch)
    monkeypatch.setattr(letras, "calcular_ajuste", lambda *a: {"estado": "ok", "ms": 5650, "ref": "l9DIEJB1Rjo"})
    p = {"id": "08d53xyOn4kgm79sU5S3Lm", "artista": "", "titulo": "", "album": "", "vid": "", "duracion": None}
    r1 = letras.buscar(p)
    assert r1["ajuste"] == "pendiente"
    assert [l["t"] for l in r1["lineas"]] == [10260, 20930]
    _esperar_ajuste()
    r2 = letras.buscar(p)
    assert "ajuste" not in r2 and r2["ajuste_ms"] == 5650
    assert [l["t"] for l in r2["lineas"]] == [15910, 26580]


def test_ajuste_no_toca_la_cache_de_la_letra(monkeypatch):
    res = {"fuente": "x", "sincronizada": True, "lineas": [{"t": 100, "texto": "a"}]}
    out = letras.ajustada(res, -500, None)
    assert out["lineas"][0]["t"] == 0 and res["lineas"][0]["t"] == 100


def test_ajuste_error_no_desplaza(monkeypatch):
    _con_vid(monkeypatch, vid="AAAAAAAAAAA")
    def falla(*a):
        raise RuntimeError("red")
    monkeypatch.setattr(letras, "calcular_ajuste", falla)
    p = {"id": "x1", "artista": "A", "titulo": "T", "album": "", "vid": "", "duracion": None}
    letras.buscar(p)
    _esperar_ajuste()
    r = letras.buscar(p)
    assert [l["t"] for l in r["lineas"]] == [10260, 20930] and r["ajuste"] == "error"


def test_sin_vid_no_hay_ajuste(monkeypatch):
    _con_vid(monkeypatch, vid="")
    monkeypatch.setattr(letras, "calcular_ajuste", lambda *a: pytest.fail("no debe calcular"))
    r = letras.buscar({"id": "x2", "artista": "A", "titulo": "T", "album": "", "vid": "", "duracion": None})
    assert "ajuste" not in r


def test_pista_oficial_filtra_por_tipo_titulo_y_artista():
    class YT:
        def search(self, q, filter=None, limit=None):
            return [
                {"videoType": "MUSIC_VIDEO_TYPE_OMV", "videoId": "omv", "title": "Mal Agüero", "artists": [{"name": "Delaossa"}]},
                {"videoType": "MUSIC_VIDEO_TYPE_ATV", "videoId": "otro", "title": "Mal de Amores", "artists": [{"name": "Delaossa"}]},
                {"videoType": "MUSIC_VIDEO_TYPE_ATV", "videoId": "bueno", "title": "Mal Agüero", "artists": [{"name": "Delaossa"}], "duration_seconds": 222},
            ]
    assert letras._pistas_oficiales(YT(), "Delaossa", "Mal Agüero", 227) == ["bueno"]


def test_pistas_oficiales_exacta_antes_que_en_directo():
    class YT:
        def search(self, q, filter=None, limit=None):
            return [
                {"videoType": "MUSIC_VIDEO_TYPE_ATV", "videoId": "directo", "title": "Mal Agüero (En Directo)", "artists": [{"name": "Delaossa"}]},
                {"videoType": "MUSIC_VIDEO_TYPE_ATV", "videoId": "disco", "title": "Mal Agüero", "artists": [{"name": "Delaossa"}]},
            ]
    assert letras._pistas_oficiales(YT(), "Delaossa", "Mal Agüero", None) == ["disco", "directo"]


def test_tipo_de_video_ausente_es_error_temporal(monkeypatch):
    class YT:
        def get_watch_playlist(self, videoId=None, limit=None):
            return {"tracks": []}
    monkeypatch.setattr(letras, "_get_ytm_anon", lambda: YT())
    with pytest.raises(RuntimeError):
        letras.calcular_ajuste("AAAAAAAAAAA", "/x.opus", "A", "T")


def test_vid_en_curso_no_se_vuelve_a_encolar(monkeypatch):
    import threading as _th
    soltar, llamadas = _th.Event(), []
    def lento(*a):
        llamadas.append(a)
        soltar.wait(2)
        return {"estado": "ok", "ms": 1000}
    monkeypatch.setattr(letras, "calcular_ajuste", lento)
    assert letras.ajuste("BBBBBBBBBBB", __file__, "A", "T") == (0, "pendiente")
    for _ in range(100):
        if llamadas:
            break
        _th.Event().wait(0.01)
    assert letras.ajuste("BBBBBBBBBBB", __file__, "A", "T") == (0, "pendiente")
    soltar.set()
    _esperar_ajuste()
    assert len(llamadas) == 1
    assert letras.ajuste("BBBBBBBBBBB", __file__, "A", "T") == (1000, None)


def test_vid_del_cliente_no_fija_el_ajuste(monkeypatch):
    _con_vid(monkeypatch, vid="")
    monkeypatch.setattr(letras, "calcular_ajuste", lambda *a: pytest.fail("no debe calcular"))
    r = letras.buscar({"id": "x3", "artista": "A", "titulo": "T", "album": "", "vid": "CCCCCCCCCCC", "duracion": None})
    assert "ajuste" not in r


def test_fichero_distinto_mismo_vid_otra_clave(monkeypatch, tmp_path):
    hechos = []
    monkeypatch.setattr(letras, "calcular_ajuste", lambda v, ruta, *a: hechos.append(ruta) or {"estado": "ok", "ms": 100})
    f1, f2 = tmp_path / "a.opus", tmp_path / "b.opus"
    f1.write_bytes(b"x" * 10); f2.write_bytes(b"x" * 20)
    letras.ajuste("DDDDDDDDDDD", str(f1), "A", "T"); _esperar_ajuste()
    letras.ajuste("DDDDDDDDDDD", str(f2), "A", "T"); _esperar_ajuste()
    assert hechos == [str(f1), str(f2)]


def test_candidato_que_no_baja_prueba_el_siguiente(monkeypatch):
    import videoclip
    class YT:
        def get_watch_playlist(self, videoId=None, limit=None):
            return {"tracks": [{"videoType": "MUSIC_VIDEO_TYPE_OMV"}]}
    monkeypatch.setattr(letras, "_get_ytm_anon", lambda: YT())
    monkeypatch.setattr(letras, "_pistas_oficiales", lambda *a: ["bloqueado", "bueno"])
    monkeypatch.setattr(videoclip, "pcm_de", lambda r: r)
    monkeypatch.setattr(videoclip, "envolvente", lambda x: [0.0] * 2000)
    def bajar(ytdlp, atv, d):
        if atv == "bloqueado":
            raise RuntimeError("no disponible en tu país")
        return atv
    monkeypatch.setattr(videoclip, "bajar_audio", bajar)
    monkeypatch.setattr(videoclip, "alinear", lambda a, b: {"estado": "ok", "desfase": 2.5})
    assert letras.calcular_ajuste("OOOOOOOOOOO", "/x.opus", "A", "T") == {"estado": "ok", "ms": 2500, "ref": "bueno"}


def test_ajuste_usa_metadatos_de_navidrome(monkeypatch):
    _con_vid(monkeypatch, vid="EEEEEEEEEEE")
    pedidos = []
    monkeypatch.setattr(letras, "calcular_ajuste", lambda v, r, a, t: pedidos.append((a, t)) or {"estado": "ok", "ms": 0})
    letras.buscar({"id": "x4", "artista": "Otro", "titulo": "Mal", "album": "", "vid": "", "duracion": None})
    _esperar_ajuste()
    assert pedidos == [("Delaossa", "Mal Agüero")]


def test_candidato_caido_y_otro_que_no_alinea_es_error_temporal(monkeypatch):
    import videoclip
    class YT:
        def get_watch_playlist(self, videoId=None, limit=None):
            return {"tracks": [{"videoType": "MUSIC_VIDEO_TYPE_OMV"}]}
    monkeypatch.setattr(letras, "_get_ytm_anon", lambda: YT())
    monkeypatch.setattr(letras, "_pistas_oficiales", lambda *a: ["caido", "directo"])
    monkeypatch.setattr(videoclip, "pcm_de", lambda r: r)
    monkeypatch.setattr(videoclip, "envolvente", lambda x: [0.0] * 2000)
    def bajar(ytdlp, atv, d):
        if atv == "caido":
            raise RuntimeError("HTTP 403")
        return atv
    monkeypatch.setattr(videoclip, "bajar_audio", bajar)
    monkeypatch.setattr(videoclip, "alinear", lambda a, b: {"estado": "no_coincide"})
    with pytest.raises(RuntimeError):
        letras.calcular_ajuste("OOOOOOOOOOO", "/x.opus", "A", "T")


def test_fuente_manual_sin_cache_compartida(monkeypatch):
    for source in ("otra", "lrclib", "ytmusic"):
        assert letras.validar({"id":"uno", "fuente":source})[1]
    params, error = letras.validar({"id":"uno", "fuente":"navidrome"})
    assert not error
    monkeypatch.setattr(letras, "_buscar", lambda *_: pytest.fail("no usar caché automática"))
    monkeypatch.setattr(letras, "vid_por_id", lambda _: "")
    monkeypatch.setattr(letras, "de_navidrome_http", lambda i,a,t,auth: {"fuente":"navidrome"} if auth else None)
    assert letras.buscar(params, {"u":"demo"})["fuente"] == "navidrome"
    assert not letras.buscar(params, {})["lineas"]
