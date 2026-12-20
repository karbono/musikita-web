"""Pruebas de cookies Premium (774/141), fallback anonimo y modo `ytm-import calidad`."""
import importlib.machinery
import importlib.util
import json
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

_l = importlib.machinery.SourceFileLoader(
    "ytm_import_calidad",
    os.environ.get("YTM_IMPORT_BIN", str(__import__("pathlib").Path(__file__).resolve().parent.parent / "bin" / "ytm-import")),
)
_s = importlib.util.spec_from_loader("ytm_import_calidad", _l)
yi = importlib.util.module_from_spec(_s)
_l.exec_module(yi)


class FakeInfo:
    def __init__(self, bitrate=136000, length=180.0):
        self.bitrate = bitrate
        self.length = length


class FakeAudio:
    """Audio mutagen falso con tags dict y propiedad info."""

    def __init__(self, tags=None, bitrate=136000, length=180.0):
        self.tags = dict(tags or {})
        self.info = FakeInfo(bitrate=bitrate, length=length)

    def get(self, k, default=None):
        return self.tags.get(k, default)

    def __getitem__(self, k):
        return self.tags[k]

    def __setitem__(self, k, v):
        self.tags[k] = v

    def __contains__(self, k):
        return k in self.tags

    def keys(self):
        return self.tags.keys()

    def items(self):
        return self.tags.items()

    def add_tags(self):
        if self.tags is None:
            self.tags = {}

    def save(self):
        pass


def _escribir_cookies(ruta, extra=""):
    contenido = (
        "# Netscape HTTP Cookie File\n"
        ".youtube.com\tTRUE\t/\tTRUE\t1999999999\tSID\tsecreto-demo\n"
        f"{extra}"
    )
    ruta.write_text(contenido, encoding="utf-8")
    os.chmod(ruta, 0o600)
    return contenido


def test_cookies_dl_temporal_ausente_o_vacio(tmp_path, monkeypatch):
    ck = tmp_path / "cookies-dl.txt"
    monkeypatch.setattr(yi, "COOKIES_DL", ck)
    with yi._cookies_dl_temporal() as p:
        assert p is None
    ck.write_text("", encoding="utf-8")
    with yi._cookies_dl_temporal() as p:
        assert p is None


def test_cookies_dl_temporal_copia_en_tmp_inmutable_y_borra(tmp_path, monkeypatch):
    ck = tmp_path / "cookies-dl.txt"
    original = _escribir_cookies(ck)
    staging = tmp_path / "staging"
    staging.mkdir()
    monkeypatch.setattr(yi, "COOKIES_DL", ck)
    monkeypatch.setattr(yi, "STAGING", staging)

    with yi._cookies_dl_temporal() as p:
        assert p is not None
        assert p.parent == Path("/tmp")
        assert staging not in p.parents
        assert p.read_text(encoding="utf-8") == original
        assert stat.S_IMODE(p.stat().st_mode) == 0o600
        # Simula YoutubeDL.close() reescribiendo el fichero --cookies
        p.write_text("MUTADO\n", encoding="utf-8")
        copia = p

    assert not copia.exists()
    assert ck.read_text(encoding="utf-8") == original

    # Tambien se borra y propaga el OSError original si falla el cuerpo del with
    copia_err = None
    with pytest.raises(OSError, match="boom"):
        with yi._cookies_dl_temporal() as p:
            copia_err = p
            raise OSError("boom")
    assert copia_err is not None and not copia_err.exists()
    assert ck.read_text(encoding="utf-8") == original


def test_descargar_sin_cookies_es_anonimo_con_no_mark_watched(tmp_path, monkeypatch):
    monkeypatch.setattr(yi, "COOKIES_DL", tmp_path / "no-existe.txt")
    monkeypatch.setattr(yi, "STAGING", tmp_path)
    llamadas = []

    def fake_run(cmd, capture_output=True, text=True):
        llamadas.append(cmd)
        out = tmp_path / "vid12345.opus"
        out.write_bytes(b"audio")
        return SimpleNamespace(returncode=0, stdout=str(out) + "\n", stderr="")

    monkeypatch.setattr(yi.subprocess, "run", fake_run)
    ruta, err = yi._descargar("vid12345")
    assert err == ""
    assert ruta is not None and ruta.name == "vid12345.opus"
    assert len(llamadas) == 1
    cmd = llamadas[0]
    assert "--no-mark-watched" in cmd
    assert "--cookies" not in cmd
    assert "-f" not in cmd


def test_descargar_con_cookies_usa_copia_y_formato_premium(tmp_path, monkeypatch):
    ck = tmp_path / "cookies-dl.txt"
    original = _escribir_cookies(ck)
    monkeypatch.setattr(yi, "COOKIES_DL", ck)
    monkeypatch.setattr(yi, "STAGING", tmp_path)
    vistas = []

    def fake_run(cmd, capture_output=True, text=True):
        assert "--no-mark-watched" in cmd
        assert "--cookies" in cmd
        ck_arg = Path(cmd[cmd.index("--cookies") + 1])
        assert ck_arg != ck
        assert ck_arg.parent == Path("/tmp")
        ck_arg.write_text("CORRUPTO\n", encoding="utf-8")
        idx_f = cmd.index("-f")
        assert cmd[idx_f + 1] == yi.FORMATO_PREMIUM
        vistas.append(ck_arg)
        out = tmp_path / "vid99999.opus"
        out.write_bytes(b"opus256")
        return SimpleNamespace(returncode=0, stdout=str(out) + "\n", stderr="")

    monkeypatch.setattr(yi.subprocess, "run", fake_run)
    ruta, err = yi._descargar("vid99999")
    assert err == "" and ruta is not None
    assert ck.read_text(encoding="utf-8") == original
    assert all(not p.exists() for p in vistas)


def test_descargar_fallback_anonimo_si_fallan_cookies(tmp_path, monkeypatch):
    ck = tmp_path / "cookies-dl.txt"
    _escribir_cookies(ck)
    monkeypatch.setattr(yi, "COOKIES_DL", ck)
    monkeypatch.setattr(yi, "STAGING", tmp_path)
    monkeypatch.setattr(yi.time, "sleep", lambda _s: None)
    llamadas = []

    def fake_run(cmd, capture_output=True, text=True):
        llamadas.append(cmd)
        if "--cookies" in cmd:
            return SimpleNamespace(returncode=1, stdout="", stderr="ERROR: Sign in to confirm you're not a bot")
        out = tmp_path / "vidfallb.opus"
        out.write_bytes(b"anon")
        return SimpleNamespace(returncode=0, stdout=str(out) + "\n", stderr="")

    monkeypatch.setattr(yi.subprocess, "run", fake_run)
    ruta, err = yi._descargar("vidfallb")
    assert err == "" and ruta is not None and ruta.read_bytes() == b"anon"
    # Error de auth salta directo al fallback anonimo sin malgastar segundo intento
    assert len(llamadas) == 2
    assert "--cookies" in llamadas[0] and ".prem." in llamadas[0][llamadas[0].index("-o") + 1]
    assert "--cookies" not in llamadas[1] and ".anon." in llamadas[1][llamadas[1].index("-o") + 1]
    assert "--no-mark-watched" in llamadas[1]


def test_descargar_solo_premium_no_cae_a_anonimo_ni_reintenta_sin_formato(tmp_path, monkeypatch):
    ck = tmp_path / "cookies-dl.txt"
    _escribir_cookies(ck)
    monkeypatch.setattr(yi, "COOKIES_DL", ck)
    monkeypatch.setattr(yi, "STAGING", tmp_path)
    monkeypatch.setattr(yi.time, "sleep", lambda _s: None)

    for stderr in (
        "ERROR: [youtube] x: Requested format is not available.",
        "ERROR: Sign in to confirm you're not a bot",
    ):
        llamadas = []

        def fake_run(cmd, capture_output=True, text=True, _err=stderr):
            llamadas.append(cmd)
            return SimpleNamespace(returncode=1, stdout="", stderr=_err)

        monkeypatch.setattr(yi.subprocess, "run", fake_run)
        ruta, motivo = yi._descargar("vid12345", solo_premium=True, formato=yi.FORMATO_CALIDAD_OPUS)
        assert ruta is None
        assert motivo
        assert len(llamadas) == 1
        assert "--cookies" in llamadas[0]
        assert llamadas[0][llamadas[0].index("-f") + 1] == yi.FORMATO_CALIDAD_OPUS


def test_modo_cookies_check(tmp_path, monkeypatch, capsys):
    ck = tmp_path / "cookies-dl.txt"
    monkeypatch.setattr(yi, "COOKIES_DL", ck)
    monkeypatch.setattr(yi, "INDEX", tmp_path / "index.tsv")

    assert yi.modo_cookies_check("abcDEF12345") == 1
    assert "no existe" in capsys.readouterr().out

    _escribir_cookies(
        ck,
        ".youtube.com\tTRUE\t/\tTRUE\t1999999999\tDELEGATED_SESSION_ID\t123456\n",
    )
    os.chmod(ck, 0o644)
    monkeypatch.setattr(
        yi,
        "_sondear_formatos_premium",
        lambda vid: (True, {"premium": [{"id": "774", "acodec": "opus", "abr": 256.0, "ext": "webm"}], "titulo": "T"}, ""),
    )
    rc = yi.modo_cookies_check("abcDEF12345")
    out = capsys.readouterr().out
    assert rc == 0
    assert "permisos demasiado abiertos" in out
    assert "DELEGATED_SESSION_ID" in out
    assert "774" in out
    assert "secreto-demo" not in out

    os.chmod(ck, 0o600)
    monkeypatch.setattr(yi, "_sondear_formatos_premium", lambda vid: (False, {}, ""))
    assert yi.modo_cookies_check("abcDEF12345") == 1


def test_sondear_formatos_premium_parsea_json(tmp_path, monkeypatch):
    ck = tmp_path / "cookies-dl.txt"
    _escribir_cookies(ck)
    monkeypatch.setattr(yi, "COOKIES_DL", ck)
    payload = {
        "title": "Tema",
        "formats": [
            {"format_id": "251", "ext": "webm", "acodec": "opus", "vcodec": "none", "abr": 135.0},
            {"format_id": "774", "ext": "webm", "acodec": "opus", "vcodec": "none", "abr": 256.0},
        ],
    }

    def fake_run(cmd, capture_output=True, text=True, timeout=45):
        assert "--no-mark-watched" in cmd
        assert "--cookies" in cmd
        assert "-J" in cmd
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(yi.subprocess, "run", fake_run)
    ok, info, err = yi._sondear_formatos_premium("vid12345")
    assert ok is True and err == ""
    assert [f["id"] for f in info["premium"]] == ["774"]


def _preparar_entorno_calidad(tmp_path, monkeypatch):
    raiz = tmp_path / "musica"
    bib = raiz / "biblioteca"
    staging = raiz / ".ytm-staging"
    state = tmp_path / "state"
    for d in (bib, staging, state):
        d.mkdir(parents=True)
    ck = tmp_path / "cookies-dl.txt"
    _escribir_cookies(ck)
    monkeypatch.setattr(yi, "RAIZ_MUSICA", raiz)
    monkeypatch.setattr(yi, "MUSIC", bib)
    monkeypatch.setattr(yi, "STAGING", staging)
    monkeypatch.setattr(yi, "STATE", state)
    monkeypatch.setattr(yi, "INDEX", state / "index.tsv")
    monkeypatch.setattr(yi, "CALIDAD_LOG", tmp_path / "calidad.log")
    monkeypatch.setattr(yi, "CALIDAD_BACKUP", raiz / ".ytm-backup-calidad")
    monkeypatch.setattr(yi, "COOKIES_DL", ck)
    monkeypatch.setattr(yi, "CUENTA", "")
    monkeypatch.setattr(yi, "CALIDAD_MIN_LIBRE", 1024)
    monkeypatch.setattr(yi, "CALIDAD_MIN_LIBRE_BIB", 1024)
    monkeypatch.setattr(yi.time, "sleep", lambda _s: None)
    return raiz, bib, staging, state


def test_modo_calidad_dry_run_filtra_y_usa_ultimo_vid(tmp_path, monkeypatch, capsys):
    raiz, bib, _staging, state = _preparar_entorno_calidad(tmp_path, monkeypatch)
    baja_opus = bib / "Art" / "Alb" / "01 - Baja.opus"
    alta_opus = bib / "Art" / "Alb" / "02 - Alta.opus"
    baja_m4a = bib / "Art" / "Alb" / "03 - Baja.m4a"
    flac = bib / "Art" / "Alb" / "04 - Lossless.flac"
    for f in (baja_opus, alta_opus, baja_m4a, flac):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x" * 1000)

    # baja_opus tuvo primero un OMV y luego el ATV al final -> debe usarse ATV_OK
    (state / "index.tsv").write_text(
        f"OMV_OLD\t{baja_opus}\n"
        f"ATV_OK\t{baja_opus}\n"
        f"VID_ALTA\t{alta_opus}\n"
        f"VID_M4A\t{baja_m4a}\n"
        f"VID_FLAC\t{flac}\n",
        encoding="utf-8",
    )
    bitrates = {
        str(baja_opus): 136000,
        str(alta_opus): 240000,
        str(baja_m4a): 128000,
        str(flac): 900000,
    }
    monkeypatch.setattr(yi, "_bitrate_audio", lambda r: bitrates[str(r)])
    monkeypatch.setattr(yi, "_sondear_formatos_premium", lambda _v: pytest.fail("dry-run no debe sondear"))

    assert yi.modo_calidad(aplicar=False) == 0
    out = capsys.readouterr().out
    assert "2 candidatos (1 opus, 1 m4a)" in out
    assert "ya_alta: 1, lossless: 1" in out

    entradas = dict(yi._indice_por_ruta())
    assert entradas[str(baja_opus)][-1] == "ATV_OK"


def test_modo_calidad_aplicar_aborta_sin_premium_en_preflight(tmp_path, monkeypatch):
    _raiz, bib, _staging, state = _preparar_entorno_calidad(tmp_path, monkeypatch)
    f = bib / "A" / "B" / "t.opus"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"viejo")
    (state / "index.tsv").write_text(f"VID12345\t{f}\n", encoding="utf-8")
    monkeypatch.setattr(yi, "_bitrate_audio", lambda _r: 136000)
    monkeypatch.setattr(yi, "_sondear_formatos_premium", lambda _v: (False, {}, ""))
    monkeypatch.setattr(yi, "_descargar", lambda *a, **kw: pytest.fail("no debe descargar"))

    assert yi.modo_calidad(aplicar=True) == 1
    assert f.read_bytes() == b"viejo"


def test_modo_calidad_aplicar_happy_path_conserva_letra_y_marca_y_es_idempotente(tmp_path, monkeypatch):
    raiz, bib, staging, state = _preparar_entorno_calidad(tmp_path, monkeypatch)
    f = bib / "Art" / "Alb" / "01 - Tema.opus"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"OLD_AUDIO_BYTES")
    (state / "index.tsv").write_text(f"OMV_1\t{f}\nATV_1\t{f}\n", encoding="utf-8")

    # Estado de mutagen simulado por ruta
    estado_audio = {
        str(f): FakeAudio(
            {"title": ["Tema"], "artist": ["Art"], "album": ["Alb"], "lyrics": ["[00:01.00]Hola"]},
            bitrate=136000,
        )
    }
    tmp_audio = staging / "ATV_1.opus"
    eventos = []

    class FakeLetras:
        @staticmethod
        def marca_ajuste(ruta):
            return 2500 if Path(ruta) == f else 0

        @staticmethod
        def escribir_marca_ajuste(ruta, ms):
            eventos.append(("marca", Path(ruta).name, ms))
            return True

    class FakeVideoclip:
        @staticmethod
        def pcm_de(_ruta):
            return b"pcm"

        @staticmethod
        def envolvente(_pcm):
            return [1.0, 2.0]

        @staticmethod
        def alinear(_a, _b):
            return {"estado": "ok", "desfase": 0.0}

    def fake_descargar(vid, *, solo_premium=False, formato=None):
        assert vid == "ATV_1"
        assert solo_premium is True
        assert formato == yi.FORMATO_CALIDAD_OPUS
        tmp_audio.write_bytes(b"NEW_PREMIUM_256K_BYTES")
        estado_audio[str(tmp_audio)] = FakeAudio({}, bitrate=256000)
        return tmp_audio, ""

    monkeypatch.setattr(yi, "_sondear_formatos_premium", lambda _v: (True, {"premium": [{"id": "774"}]}, ""))
    monkeypatch.setattr(yi, "_descargar", fake_descargar)
    monkeypatch.setattr(yi, "duracion", lambda _r: 200.0)
    monkeypatch.setattr(yi.mutagen, "File", lambda ruta, easy=False: estado_audio[str(ruta)])
    monkeypatch.setattr(
        yi,
        "_importar_local",
        lambda nombre: FakeLetras if nombre == "letras" else (FakeVideoclip if nombre == "videoclip" else None),
    )
    monkeypatch.setattr(yi, "escribir_letra", lambda ruta, txt: eventos.append(("letra", Path(ruta).name, txt)) or True)
    monkeypatch.setattr(yi, "poner_volumen", lambda ruta, forzar=False: eventos.append(("rg", Path(ruta).name, forzar)) or True)
    monkeypatch.setattr(yi, "_copiar_caratula", lambda _o, _d: True)
    monkeypatch.setattr(yi, "_leer_letra_actual", lambda a: (a.get("lyrics") or [""])[0])

    assert yi.modo_calidad(aplicar=True, pausa=(0.0, 0.0)) == 0
    assert f.read_bytes() == b"NEW_PREMIUM_256K_BYTES"
    assert not tmp_audio.exists()
    bk = raiz / ".ytm-backup-calidad" / "biblioteca" / "Art" / "Alb" / "01 - Tema.opus"
    assert bk.exists() and bk.read_bytes() == b"OLD_AUDIO_BYTES"
    assert ("letra", "ATV_1.opus", "[00:01.00]Hola") in eventos
    assert ("marca", "ATV_1.opus", 2500) in eventos
    assert ("rg", "ATV_1.opus", True) in eventos
    # La letra se escribe antes que la marca de ajuste
    assert eventos.index(("letra", "ATV_1.opus", "[00:01.00]Hola")) < eventos.index(("marca", "ATV_1.opus", 2500))

    hecho_txt = (state / "calidad-hecho.tsv").read_text(encoding="utf-8")
    assert f"{f}\tATV_1\t" in hecho_txt

    # Segunda pasada: idempotente, no vuelve a descargar
    monkeypatch.setattr(yi, "_descargar", lambda *a, **kw: pytest.fail("ya esta hecho"))
    monkeypatch.setattr(yi, "_bitrate_audio", lambda _r: 136000)
    assert yi.modo_calidad(aplicar=True, pausa=(0.0, 0.0)) == 0


def test_reemplazar_por_calidad_rechazos_de_seguridad(tmp_path, monkeypatch):
    _raiz, bib, staging, _state = _preparar_entorno_calidad(tmp_path, monkeypatch)
    f = bib / "Art" / "Alb" / "01 - Tema.opus"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"viejo")

    # 1. Extension distinta
    def desc_ext(vid, *, solo_premium=False, formato=None):
        p = staging / f"{vid}.m4a"
        p.write_bytes(b"nuevo")
        return p, ""

    monkeypatch.setattr(yi, "_descargar", desc_ext)
    est, _det, _br = yi._reemplazar_por_calidad(str(f), "VID1", 136000)
    assert est == "extension"
    assert not (staging / "VID1.m4a").exists()

    # 2. Duracion > 3 s distinta
    def desc_opus(vid, *, solo_premium=False, formato=None):
        p = staging / f"{vid}.opus"
        p.write_bytes(b"nuevo")
        return p, ""

    monkeypatch.setattr(yi, "_descargar", desc_opus)
    monkeypatch.setattr(yi, "duracion", lambda r: 180.0 if Path(r) == f else 185.0)
    est, _det, _br = yi._reemplazar_por_calidad(str(f), "VID1", 136000)
    assert est == "duracion"

    # 3. Mejora insuficiente de bitrate (+20k o < 195k)
    monkeypatch.setattr(yi, "duracion", lambda _r: 180.0)
    monkeypatch.setattr(yi, "_bitrate_audio", lambda _r: 180000)
    est, _det, _br = yi._reemplazar_por_calidad(str(f), "VID1", 136000)
    assert est == "sin_mejora"

    monkeypatch.setattr(yi, "_bitrate_audio", lambda _r: 210000)
    est, _det, _br = yi._reemplazar_por_calidad(str(f), "VID1", 180000)
    assert est == "sin_mejora"

    # 4. Desalineacion / distinta edicion
    monkeypatch.setattr(yi, "_bitrate_audio", lambda _r: 256000)
    monkeypatch.setattr(
        yi,
        "_importar_local",
        lambda nombre: type("V", (), {
            "pcm_de": staticmethod(lambda _r: b""),
            "envolvente": staticmethod(lambda _p: []),
            "alinear": staticmethod(lambda _a, _b: {"estado": "ok", "desfase": 1.5}),
        }) if nombre == "videoclip" else None,
    )
    est, _det, _br = yi._reemplazar_por_calidad(str(f), "VID1", 136000)
    assert est == "no_alinea"

    # 5. Tags perdidos
    monkeypatch.setattr(
        yi,
        "_importar_local",
        lambda nombre: type("V", (), {
            "pcm_de": staticmethod(lambda _r: b""),
            "envolvente": staticmethod(lambda _p: []),
            "alinear": staticmethod(lambda _a, _b: {"estado": "ok", "desfase": 0.0}),
        }) if nombre == "videoclip" else None,
    )
    monkeypatch.setattr(yi, "copiar_tags", lambda _o, _d: 0)
    monkeypatch.setattr(yi, "_tags_perdidos", lambda _o, _d: ["artist"])
    est, det, _br = yi._reemplazar_por_calidad(str(f), "VID1", 136000)
    assert est == "tags" and "artist" in det

    # 6. Poco espacio en disco
    monkeypatch.setattr(yi, "CALIDAD_MIN_LIBRE_BIB", 10 ** 18)
    est, _det, _br = yi._reemplazar_por_calidad(str(f), "VID1", 136000)
    assert est == "sin_espacio"
    assert f.read_bytes() == b"viejo"


def test_modo_calidad_protege_contra_caducidad_silenciosa_de_cookies(tmp_path, monkeypatch):
    _raiz, bib, _staging, state = _preparar_entorno_calidad(tmp_path, monkeypatch)
    lineas = []
    for i in range(10):
        f = bib / "Art" / "Alb" / f"{i:02d} - Tema.opus"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"viejo")
        lineas.append(f"VID{i:05d}\t{f}\n")
    (state / "index.tsv").write_text("".join(lineas), encoding="utf-8")

    llamadas_canario = []

    def fake_sondeo(vid):
        llamadas_canario.append(vid)
        # Pre-flight OK; segunda comprobacion (tras 8 sin_premium) -> caducadas
        return (len(llamadas_canario) == 1, {"premium": [{"id": "774"}]}, "")

    monkeypatch.setattr(yi, "_bitrate_audio", lambda _r: 136000)
    monkeypatch.setattr(yi, "_sondear_formatos_premium", fake_sondeo)
    monkeypatch.setattr(
        yi,
        "_reemplazar_por_calidad",
        lambda _r, _v, _b: ("sin_premium", "Requested format is not available", 0),
    )

    rc = yi.modo_calidad(aplicar=True, pausa=(0.0, 0.0))
    assert rc == 1
    assert len(llamadas_canario) == 2
    assert not (state / "calidad-sin-premium.tsv").exists()


def test_modo_calidad_aisla_estado_por_cuenta(tmp_path, monkeypatch):
    _raiz, _bib, _staging, state = _preparar_entorno_calidad(tmp_path, monkeypatch)
    monkeypatch.setattr(yi, "CUENTA", "")
    h_admin, s_admin, e_admin = yi._calidad_ficheros_estado()
    assert h_admin == state / "calidad-hecho.tsv"
    assert s_admin == state / "calidad-sin-premium.tsv"
    assert e_admin == state / "calidad-espera.tsv"

    monkeypatch.setattr(yi, "CUENTA", "alice")
    h_alice, s_alice, e_alice = yi._calidad_ficheros_estado()
    assert h_alice == state / "calidad-hecho-alice.tsv"
    assert s_alice == state / "calidad-sin-premium-alice.tsv"
    assert e_alice == state / "calidad-espera-alice.tsv"


def test_parsear_pausa_y_error_auth():
    assert yi._parsear_pausa("2,5.5") == (2.0, 5.5)
    for mala in ("2", "5,2", "-1,2", "a,b", "nan,2", "0,inf"):
        with pytest.raises(ValueError):
            yi._parsear_pausa(mala)
    assert yi._es_error_auth("ERROR: Sign in to confirm you\u2019re not a bot")
    assert yi._es_error_auth("HTTP Error 429: Too Many Requests")
    assert not yi._es_error_auth("ERROR: Sign in to confirm your age")
    assert not yi._es_error_auth("HTTP Error 404: Not Found")
    # _ultimo_error debe priorizar la linea de auth/sin_formato sobre la ultima linea
    res = SimpleNamespace(stderr="ERROR: Sign in to confirm you're not a bot\nWARNING: detalle final")
    assert yi._es_error_auth(yi._ultimo_error(res))


def test_modo_calidad_salta_bitrate_ilegible_y_revalida_canario_al_cerrar(tmp_path, monkeypatch, capsys):
    _raiz, bib, _staging, state = _preparar_entorno_calidad(tmp_path, monkeypatch)
    f1 = bib / "Art" / "Alb" / "01 - Ilegible.opus"
    f2 = bib / "Art" / "Alb" / "02 - Tema.opus"
    for f in (f1, f2):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"viejo")
    (state / "index.tsv").write_text(f"VID1\t{f1}\nVID2\t{f2}\n", encoding="utf-8")
    monkeypatch.setattr(yi, "_bitrate_audio", lambda r: 0 if Path(r) == f1 else 136000)
    assert yi.modo_calidad(aplicar=False) == 0
    out = capsys.readouterr().out
    assert "1 candidatos" in out and "ilegible: 1" in out

    # Menos de 8 sin_premium: al cerrar la tanda revalida canario y no guarda si caduco
    llamadas = []
    monkeypatch.setattr(yi, "_sondear_formatos_premium", lambda _v: (llamadas.append(1) or len(llamadas) == 1, {}, ""))
    monkeypatch.setattr(
        yi, "_reemplazar_por_calidad", lambda _r, _v, _b: ("sin_premium", "Requested format is not available", 0)
    )
    assert yi.modo_calidad(aplicar=True, pausa=(0.0, 0.0)) == 1
    assert len(llamadas) == 2
    assert not (state / "calidad-sin-premium.tsv").exists()


def test_descargar_limpia_parciales_staging_al_fallar(tmp_path, monkeypatch):
    monkeypatch.setattr(yi, "COOKIES_DL", tmp_path / "no-existe.txt")
    monkeypatch.setattr(yi, "STAGING", tmp_path)
    monkeypatch.setattr(yi.time, "sleep", lambda _s: None)
    parcial = tmp_path / f"vidfail.{os.getpid()}.anon.opus.part"
    parcial.write_bytes(b"parcial")
    otro = tmp_path / "vidfail.999999.anon.opus.part"
    otro.write_bytes(b"otro-proceso")
    monkeypatch.setattr(yi.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=1, stdout="", stderr="ERROR: fallo"))
    assert yi._descargar("vidfail")[0] is None
    assert not parcial.exists() and otro.exists()


def test_bitrate_audio_opus_real(tmp_path):
    import shutil, subprocess
    ff = shutil.which("ffmpeg")
    if not ff:
        pytest.skip("ffmpeg no disponible")
    op = tmp_path / "t.opus"
    subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-c:a", "libopus", "-b:a", "128k", str(op)], check=True)
    br = yi._bitrate_audio(op)
    assert 80_000 <= br <= 200_000
