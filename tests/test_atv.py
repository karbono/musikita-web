"""Pista del disco (ATV) en vez del videoclip: resolucion, bajar, red de seguridad de letras,
modo `ytm-import atv` y que la letra ya desplazada no se desplace dos veces en la web."""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, os.environ.get("YTM_DIR", str(__import__("pathlib").Path(__file__).resolve().parent.parent)))
import letras  # noqa: E402
import videoclip  # noqa: E402

_l = importlib.machinery.SourceFileLoader("ytm_import_atv", os.environ.get("YTM_IMPORT_BIN", str(__import__("pathlib").Path(__file__).resolve().parent.parent / "bin" / "ytm-import")))
_s = importlib.util.spec_from_loader("ytm_import_atv", _l)
yi = importlib.util.module_from_spec(_s)
_l.exec_module(yi)

ATV, OMV = "MUSIC_VIDEO_TYPE_ATV", "MUSIC_VIDEO_TYPE_OMV"
VID_OMV, VID_ATV = "TG1dBa_4Vbo", "l9DIEJB1Rjo"


class API:
    """YTMusic falso: `wp` es la pista de get_watch_playlist, `busqueda` lo que devuelve search."""
    def __init__(self, wp=None, busqueda=None, error=None):
        self.wp, self.busqueda, self.error, self.llamadas = wp, busqueda or [], error, []

    def get_watch_playlist(self, videoId=None, limit=None):
        self.llamadas.append(("wp", videoId))
        if self.error:
            raise self.error
        return {"tracks": [self.wp] if self.wp else []}

    def search(self, q, filter=None, limit=None):
        self.llamadas.append(("search", q))
        if self.error:
            raise self.error
        return self.busqueda


def omv(**kw):
    d = {"videoId": VID_OMV, "title": "Mal Agüero", "videoType": OMV, "length": "3:47",
         "artists": [{"name": "Delaossa"}], "counterpart": None}
    d.update(kw)
    return d


def atv(**kw):
    d = {"videoId": VID_ATV, "title": "Mal Agüero", "videoType": ATV, "duration_seconds": 222,
         "artists": [{"name": "Delaossa"}], "album": {"name": "Mal Agüero", "id": "x"}}
    d.update(kw)
    return d


@pytest.fixture(autouse=True)
def aislar(tmp_path, monkeypatch):
    monkeypatch.setattr(yi, "ATV_CACHE", tmp_path / "atv-cache.json")
    monkeypatch.setattr(yi, "STATE", tmp_path)          # atv-hecho/pendiente: nunca el estado real
    monkeypatch.setattr(yi, "ATV_LOG", tmp_path / "atv.log")
    monkeypatch.setattr(yi, "VIDEOCLIPS_JSON", tmp_path / "videoclips.json")
    monkeypatch.setattr(yi, "_ATV_MEM", None)
    monkeypatch.setattr(yi, "ATV_LLAMADAS", 0)
    monkeypatch.setattr(letras, "DB_CACHE", str(tmp_path / "c.db"))
    monkeypatch.setattr(letras, "NAVIDROME_DB", "file:/nonexistent.db?mode=ro")
    monkeypatch.setattr(letras, "INDEX_TSV", str(tmp_path / "no-index.tsv"))


# ---------------------------------------------------------------- resolver_atv
def test_atv_directo_no_consulta_nada():
    api = API()
    assert yi.resolver_atv(api, {"id": VID_ATV, "tipo": ATV}) is None
    assert api.llamadas == []


def test_atv_segun_la_api_no_hace_falta_otro():
    api = API(wp=atv())
    assert yi.resolver_atv(api, {"id": VID_ATV}) is None
    assert api.llamadas == [("wp", VID_ATV)]


def test_omv_con_counterpart():
    api = API(wp=omv(counterpart=atv()))
    r = yi.resolver_atv(api, {"id": VID_OMV, "tipo": OMV})
    assert r["id"] == VID_ATV and r["titulo"] == "Mal Agüero" and r["album"] == "Mal Agüero"
    assert [c[0] for c in api.llamadas] == ["wp"]      # sin busqueda


def test_omv_sin_counterpart_busqueda_valida():
    # ruido de videoclip en el titulo y el ATV dura 5 s menos (intro): vale
    api = API(wp=omv(title="Delaossa - Mal Agüero (Videoclip Oficial)"),
              busqueda=[atv(videoId="otro", title="Mal de Amores"), atv()])
    r = yi.resolver_atv(api, {"id": VID_OMV})
    assert r["id"] == VID_ATV and r["duracion"] == 222


@pytest.mark.parametrize("cand", [
    atv(title="Mal Agüero (En Directo)"),                 # otra version
    atv(title="Mal de Amores"),                           # otro tema
    atv(artists=[{"name": "Otro Artista"}]),              # otro artista
    atv(duration_seconds=300),                            # dura mas que el videoclip
    atv(duration_seconds=100),                            # dura muchisimo menos
    atv(videoType=OMV),                                   # no es la pista del disco
])
def test_busqueda_no_valida_se_queda_el_original(cand):
    api = API(wp=omv(), busqueda=[cand])
    assert yi.resolver_atv(api, {"id": VID_OMV}) is None
    assert yi._atv_cache()[VID_OMV]["tipo"] == OMV      # se recuerda que no hay (14 dias)


def test_sin_duracion_conocida_no_se_acepta_por_busqueda():
    api = API(wp=omv(length=None), busqueda=[atv(duration_seconds=None)])
    assert yi.resolver_atv(api, {"id": VID_OMV}) is None


def test_candidato_sin_duracion_no_gana_a_uno_comprobado():
    api = API(wp=omv(), busqueda=[atv(videoId="SINDURACION", duration_seconds=None), atv()])
    assert yi.resolver_atv(api, {"id": VID_OMV})["id"] == VID_ATV


def test_titulo_en_directo_del_videoclip_no_se_confunde_con_el_del_disco():
    api = API(wp=omv(title="Mal Agüero (Live Video)"), busqueda=[atv()])
    assert yi.resolver_atv(api, {"id": VID_OMV}) is None


def test_sin_red_baja_el_original_y_no_cachea():
    api = API(error=ConnectionError("sin red"))
    assert yi.resolver_atv(api, {"id": VID_OMV}) is None
    assert yi.resolver_atv(None, {"id": VID_OMV}) is None
    assert VID_OMV not in yi._atv_cache() and not yi.ATV_CACHE.exists()


def test_cache_en_disco_evita_repetir_llamadas(monkeypatch):
    api = API(wp=omv(counterpart=atv()))
    assert yi.resolver_atv(api, {"id": VID_OMV})["id"] == VID_ATV
    monkeypatch.setattr(yi, "_ATV_MEM", None)           # otro proceso: lee el fichero
    api2 = API(error=ConnectionError("sin red"))
    assert yi.resolver_atv(api2, {"id": VID_OMV})["id"] == VID_ATV
    assert api2.llamadas == []


def test_cache_caducada_se_vuelve_a_preguntar(monkeypatch):
    api = API(wp=omv(), busqueda=[])
    yi.resolver_atv(api, {"id": VID_OMV})
    yi._atv_cache()[VID_OMV]["ts"] -= yi.ATV_TTL_NO + 10
    api2 = API(wp=omv(), busqueda=[atv()])
    assert yi.resolver_atv(api2, {"id": VID_OMV})["id"] == VID_ATV


# ---------------------------------------------------------------- bajar
@pytest.fixture
def bajando(tmp_path, monkeypatch):
    musica = tmp_path / "biblioteca"
    monkeypatch.setattr(yi, "MUSIC", musica)
    monkeypatch.setattr(yi, "INDEX", tmp_path / "index.tsv")
    monkeypatch.setattr(yi, "STAGING", tmp_path / "staging")
    (tmp_path / "staging").mkdir()
    yi.INDEX.touch()
    descargados = []

    def descargar(vid):
        descargados.append(vid)
        if vid in fallan:
            return None, "403"
        f = yi.STAGING / f"{vid}.opus"
        f.write_bytes(b"x")
        return f, ""
    fallan = set()
    monkeypatch.setattr(yi, "_descargar", descargar)
    for nombre in ("etiquetar", "poner_volumen", "poner_letra", "apuntar_gemelo"):
        monkeypatch.setattr(yi, nombre, lambda *a, **k: None)
    monkeypatch.setattr(yi, "gemelo", lambda t: None)
    monkeypatch.setattr(yi, "completar_album", lambda api, t: t)
    redes = []
    monkeypatch.setattr(yi, "_red_seguridad_letra", lambda tmp, t: redes.append(t["id"]))
    return type("B", (), {"descargados": descargados, "fallan": fallan, "redes": redes, "tmp": tmp_path})


def _indice():
    return [l.split("\t")[0] for l in yi.INDEX.read_text().splitlines()]


def test_bajar_videoclip_baja_la_pista_del_disco(bajando):
    api = API(wp=omv(counterpart=atv()))
    mapa = {}
    t = {"id": VID_OMV, "tipo": OMV, "titulo": "Delaossa - Mal Agüero (Videoclip)", "artistas": ["Delaossa"],
         "artista": "Delaossa", "albumartista": "Delaossa", "album": "", "pista": None, "anio": ""}
    final = yi.bajar(t, mapa, api)
    assert bajando.descargados == [VID_ATV]
    assert final.name == "Mal Agüero.opus" and final.parent.name == "Mal Agüero"   # titulo y disco de la pista del disco
    assert _indice() == [VID_OMV, VID_ATV]               # el ultimo, el ATV: es el que lee letras
    assert mapa[VID_OMV] == mapa[VID_ATV] == str(final)
    assert bajando.redes == []                           # ya es la del disco: nada que ajustar


def test_bajar_si_la_pista_del_disco_ya_esta_no_baja_nada(bajando):
    f = bajando.tmp / "biblioteca" / "x.opus"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"x")
    mapa = {VID_ATV: str(f)}
    api = API(wp=omv(counterpart=atv()))
    assert yi.bajar({"id": VID_OMV, "tipo": OMV, "titulo": "t"}, mapa, api) == f
    assert bajando.descargados == [] and _indice() == [VID_OMV, VID_ATV]


def test_bajar_atv_que_no_baja_cae_al_videoclip(bajando):
    bajando.fallan.add(VID_ATV)
    api = API(wp=omv(counterpart=atv()))
    final = yi.bajar({"id": VID_OMV, "tipo": OMV, "titulo": "Mal Agüero", "artistas": ["Delaossa"],
                      "artista": "Delaossa", "albumartista": "Delaossa", "album": "Mal Agüero", "pista": None}, {}, api)
    assert bajando.descargados == [VID_ATV, VID_OMV] and final is not None
    assert _indice() == [VID_OMV]
    assert bajando.redes == [VID_OMV]                    # videoclip sin pista del disco: red de seguridad


def test_bajar_sin_api_es_como_siempre(bajando):
    final = yi.bajar({"id": VID_OMV, "titulo": "Mal Agüero", "artista": "Delaossa", "artistas": ["Delaossa"],
                      "albumartista": "Delaossa", "album": "X"}, {}, None)
    assert bajando.descargados == [VID_OMV] and _indice() == [VID_OMV] and final.exists()


def test_bajar_atv_normal_no_hace_llamadas(bajando):
    api = API()
    yi.bajar({"id": VID_ATV, "tipo": ATV, "titulo": "Mal Agüero", "artista": "Delaossa", "artistas": ["Delaossa"],
              "albumartista": "Delaossa", "album": "X"}, {}, api)
    assert api.llamadas == [] and bajando.descargados == [VID_ATV]


def test_bajar_omv_sin_atv_con_red_de_seguridad(bajando):
    api = API(wp=omv(), busqueda=[])
    yi.bajar({"id": VID_OMV, "tipo": OMV, "titulo": "Mal Agüero", "artista": "Delaossa", "artistas": ["Delaossa"],
              "albumartista": "Delaossa", "album": "X"}, {}, api)
    assert bajando.descargados == [VID_OMV] and bajando.redes == [VID_OMV]


# ---------------------------------------------------------------- letra desplazada + marca
def _audio(tmp_path, ext="opus"):
    if not shutil.which("ffmpeg"):
        pytest.skip("sin ffmpeg")
    f = tmp_path / f"a.{ext}"
    codec = {"opus": "libopus", "mp3": "libmp3lame", "m4a": "aac"}[ext]
    p = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=1", "-c:a", codec, str(f)],
                       capture_output=True)
    if p.returncode != 0:
        pytest.skip(f"sin codec {codec}")
    return f


def test_desplazar_lrc():
    t = "[00:01.50]a\n[01:02.5]b\n[00:00.10]c\nsin tiempo"
    assert letras.desplazar_lrc(t, 5650) == "[00:07.15]a\n[01:08.15]b\n[00:05.75]c\nsin tiempo"
    assert letras.desplazar_lrc("[00:01.00]a", -5000) == "[00:00.00]a"          # nunca negativo
    assert letras.desplazar_lrc("[00:01.00]a", 0) == "[00:01.00]a"


@pytest.mark.parametrize("ext", ["opus", "mp3", "m4a"])
def test_marca_ida_y_vuelta_y_se_invalida_si_cambia_la_letra(tmp_path, ext):
    f = _audio(tmp_path, ext)
    assert letras.marca_ajuste(f) == 0
    assert yi.escribir_letra(f, "[00:01.00]hola")
    assert letras.marca_ajuste(f) == 0
    assert letras.escribir_marca_ajuste(f, 5650)
    assert letras.marca_ajuste(f) == 5650
    assert yi.escribir_letra(f, "[00:01.00]otra letra")        # alguien reescribe la letra: la marca ya no vale
    assert letras.marca_ajuste(f) == 0


def test_red_de_seguridad_escribe_la_letra_desplazada_con_marca(tmp_path, monkeypatch):
    f = _audio(tmp_path)
    yi.escribir_letra(f, "[00:01.00]hola\n[00:03.00]adios")
    monkeypatch.setattr(letras, "calcular_ajuste", lambda *a: {"estado": "ok", "ms": 5650, "ref": VID_ATV})
    yi._red_seguridad_letra(f, {"id": VID_OMV, "artista": "Delaossa", "titulo": "Mal Agüero"})
    assert yi._leer_letra_actual(yi.mutagen.File(str(f))) == "[00:06.65]hola\n[00:08.65]adios"
    assert letras.marca_ajuste(f) == 5650


@pytest.mark.parametrize("resp", [
    {"estado": "ok", "ms": 0, "ref": None, "motivo": "sin pista oficial"},
    {"estado": "ok", "ms": 40},                                   # ruido de medida
    RuntimeError("sin red"),
])
def test_red_de_seguridad_sin_desfase_o_sin_red_no_toca_nada(tmp_path, monkeypatch, resp):
    f = _audio(tmp_path)
    yi.escribir_letra(f, "[00:01.00]hola")
    def calc(*a):
        if isinstance(resp, Exception):
            raise resp
        return resp
    monkeypatch.setattr(letras, "calcular_ajuste", calc)
    yi._red_seguridad_letra(f, {"id": VID_OMV, "artista": "A", "titulo": "T"})
    assert yi._leer_letra_actual(yi.mutagen.File(str(f))) == "[00:01.00]hola" and letras.marca_ajuste(f) == 0


def test_red_de_seguridad_letra_plana_se_ignora(tmp_path, monkeypatch):
    f = _audio(tmp_path)
    yi.escribir_letra(f, "hola\nadios")
    monkeypatch.setattr(letras, "calcular_ajuste", lambda *a: pytest.fail("no debe calcular"))
    yi._red_seguridad_letra(f, {"id": VID_OMV, "artista": "A", "titulo": "T"})


def _esperar_ajuste():
    for _ in range(300):
        if letras._aj_hilo["t"] is None:
            return
        time.sleep(0.01)


def _web(monkeypatch, ruta, fuente="navidrome", ms=5650):
    monkeypatch.setattr(letras, "_buscar", lambda p, auth=None: (
        {"fuente": fuente, "sincronizada": True,
         "lineas": [{"t": 10260, "texto": "a"}, {"t": 20930, "texto": "b"}]}, VID_OMV))
    monkeypatch.setattr(letras, "ruta_por_id", lambda i: str(ruta))
    monkeypatch.setattr(letras, "vid_por_id", lambda i: VID_OMV)
    monkeypatch.setattr(letras, "meta_por_id", lambda i: ("Delaossa", "Mal Agüero", "", 227))
    monkeypatch.setattr(letras, "calcular_ajuste", lambda *a: {"estado": "ok", "ms": ms, "ref": VID_ATV})
    return {"id": "id1", "artista": "", "titulo": "", "album": "", "vid": "", "duracion": None}


def _pedir(p):
    letras.buscar(p)
    _esperar_ajuste()
    return letras.buscar(p)


def test_web_no_desplaza_dos_veces_una_letra_incrustada_ya_desplazada(tmp_path, monkeypatch):
    f = _audio(tmp_path)
    yi.escribir_letra(f, "[00:10.26]a\n[00:20.93]b")
    letras.escribir_marca_ajuste(f, 5650)
    p = _web(monkeypatch, f)
    primera = letras.buscar(p)                    # mientras se calcula: sin tocar
    assert [l["t"] for l in primera["lineas"]] == [10260, 20930]
    r = _pedir(p)
    assert [l["t"] for l in r["lineas"]] == [10260, 20930] and "ajuste_ms" not in r


def test_web_si_el_ajuste_calculado_difiere_solo_corrige_la_diferencia(tmp_path, monkeypatch):
    f = _audio(tmp_path)
    yi.escribir_letra(f, "[00:10.26]a\n[00:20.93]b")
    letras.escribir_marca_ajuste(f, 5000)
    r = _pedir(_web(monkeypatch, f, ms=5650))
    assert r["ajuste_ms"] == 650 and [l["t"] for l in r["lineas"]] == [10910, 21580]


def test_web_desplaza_las_fuentes_que_no_son_la_incrustada_aunque_haya_marca(tmp_path, monkeypatch):
    f = _audio(tmp_path)
    yi.escribir_letra(f, "[00:01.00]hola")
    letras.escribir_marca_ajuste(f, 5650)
    r = _pedir(_web(monkeypatch, f, fuente="ytmusic"))
    assert r["ajuste_ms"] == 5650 and [l["t"] for l in r["lineas"]] == [15910, 26580]


def test_web_marca_vieja_de_una_letra_reescrita_no_cuenta(tmp_path, monkeypatch):
    f = _audio(tmp_path)
    yi.escribir_letra(f, "[00:01.00]hola")
    letras.escribir_marca_ajuste(f, 5650)
    yi.escribir_letra(f, "[00:01.00]letra nueva de YTM")
    r = _pedir(_web(monkeypatch, f))
    assert r["ajuste_ms"] == 5650


def test_web_sin_marca_como_siempre(tmp_path, monkeypatch):
    f = _audio(tmp_path)
    yi.escribir_letra(f, "[00:01.00]hola")
    r = _pedir(_web(monkeypatch, f))
    assert r["ajuste_ms"] == 5650


# ---------------------------------------------------------------- copiar_tags
def test_copiar_tags_deja_lo_propio_del_destino(tmp_path):
    a = tmp_path / "viejo"; a.mkdir(); b = tmp_path / "nuevo"; b.mkdir()
    f1, f2 = _audio(a), _audio(b)
    v = yi.mutagen.File(str(f1))
    v["title"], v["artist"], v["genre"] = "Mal Agüero", "Delaossa", "Rap"
    v["REPLAYGAIN_TRACK_GAIN"], v["LYRICS"] = "-3.00 dB", "[00:01.00]x"
    v.save()
    n = yi.mutagen.File(str(f2))
    n["title"] = "titulo del videoclip"
    n["REPLAYGAIN_TRACK_GAIN"] = "+9 dB"
    n.save()
    yi.copiar_tags(f1, f2)
    d = yi.mutagen.File(str(f2))
    assert d["title"] == ["Mal Agüero"] and d["genre"] == ["Rap"]
    assert d["REPLAYGAIN_TRACK_GAIN"] == ["+9 dB"] and "lyrics" not in {k.lower() for k in d.keys()}


# ---------------------------------------------------------------- Videoclips: cache cambiada desde fuera
def test_videoclips_relee_la_cache_si_otro_proceso_la_cambia(tmp_path):
    ruta = tmp_path / "videoclips.json"
    ruta.write_text(json.dumps({"id1": {"estado": "ok", "video": "V", "desfase": 1.5, "v": videoclip.VERSION,
                                        "cuando": time.time()}}))
    vc = videoclip.Videoclips(ruta, "yt-dlp", lambda: None, lambda i: None)
    assert vc.estado_de("id1")["video"] == "V"
    ruta.write_text("{}")                              # ytm-import atv descarta la entrada
    assert vc.estado_de("id1")["estado"] == "pendiente"
    for _ in range(300):
        if vc.hilo is None:
            break
        time.sleep(0.01)
    assert vc.estado_de("id1")["estado"] == "sin_video"


def test_videoclips_no_guarda_el_resultado_de_un_fichero_que_cambio_mientras_se_calculaba(tmp_path):
    ruta = tmp_path / "videoclips.json"
    audio = tmp_path / "t.opus"
    audio.write_bytes(b"viejo")
    vc = videoclip.Videoclips(ruta, "yt-dlp", lambda: None, lambda i: (str(audio), "A", "T"))

    def calcular(tema_id):
        audio.write_bytes(b"nuevo, mas largo")        # ytm-import cambia el fichero a mitad del calculo
        return {"estado": "ok", "video": "V", "desfase": 5.7}
    vc.calcular = calcular
    vc.cola = ["id1"]
    llamadas = []
    original = vc.calcular
    def una_vez(tema_id):
        llamadas.append(tema_id)
        return original(tema_id) if len(llamadas) == 1 else {"estado": "sin_video", "motivo": "x"}
    vc.calcular = una_vez
    vc._bucle()
    assert len(llamadas) == 2 and json.loads(ruta.read_text())["id1"]["estado"] == "sin_video"


def test_videoclips_guarda_con_candado_y_conserva_lo_que_escribio_otro_proceso(tmp_path):
    ruta = tmp_path / "videoclips.json"
    vc = videoclip.Videoclips(ruta, "yt-dlp", lambda: None, lambda i: None)
    vc.calcular = lambda t: {"estado": "ok", "video": "V", "desfase": 1.0}
    ruta.write_text(json.dumps({"otro": {"estado": "ok", "v": videoclip.VERSION}}))   # otro proceso escribio antes
    vc.cola = ["id1"]
    vc._bucle()
    d = json.loads(ruta.read_text())
    assert set(d) == {"otro", "id1"} and (tmp_path / "videoclips.json.lock").exists()


# ---------------------------------------------------------------- modo atv
@pytest.fixture
def modo(tmp_path, monkeypatch):
    musica = tmp_path / "biblioteca"
    (musica / "A" / "D").mkdir(parents=True)
    ficheros = {}
    for n in ("omv", "atv", "otro"):
        f = musica / "A" / "D" / f"{n}.opus"
        f.write_bytes(b"x")
        ficheros[n] = f
    idx = tmp_path / "index.tsv"
    idx.write_text(f"AAAAAAAAAAA\t{ficheros['atv']}\nBBBBBBBBBBB\t{ficheros['omv']}\nBBBBBBBBBBB\t{ficheros['omv']}\n"
                   f"CCCCCCCCCCC\t{ficheros['otro']}\nDDDDDDDDDDD\t/no/existe.opus\n")
    monkeypatch.setattr(yi, "INDEX", idx)
    monkeypatch.setattr(yi, "STATE", tmp_path)
    monkeypatch.setattr(yi, "ATV_LOG", tmp_path / "atv.log")
    monkeypatch.setattr(yi, "CUENTA", "")
    monkeypatch.setattr(time, "sleep", lambda s: None)
    tipos = {"AAAAAAAAAAA": ({"videoType": ATV, "videoId": "AAAAAAAAAAA"}, []),
             "BBBBBBBBBBB": (omv(videoId="BBBBBBBBBBB", counterpart=atv(videoId="ZZZZZZZZZZZ")), []),
             "CCCCCCCCCCC": (omv(videoId="CCCCCCCCCCC", title="Otro"), [])}

    class A(API):
        def get_watch_playlist(self, videoId=None, limit=None):
            self.wp = tipos[videoId][0]
            return super().get_watch_playlist(videoId=videoId)
    cambios = []
    monkeypatch.setattr(yi, "_reemplazar_por_atv", lambda ruta, a: cambios.append((ruta, a["id"])) or ("hecho", "ok"))
    limpiados = []
    monkeypatch.setattr(yi, "_quitar_de_videoclips", lambda rutas: limpiados.append(rutas) or len(rutas))
    return type("M", (), {"api": A(), "f": ficheros, "idx": idx, "cambios": cambios, "limpiados": limpiados, "tmp": tmp_path})


def test_modo_atv_informe_no_cambia_nada(modo):
    antes = modo.idx.read_text()
    assert yi.modo_atv(modo.api, aplicar=False) == 0
    log = (modo.tmp / "atv.log").read_text()
    assert "OMV_CON_ATV\tBBBBBBBBBBB" in log and "ZZZZZZZZZZZ" in log and "OMV_SIN_ATV\tCCCCCCCCCCC" in log
    assert "omv_con_atv: 1" in log and "omv_sin_atv: 1" in log and "atv: 1" in log
    assert modo.cambios == [] and modo.idx.read_text() == antes


def test_modo_atv_aplicar_apunta_la_pista_del_disco_la_ultima_y_es_reanudable(modo):
    yi.modo_atv(modo.api, aplicar=True)
    assert modo.cambios == [(str(modo.f["omv"]), "ZZZZZZZZZZZ")]
    lineas = modo.idx.read_text().splitlines()
    assert lineas[-1] == f"ZZZZZZZZZZZ\t{modo.f['omv']}"        # la ultima de esa ruta: la pista del disco
    assert modo.limpiados == [[str(modo.f["omv"])]]
    yi.modo_atv(modo.api, aplicar=True)                          # segunda pasada: ya hecho, no repite
    assert len(modo.cambios) == 1


def test_modo_atv_pendiente_no_se_da_por_hecho(modo, monkeypatch):
    monkeypatch.setattr(yi, "_reemplazar_por_atv", lambda ruta, a: ("extension", ".m4a -> .opus"))
    yi.modo_atv(modo.api, aplicar=True)
    assert "PENDIENTE(extension)" in (modo.tmp / "atv.log").read_text()
    assert not (modo.tmp / "atv-hecho.tsv").exists() and modo.limpiados == []


def test_modo_atv_solo_y_max(modo):
    yi.modo_atv(modo.api, aplicar=False, solo="omv.opus")
    assert "examinados: 1" in (modo.tmp / "atv.log").read_text()


# ---------------------------------------------------------------- revision: casos de borde
def test_bajar_registra_el_atv_bajado_y_modo_atv_no_lo_toma_por_videoclip(bajando, monkeypatch):
    monkeypatch.setattr(yi, "STATE", bajando.tmp)
    monkeypatch.setattr(yi, "CUENTA", "")
    monkeypatch.setattr(yi, "ATV_LOG", bajando.tmp / "atv.log")
    api = API(wp=omv(counterpart=atv()))
    final = yi.bajar({"id": VID_OMV, "tipo": OMV, "titulo": "Mal Agüero", "artista": "Delaossa",
                      "artistas": ["Delaossa"], "albumartista": "Delaossa", "album": "X"}, {}, api)
    assert (bajando.tmp / "atv-hecho.tsv").read_text().split("\t")[:2] == [str(final), VID_ATV]
    monkeypatch.setattr(yi, "_reemplazar_por_atv", lambda *a: pytest.fail("ya es la pista del disco"))
    monkeypatch.setattr(time, "sleep", lambda s: None)
    yi.modo_atv(api, aplicar=True)
    assert "examinados: 0" in (bajando.tmp / "atv.log").read_text()


def test_bajar_gemelo_no_atribuye_el_atv_al_fichero_ajeno(bajando, monkeypatch):
    ajeno = bajando.tmp / "ajeno.opus"
    ajeno.write_bytes(b"x")
    monkeypatch.setattr(yi, "gemelo", lambda t: ajeno)
    api = API(wp=omv(counterpart=atv()))
    yi.bajar({"id": VID_OMV, "tipo": OMV, "titulo": "Mal Agüero"}, {}, api)
    assert _indice() == [VID_OMV] and bajando.descargados == []


def test_con_ficha_atv_respeta_el_disco_pedido():
    t = {"id": VID_OMV, "titulo": "Mal Agüero (Videoclip)", "album": "El Disco", "anio": "2020", "pista": 3,
         "albumartista": "Delaossa", "artistas": ["Delaossa"], "artista": "Delaossa"}
    n = yi._con_ficha_atv(t, {"id": VID_ATV, "titulo": "Mal Agüero", "album": "Un Single", "anio": "2023",
                              "artistas": ["Delaossa"], "artista": "Delaossa", "duracion": 222})
    assert (n["album"], n["anio"], n["pista"], n["titulo"], n["id"]) == ("El Disco", "2020", 3, "Mal Agüero", VID_ATV)
    sin = yi._con_ficha_atv({"id": VID_OMV, "titulo": "x", "album": "", "artistas": ["Delaossa"]},
                            {"id": VID_ATV, "titulo": "Mal Agüero", "album": "Un Single", "anio": "2023",
                             "artistas": ["Delaossa"], "artista": "Delaossa"})
    assert (sin["album"], sin["anio"]) == ("Un Single", "2023")


def test_modo_atv_no_tapa_un_atv_que_ya_es_otro_fichero(modo):
    # la pista del disco ZZZ ya esta en la biblioteca como otro fichero: no se le apunta tambien a este
    with modo.idx.open("a") as fh:
        fh.write(f"ZZZZZZZZZZZ\t{modo.f['otro']}\n")
    yi.modo_atv(modo.api, aplicar=True, solo="omv.opus")
    assert modo.cambios == []
    assert "ya es el fichero" in (modo.tmp / "atv.log").read_text()


def test_modo_atv_pendiente_deterministico_no_se_reintenta(modo, monkeypatch):
    llamadas = []
    monkeypatch.setattr(yi, "_reemplazar_por_atv", lambda r, a: llamadas.append(r) or ("extension", ".m4a -> .opus"))
    yi.modo_atv(modo.api, aplicar=True)
    yi.modo_atv(modo.api, aplicar=True)
    assert len(llamadas) == 1 and "ya_pendientes: 1" in (modo.tmp / "atv.log").read_text()


def test_modo_atv_fallo_transitorio_si_se_reintenta(modo, monkeypatch):
    llamadas = []
    monkeypatch.setattr(yi, "_reemplazar_por_atv", lambda r, a: llamadas.append(r) or ("no_baja", "403"))
    yi.modo_atv(modo.api, aplicar=True)
    yi.modo_atv(modo.api, aplicar=True)
    assert len(llamadas) == 1                        # el candidato espera un dia (atv-espera.tsv)
    espera = modo.tmp / "atv-espera.tsv"
    assert espera.read_text().split("\t")[3] == "no_baja"
    espera.write_text(espera.read_text().replace(espera.read_text().split("\t")[2], str(int(time.time()) - 90000)))
    yi.modo_atv(modo.api, aplicar=True)
    assert len(llamadas) == 2                        # pasado el plazo se reintenta


def test_modo_atv_max_cuenta_intentos_y_las_tandas_avanzan(modo, monkeypatch):
    # tres videoclips y un ATV delante: --max 1 tiene que ir cambiando uno por pasada
    musica = modo.f["omv"].parent
    extra = {}
    with modo.idx.open("a") as fh:
        for n, vid in (("o2", "EEEEEEEEEEE"), ("o3", "FFFFFFFFFFF")):
            extra[n] = musica / f"{n}.opus"
            extra[n].write_bytes(b"x")
            fh.write(f"{vid}\t{extra[n]}\n")
    base = modo.api.get_watch_playlist
    def wp(videoId=None, limit=None):
        modo.api.wp = omv(videoId=videoId, counterpart=atv(videoId="Z" + videoId[1:]))
        return {"tracks": [modo.api.wp]}
    modo.api.get_watch_playlist = lambda videoId=None, limit=None: (
        base(videoId=videoId) if videoId in ("AAAAAAAAAAA", "BBBBBBBBBBB", "CCCCCCCCCCC") else wp(videoId))
    for _ in range(3):
        yi.modo_atv(modo.api, aplicar=True, maximo=1)
    assert len(modo.cambios) == 3 and len({c[0] for c in modo.cambios}) == 3


# ---------------------------------------------------------------- _reemplazar_por_atv con ficheros reales
@pytest.fixture
def reemplazo(tmp_path, monkeypatch):
    raiz = tmp_path / "musica"
    (raiz / "biblioteca" / "A" / "D").mkdir(parents=True)
    R = raiz / "biblioteca" / "A" / "D" / "t.opus"
    src = tmp_path / "src"; src.mkdir()
    shutil.copy(_audio(src), R)
    nuevo = tmp_path / "descargado.opus"          # audio DISTINTO del original (tono y duracion)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=880:d=2", "-c:a", "libopus", str(nuevo)],
                   check=True)
    monkeypatch.setattr(yi, "RAIZ_MUSICA", raiz)
    monkeypatch.setattr(yi, "ATV_BACKUP", raiz / ".bk")
    monkeypatch.setattr(yi, "ATV_MIN_LIBRE", 0)
    monkeypatch.setattr(yi, "ATV_MIN_LIBRE_BIB", 0)
    monkeypatch.setattr(yi, "STATE", tmp_path)
    monkeypatch.setattr(yi, "VIDEOCLIPS_JSON", tmp_path / "videoclips.json")
    destino = {"f": nuevo}
    def descargar(vid):
        f = tmp_path / f"{vid}.opus"
        shutil.copy(destino["f"], f)
        return f, ""
    monkeypatch.setattr(yi, "_descargar", descargar)
    monkeypatch.setattr(yi, "buscar_letra", lambda *a, **k: None)
    monkeypatch.setattr(videoclip, "pcm_de", lambda r: [])
    monkeypatch.setattr(videoclip, "envolvente", lambda x: [])
    monkeypatch.setattr(videoclip, "alinear", lambda a, b: {"estado": "ok", "desfase": 5.7})
    v = yi.mutagen.File(str(R))
    v["title"], v["artist"], v["genre"] = "Mal Agüero", "Delaossa", "Rap"
    v.save()
    yi.escribir_letra(R, "[00:01.00]vieja")
    return type("R", (), {"R": R, "raiz": raiz, "nuevo": nuevo})


def test_reemplazar_misma_ruta_con_backup_tags_y_letra(reemplazo):
    antes = reemplazo.R.read_bytes()
    estado, detalle = yi._reemplazar_por_atv(str(reemplazo.R), {"id": VID_ATV})
    assert estado == "hecho", detalle
    copia = reemplazo.raiz / ".bk" / "biblioteca" / "A" / "D" / "t.opus"
    assert copia.read_bytes() == antes                            # el viejo se conserva
    d = yi.mutagen.File(str(reemplazo.R))
    assert d["genre"] == ["Rap"] and d["title"] == ["Mal Agüero"]
    assert abs(d.info.length - 2.0) < 0.2 and abs(yi.mutagen.File(str(copia)).info.length - 1.0) < 0.2   # audio nuevo / viejo
    assert d["replaygain_track_gain"]                             # recalculado para el audio nuevo
    # sin letra nueva se conserva la de antes; sin marca de ajuste y con desfase de 5,7 s ya sin tiempos
    assert yi._leer_letra_actual(d) == "vieja"
    assert not list(Path(str(reemplazo.R.parent)).glob("*.tmp"))


def test_reemplazar_deshace_el_desplazamiento_de_la_letra_vieja(reemplazo):
    yi.escribir_letra(reemplazo.R, "[00:06.65]vieja")
    letras.escribir_marca_ajuste(reemplazo.R, 5650)
    assert yi._reemplazar_por_atv(str(reemplazo.R), {"id": VID_ATV})[0] == "hecho"
    assert yi._leer_letra_actual(yi.mutagen.File(str(reemplazo.R))) == "[00:01.00]vieja"


def test_reemplazar_extension_distinta_no_se_toca(reemplazo):
    m4a = reemplazo.R.parent / "t.m4a"
    shutil.copy(reemplazo.R, m4a)
    antes = m4a.read_bytes()
    assert yi._reemplazar_por_atv(str(m4a), {"id": VID_ATV})[0] == "extension"
    assert m4a.read_bytes() == antes and not (reemplazo.raiz / ".bk").exists()


def test_reemplazar_si_no_alinea_no_se_toca(reemplazo, monkeypatch):
    monkeypatch.setattr(videoclip, "alinear", lambda a, b: {"estado": "no_coincide", "motivo": "directo"})
    antes = reemplazo.R.read_bytes()
    assert yi._reemplazar_por_atv(str(reemplazo.R), {"id": VID_ATV})[0] == "no_alinea"
    assert reemplazo.R.read_bytes() == antes


def test_reemplazar_si_ya_es_la_misma_pista_no_cambia(reemplazo, monkeypatch):
    monkeypatch.setattr(videoclip, "alinear", lambda a, b: {"estado": "ok", "desfase": 0.02})
    shutil.copy(reemplazo.R, reemplazo.nuevo)          # misma duracion
    antes = reemplazo.R.read_bytes()
    assert yi._reemplazar_por_atv(str(reemplazo.R), {"id": VID_ATV})[0] == "igual"
    assert reemplazo.R.read_bytes() == antes and not (reemplazo.raiz / ".bk").exists()


def test_reemplazar_sin_espacio_no_baja_nada(reemplazo, monkeypatch):
    monkeypatch.setattr(yi, "ATV_MIN_LIBRE", 1 << 62)
    monkeypatch.setattr(yi, "_descargar", lambda v: pytest.fail("no debe bajar"))
    assert yi._reemplazar_por_atv(str(reemplazo.R), {"id": VID_ATV})[0] == "sin_espacio"


def test_web_si_lo_servido_no_es_la_incrustada_no_se_descuenta_la_marca(tmp_path, monkeypatch):
    # copia en cache/DB anterior a reescribir la letra: sus tiempos no son los del fichero
    f = _audio(tmp_path)
    yi.escribir_letra(f, "[00:15.91]a\n[00:26.58]b")
    letras.escribir_marca_ajuste(f, 5650)
    r = _pedir(_web(monkeypatch, f))
    assert r["ajuste_ms"] == 5650 and [l["t"] for l in r["lineas"]] == [15910, 26580]


def test_marca_en_aac_suelto_devuelve_false(tmp_path):
    f = tmp_path / "x.aac"
    if not shutil.which("ffmpeg"):
        pytest.skip("sin ffmpeg")
    r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=2", "-c:a", "aac", "-f", "adts", str(f)])
    if r.returncode:
        pytest.skip("sin ffmpeg")
    assert letras.escribir_marca_ajuste(f, 5000) is False


def test_red_seguridad_sin_marca_deja_la_letra_sin_desplazar(tmp_path, monkeypatch):
    f = _audio(tmp_path)
    yi.escribir_letra(f, "[00:10.26]a\n[00:20.93]b")
    monkeypatch.setattr(letras, "calcular_ajuste", lambda *a: {"estado": "ok", "ms": 5650})
    monkeypatch.setattr(letras, "escribir_marca_ajuste", lambda *a: False)
    yi._red_seguridad_letra(f, {"id": VID_OMV, "artista": "A", "titulo": "T"})
    assert yi._leer_letra_actual(yi.mutagen.File(str(f))) == "[00:10.26]a\n[00:20.93]b"


def test_modo_atv_rechaza_max_cero(modo):
    assert yi.modo_atv(modo.api, aplicar=True, maximo=0) == 2
    assert modo.cambios == []


def test_modo_atv_vids_que_ya_son_de_otra_ruta_no_cuentan(modo):
    # el primer vid de `omv.opus` paso despues a otro fichero: ya no se clasifica por el
    with modo.idx.open("a") as fh:
        fh.write(f"BBBBBBBBBBB\t{modo.f['otro']}\n")
    yi.modo_atv(modo.api, aplicar=False, solo="omv.opus")
    assert "examinados: 0" in (modo.tmp / "atv.log").read_text()


def test_modo_atv_pendiente_se_reintenta_si_el_atv_es_otro(modo, monkeypatch):
    llamadas = []
    monkeypatch.setattr(yi, "_reemplazar_por_atv", lambda r, a: llamadas.append(a["id"]) or ("duracion", "x"))
    yi.modo_atv(modo.api, aplicar=True)
    pend = [p for p in (yi.STATE / "atv-pendiente.tsv").read_text().splitlines()]
    assert pend and pend[0].split("\t")[1] == llamadas[0]
    (yi.STATE / "atv-pendiente.tsv").write_text(pend[0].split("\t")[0] + "\tOTROATVXXXX\tduracion\tx\n")
    yi.modo_atv(modo.api, aplicar=True)
    assert len(llamadas) == 2


def test_quitar_de_videoclips_distingue_fallo_de_nada_que_quitar(tmp_path, monkeypatch):
    vc = tmp_path / "videoclips.json"
    monkeypatch.setattr(yi, "VIDEOCLIPS_JSON", vc)
    monkeypatch.setattr(yi, "ids_por_ruta", lambda rutas: {"/x": "id1"})
    assert yi._quitar_de_videoclips(["/x"]) == 0            # no existe: nada que quitar
    vc.write_text("{ no es json")
    assert yi._quitar_de_videoclips(["/x"]) is None         # fallo
    vc.write_text(json.dumps({"id1": {}, "id2": {}}))
    assert yi._quitar_de_videoclips(["/x"]) == 1 and json.loads(vc.read_text()) == {"id2": {}}


def test_error_de_clasificacion_se_recuerda_y_la_tanda_avanza(modo, monkeypatch):
    class Mal:
        def get_watch_playlist(self, **k):
            raise RuntimeError("boom")
    yi.modo_atv(Mal(), aplicar=False)
    cache = yi._atv_cache()
    assert any(v.get("tipo") == "ERROR" for v in cache.values())
    assert "errores" in (modo.tmp / "atv.log").read_text()


def test_busqueda_exige_el_artista_principal():
    # el videoclip es de A con B; la cancion de B con el mismo titulo no es la de A
    api = API(wp=omv(artists=[{"name": "A", "id": "1"}, {"name": "B", "id": "2"}], title="Tema"),
              busqueda=[atv(artists=[{"name": "B", "id": "2"}], title="Tema")])
    assert yi.resolver_atv(api, {"id": VID_OMV}) is None


def test_web_sin_vid_no_deshace_el_desplazamiento_incrustado(tmp_path, monkeypatch):
    f = _audio(tmp_path)
    yi.escribir_letra(f, "[00:10.26]a\n[00:20.93]b")
    letras.escribir_marca_ajuste(f, 5650)
    p = _web(monkeypatch, f)
    monkeypatch.setattr(letras, "vid_por_id", lambda i: None)
    monkeypatch.setattr(letras, "_buscar", lambda p, auth=None: (
        {"fuente": "navidrome", "sincronizada": True,
         "lineas": [{"t": 10260, "texto": "a"}, {"t": 20930, "texto": "b"}]}, None))
    r = letras.buscar(p)
    assert [l["t"] for l in r["lineas"]] == [10260, 20930]


def test_modo_atv_max_para_antes_de_consultar_mas(modo, monkeypatch):
    # tras cumplir el cupo no se clasifica nada mas
    yi.modo_atv(modo.api, aplicar=True, maximo=1)
    assert len(modo.cambios) == 1
    log = (modo.tmp / "atv.log").read_text()
    assert "OMV_SIN_ATV\tCCCCCCCCCCC" not in log


def test_reemplazar_no_cambia_si_el_nuevo_pierde_las_etiquetas(reemplazo, monkeypatch):
    monkeypatch.setattr(yi, "copiar_tags", lambda o, d: 0)
    antes = reemplazo.R.read_bytes()
    assert yi._reemplazar_por_atv(str(reemplazo.R), {"id": VID_ATV})[0] == "tags"
    assert reemplazo.R.read_bytes() == antes


def test_mover_entre_sistemas_de_ficheros_distintos(tmp_path, monkeypatch):
    # STAGING (NFS) y biblioteca (ZFS): os.rename da EXDEV y hay que copiar + renombrar
    import errno
    a, b = tmp_path / "a.opus", tmp_path / "b.opus"
    a.write_bytes(b"nuevo")
    b.write_bytes(b"viejo")
    real = os.replace
    def replace(src, dst):
        if str(src) == str(a):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        return real(src, dst)
    monkeypatch.setattr(Path, "replace", lambda self, dst: replace(self, dst))
    yi._mover(a, b)
    assert b.read_bytes() == b"nuevo" and not a.exists() and not list(tmp_path.glob(".ytm-*.tmp"))


def test_mover_otro_error_se_propaga_y_no_toca_el_destino(tmp_path, monkeypatch):
    a, b = tmp_path / "a.opus", tmp_path / "b.opus"
    a.write_bytes(b"nuevo")
    b.write_bytes(b"viejo")
    monkeypatch.setattr(Path, "replace", lambda self, dst: (_ for _ in ()).throw(PermissionError("no")))
    with pytest.raises(PermissionError):
        yi._mover(a, b)
    assert b.read_bytes() == b"viejo" and a.exists()


def test_reemplazar_sin_espacio_en_la_biblioteca(reemplazo, monkeypatch):
    monkeypatch.setattr(yi, "ATV_MIN_LIBRE_BIB", 1 << 62)
    monkeypatch.setattr(yi, "_descargar", lambda v: pytest.fail("no debe bajar"))
    assert yi._reemplazar_por_atv(str(reemplazo.R), {"id": VID_ATV})[0] == "sin_espacio"


def test_log_de_errores_multilinea_queda_en_una_sola_linea(modo, monkeypatch):
    class Mal:
        def get_watch_playlist(self, **k):
            raise RuntimeError("No content returned by the server.\nEnsure you have access to RDAMVMx - a private playlist")
    yi.modo_atv(Mal(), aplicar=False)
    lineas = (modo.tmp / "atv.log").read_text().splitlines()
    errores = [l for l in lineas if l.startswith("ERROR\t")]
    assert errores and all("private playlist" in l for l in errores)
    assert all(l.split("\t")[0] in ("ERROR",) or l.startswith(">>") for l in lineas)


# ---------------------------------------------------------------- revision de Codex (2026-12-18)
def _lrc(ts):
    return "\n".join(f"[{t // 60000:02d}:{t % 60000 // 1000:02d}.{t % 1000 // 10:02d}]l{i}" for i, t in enumerate(ts))


def test_es_la_incrustada_exige_todos_los_tiempos_aunque_cambie_el_numero_de_lineas(tmp_path):
    f = _audio(tmp_path)
    yi.escribir_letra(f, _lrc([10000, 20000, 30000, 40000, 50000]))
    lin = lambda ts: {"lineas": [{"t": t, "texto": "x"} for t in ts]}
    assert letras.es_la_incrustada(lin([10000, 20000, 30000, 40000, 50000]), f)
    assert letras.es_la_incrustada(lin([10000, 20000, 30000, 50000]), f)           # el parser fusiono una
    # otra fuente: coinciden primera y ultima pero no el resto
    assert not letras.es_la_incrustada(lin([10000, 22500, 33000, 50000]), f)
    assert not letras.es_la_incrustada(lin([10000, 50000]), f)                      # falta casi todo
    assert not letras.es_la_incrustada(lin([10000, 10000, 10000, 50000]), f)        # un tiempo no vale dos veces
    assert not letras.es_la_incrustada(lin([20000, 30000, 40000]), f)               # faltan los extremos


def test_videoclips_error_de_lectura_bajo_candado_no_pisa_la_cache(tmp_path):
    ruta = tmp_path / "videoclips.json"
    ruta.write_text(json.dumps({"otro": {"estado": "ok"}}))
    vc = videoclip.Videoclips(ruta, "yt-dlp", lambda: None, lambda i: None)
    vc.calcular = lambda t: {"estado": "ok", "video": "V", "desfase": 1.0}
    original = vc._leer_firmado
    def leer(estricto=False):
        if estricto:
            raise PermissionError("ilegible")
        return original(estricto)
    vc._leer_firmado = leer
    vc.cola = ["id1"]
    vc._bucle()
    assert json.loads(ruta.read_text()) == {"otro": {"estado": "ok"}}          # nada escrito


def test_videoclips_sin_candado_y_fichero_cambiado_se_reencola(tmp_path):
    ruta = tmp_path / "videoclips.json"
    audio = tmp_path / "t.opus"
    audio.write_bytes(b"viejo")
    vc = videoclip.Videoclips(ruta, "yt-dlp", lambda: None, lambda i: (str(audio), "A", "T"))
    llamadas = []
    def calcular(t):
        llamadas.append(t)
        if len(llamadas) == 1:
            audio.write_bytes(b"nuevo, mas largo")
        return {"estado": "ok", "video": "V", "desfase": 5.7}
    vc.calcular = calcular
    import contextlib
    @contextlib.contextmanager
    def sin_candado(r):
        raise OSError("no hay candado")
        yield
    videoclip.bloqueo_cache, orig = sin_candado, videoclip.bloqueo_cache
    try:
        vc.cola = ["id1"]
        vc._bucle()
    finally:
        videoclip.bloqueo_cache = orig
    assert len(llamadas) == 2 and not ruta.exists() and vc.datos["id1"]["video"] == "V"


def test_videoclips_firma_distingue_un_fichero_reemplazado_con_igual_tamano_y_mtime(tmp_path):
    ruta = tmp_path / "videoclips.json"
    ruta.write_text('{"a": 1}')
    vc = videoclip.Videoclips(ruta, "yt-dlp", lambda: None, lambda i: None)
    firma = vc._sig
    st = ruta.stat()
    otro = tmp_path / "otro"
    otro.write_text('{"b": 2}')
    os.utime(otro, ns=(st.st_atime_ns, st.st_mtime_ns))
    os.replace(otro, ruta)
    assert ruta.stat().st_size == st.st_size and ruta.stat().st_mtime_ns == st.st_mtime_ns
    assert vc._firma() != firma and len(firma) == 4
    vc._sincronizar()
    assert vc.datos == {"b": 2}


class APIcola(API):
    def __init__(self, tracks, **kw):
        super().__init__(**kw)
        self.tracks = tracks

    def get_watch_playlist(self, videoId=None, limit=None):
        self.llamadas.append(("wp", videoId))
        return {"tracks": self.tracks}


def test_clasificar_usa_la_entrada_del_videoid_pedido_y_no_la_primera():
    otra = omv(videoId="OTROOTROOTR", counterpart=atv(videoId="ZZZZZZZZZZZ"))
    api = APIcola([otra, omv(counterpart=atv())])
    r = yi.clasificar_atv(api, {"id": VID_OMV})
    assert r["tipo"] == OMV and r["atv"]["id"] == VID_ATV and r["via"] == "counterpart"


def test_clasificar_sin_entrada_del_videoid_no_usa_la_ajena():
    api = APIcola([omv(videoId="OTROOTROOTR", counterpart=atv(videoId="ZZZZZZZZZZZ"))], busqueda=[atv()])
    r = yi.clasificar_atv(api, {"id": VID_OMV})
    assert r["tipo"] == "DESCONOCIDO" and r["atv"] is None
    assert not [l for l in api.llamadas if l[0] == "search"]
    assert VID_OMV not in yi._atv_cache()               # no se cachea: no prueba nada sobre ese video


def _con_caratula(tmp_path, ext, sub):
    d = tmp_path / sub
    d.mkdir()
    if not shutil.which("ffmpeg"):
        pytest.skip("sin ffmpeg")
    f = d / f"a.{ext}"
    codec = {"opus": "libopus", "mp3": "libmp3lame", "m4a": "aac", "flac": "flac"}[ext]
    p = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=1", "-c:a", codec, str(f)],
                       capture_output=True)
    if p.returncode != 0:
        pytest.skip(f"sin codec {codec}")
    return f


def _png():
    import struct
    import zlib
    def trozo(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return (b"\x89PNG\r\n\x1a\n" + trozo(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
            + trozo(b"IDAT", zlib.compress(b"\x00\xff\x00\x00\xff")) + trozo(b"IEND", b""))


_PNG = _png()


@pytest.mark.parametrize("ext", ["opus", "m4a", "mp3", "flac"])
def test_copiar_tags_copia_la_caratula_nativa_si_el_destino_no_la_trae(tmp_path, ext):
    import base64
    from mutagen.flac import Picture
    from mutagen.id3 import APIC
    from mutagen.mp4 import MP4Cover
    o, d = _con_caratula(tmp_path, ext, "viejo"), _con_caratula(tmp_path, ext, "nuevo")
    a = yi.mutagen.File(str(o))
    pic = Picture(); pic.data, pic.type, pic.mime = _PNG, 3, "image/png"
    if ext == "opus":
        a["metadata_block_picture"] = [base64.b64encode(pic.write()).decode()]
    elif ext == "flac":
        a.add_picture(pic)
    elif ext == "mp3":
        a.tags.add(APIC(encoding=3, mime="image/png", type=3, desc="", data=_PNG))
    else:
        a["covr"] = [MP4Cover(_PNG, imageformat=MP4Cover.FORMAT_PNG)]
    a.save()
    assert not yi._caratulas(yi.mutagen.File(str(d)))
    yi.copiar_tags(o, d)
    assert len(yi._caratulas(yi.mutagen.File(str(d)))) == 1
    # y si el destino ya trae la suya no se duplica ni se pisa
    antes = yi._caratulas(yi.mutagen.File(str(d)))
    yi.copiar_tags(o, d)
    despues = yi._caratulas(yi.mutagen.File(str(d)))
    dato = lambda x: x.data if hasattr(x, "data") else x
    assert len(despues) == 1 and dato(despues[0]) == dato(antes[0])
    # con una caratula distinta ya en el destino, se conserva esa
    if ext == "m4a":
        n = yi.mutagen.File(str(d)); n["covr"] = [MP4Cover(_PNG + b"x", imageformat=MP4Cover.FORMAT_PNG)]; n.save()
        yi.copiar_tags(o, d)
        assert bytes(yi._caratulas(yi.mutagen.File(str(d)))[0]) == _PNG + b"x"


def test_reemplazar_lrc_sin_marca_y_con_desfase_no_se_copia_con_sus_tiempos(reemplazo, monkeypatch):
    yi.escribir_letra(reemplazo.R, "[00:01.00]hola\n[00:05.00]adios")
    assert yi._reemplazar_por_atv(str(reemplazo.R), {"id": VID_ATV})[0] == "hecho"
    assert yi._leer_letra_actual(yi.mutagen.File(str(reemplazo.R))) == "hola\nadios"


def test_reemplazar_lrc_sin_marca_y_desfase_pequeno_si_se_copia(reemplazo, monkeypatch):
    monkeypatch.setattr(videoclip, "alinear", lambda a, b: {"estado": "ok", "desfase": 0.2})
    monkeypatch.setattr(yi, "duracion", lambda f: 1.0 if "t.opus" in str(f) else 2.0)
    yi.escribir_letra(reemplazo.R, "[00:01.00]hola")
    assert yi._reemplazar_por_atv(str(reemplazo.R), {"id": VID_ATV})[0] == "hecho"
    assert yi._leer_letra_actual(yi.mutagen.File(str(reemplazo.R))) == "[00:01.00]hola"


def test_lrc_a_plano():
    assert yi._lrc_a_plano("[ar:X]\n[00:01.00]a\n[00:02.00][00:03.00]b\n") == "a\nb"
