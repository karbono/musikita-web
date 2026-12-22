"""Caché en disco de videoclips."""
import os
import threading
import time
from unittest.mock import patch

import pytest

import cache_video
import web

CLAVE = ("av1vp9", 1080, "ddddddddddd")


def clip(datos, tipo="video/webm", total=None):
    return lambda: (tipo, total or len(datos), iter([datos[:3], datos[3:]]))


def nueva(carpeta, limite=1000, **kw):
    c = cache_video.CacheVideo(carpeta, limite, **{"libre_minimo": 0, "retraso": 0, **kw})
    esperar(c)
    return c


def esperar(c):
    fin = time.time() + 3
    c.guardar(("vp9", 360, "marcador000"), lambda: 1 / 0)     # pasa por el hilo: lo anterior acabó
    while c.pendientes and time.time() < fin:
        time.sleep(0.01)
    assert not c.pendientes


def test_guarda_sirve_y_sobrevive_a_un_reinicio(tmp_path):
    c = nueva(tmp_path)
    assert c.abrir(CLAVE) is None
    c.guardar(CLAVE, clip(b"0123456789"))
    esperar(c)
    for cache in (c, nueva(tmp_path)):
        assert cache.tiene(CLAVE) and not cache.tiene(("vp9", 1080, "ddddddddddd"))
        f, total, tipo = cache.abrir(CLAVE)
        with f:
            assert (f.read(), total, tipo) == (b"0123456789", 10, "video/webm")
    assert [p.name for p in tmp_path.iterdir()] == ["ddddddddddd.av1vp9.1080.webm"]


def test_borra_los_menos_vistos_y_nada_ajeno(tmp_path):
    (tmp_path / "disco.flac").write_bytes(b"x" * 5000)
    (tmp_path / "carpeta").mkdir()
    (tmp_path / ("eeeeeeeeeee.vp9.720.mp4" + cache_video.PARCIAL)).write_bytes(b"x")
    for i, v in enumerate(("aaaaaaaaaaa", "bbbbbbbbbbb")):
        p = tmp_path / f"{v}.vp9.720.mp4"
        p.write_bytes(b"x" * 400)
        os.utime(p, (1000 + i, 1000 + i))
    c = nueva(tmp_path)
    c.abrir(("vp9", 720, "aaaaaaaaaaa"))[0].close()           # visto ahora: el otro es el viejo
    c.guardar(CLAVE, clip(b"y" * 400))
    esperar(c)
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "aaaaaaaaaaa.vp9.720.mp4", "carpeta", "ddddddddddd.av1vp9.1080.webm", "disco.flac"]
    assert (tmp_path / "aaaaaaaaaaa.vp9.720.mp4").stat().st_mtime > 2000


@pytest.mark.parametrize("trozos,kw", [
    (clip(b"012345", total=99), {}), (clip(b"x" * 2000), {}), (clip(b"012345"), {"libre_minimo": 1 << 60})])
def test_descarga_incompleta_grande_o_sin_espacio_no_se_guarda(tmp_path, trozos, kw):
    c = nueva(tmp_path, **kw)
    c.guardar(CLAVE, trozos)
    esperar(c)
    assert not c.tiene(CLAVE) and not list(tmp_path.iterdir())


def test_sin_montar_no_crea_la_carpeta(tmp_path):
    c = nueva(tmp_path / "nas")
    c.guardar(CLAVE, clip(b"0123"))
    esperar(c)
    assert not (tmp_path / "nas").exists()
    c = cache_video.CacheVideo("", 1000)
    c.guardar(CLAVE, clip(b"0123"))
    assert c.abrir(CLAVE) is None and c.tareas.empty()


def test_nas_colgado_o_fichero_borrado_vuelve_a_youtube(tmp_path):
    c = nueva(tmp_path)
    c.guardar(CLAVE, clip(b"0123456789"))
    esperar(c)
    soltar = threading.Event()
    with patch.object(cache_video, "ESPERA_NAS", 0.05), \
         patch.object(cache_video, "open", create=True, side_effect=lambda *a: soltar.wait(3) and 1 / 0):
        assert c.abrir(CLAVE) is None
        assert not c.tiene(CLAVE)            # en pausa: ni lo intenta
        soltar.set()
    c.pausa_hasta = 0
    next(tmp_path.iterdir()).unlink()
    assert c.abrir(CLAVE) is None and not c.indice


def test_endpoint_guarda_y_luego_no_pide_nada_a_youtube(tmp_path):
    datos = bytes(range(256)) * 4
    pedidos = []

    class R:
        def __init__(self, rango):
            ini, fin = (int(x) for x in rango[6:].split("-"))
            self.trozo, self.status_code = datos[ini:fin + 1], 206
            self.headers = {"Content-Type": "video/mp4",
                            "Content-Range": f"bytes {ini}-{min(fin, len(datos) - 1)}/{len(datos)}"}

        def iter_content(self, _):
            yield self.trozo

        def close(self):
            pass

    def get(url, headers=None, **_):
        pedidos.append(headers["Range"])
        return R(headers["Range"])
    c = nueva(tmp_path, 10000)

    def ver(rango):
        with web.app.test_request_context("/api/ver/ddddddddddd?codec=av1vp9&alto=1080",
                                          headers={"Range": rango} if rango else {}):
            r = web.ver("ddddddddddd")
            return r.status_code, b"".join(r.response), r.headers.get("Content-Range")
    with patch.object(web, "cache_videos", c), patch.object(web, "TROZO_PUENTE", 300), \
         patch.object(web, "videoclips") as vc, patch.object(web.requests, "get", side_effect=get), \
         patch.object(web, "url_de_video", return_value="https://x.invalid/v") as url:
        vc.return_value.conocido.return_value = True
        assert ver("bytes=1000-") == (206, datos[1000:], "bytes 1000-1023/1024")
        esperar(c)
        pedidos.clear()
        url.reset_mock()
        assert ver("bytes=1000-") == (206, datos[1000:], "bytes 1000-1023/1024")
        assert ver("bytes=5-9") == (206, datos[5:10], "bytes 5-9/1024")
        assert ver(None) == (200, datos, None)
        assert ver("bytes=4000-")[0] == 416
        web.calentar_video("ddddddddddd", "av1vp9", 1080)
        assert not pedidos
        url.assert_not_called()
