"""Musiquita Connect: /api/sync/* (latido, estado, comando, transferir) y su UI estatica."""
import json
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

YTM_DIR = os.environ.get("YTM_DIR", str(__import__("pathlib").Path(__file__).resolve().parent.parent))
sys.path.insert(0, YTM_DIR)
import web  # noqa: E402
import web_session  # noqa: E402

STATIC = Path(YTM_DIR) / "static"


def fake_verificado():
    """Navidrome de mentira: vale t=bueno, el usuario es u."""
    from flask import request
    return request.args.get("u") if request.args.get("t") == "bueno" else None


def estado(song="s1", pos=10.0, pausado=False, cola=("s0", "s1", "s2"), indice=1, **extra):
    d = {"songId": song, "titulo": "Tema", "artista": "Artista", "album": "Disco",
         "coverArt": "c1", "duracion": 200, "posicion": pos, "pausado": pausado,
         "volumen": 0.8, "indice": indice}
    if cola is not None:
        d["cola"] = list(cola)
    d.update(extra)
    return d


class SyncBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [patch.object(web, "SYNC_DIR", Path(self.tmp.name)),
                        patch.object(web, "usuario_verificado", fake_verificado)]
        for p in self.patches:
            p.start()
        web._sync.clear()
        web._sync_auth.clear()
        self.c = web.app.test_client()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def q(self, user="ana", t="bueno"):
        return f"?u={user}&t={t}&s=sal"

    def latido(self, dev, user="ana", nombre=None, activo=False, est=None, tipo="web"):
        body = {"dev": dev, "nombre": nombre or dev, "tipo": tipo, "activo": activo}
        if est is not None:
            body["estado"] = est
        return self.c.post("/api/sync/latido" + self.q(user), json=body)

    def comando(self, hacia, accion, args=None, user="ana"):
        body = {"hacia": hacia, "accion": accion}
        if args is not None:
            body["args"] = args
        return self.c.post("/api/sync/comando" + self.q(user), json=body)

    def transferir(self, hacia, user="ana"):
        return self.c.post("/api/sync/transferir" + self.q(user), json={"hacia": hacia})

    def estado_get(self, user="ana"):
        return self.c.get("/api/sync/estado" + self.q(user))


A, B, C = "dev-aaaaaaaa", "dev-bbbbbbbb", "dev-cccccccc"


class TestAuth(SyncBase):
    def test_sin_credenciales_401(self):
        self.assertEqual(self.c.get("/api/sync/estado").status_code, 401)
        self.assertEqual(self.c.post("/api/sync/latido", json={}).status_code, 401)
        self.assertEqual(self.c.post("/api/sync/comando", json={}).status_code, 401)
        self.assertEqual(self.c.post("/api/sync/transferir", json={}).status_code, 401)

    def test_credenciales_malas_401(self):
        self.assertEqual(self.c.get("/api/sync/estado" + self.q(t="malo")).status_code, 401)
        r = self.c.post("/api/sync/latido" + self.q(t="malo"),
                        json={"dev": A, "nombre": "x", "tipo": "web", "activo": False})
        self.assertEqual(r.status_code, 401)

    def test_no_hay_fallback_admin(self):
        # con admin el resto de la API cae a admin sin credenciales; aqui no
        self.assertEqual(self.c.get("/api/sync/estado?u=").status_code, 401)

    def test_estado_aislado_por_usuario(self):
        self.latido(A, user="ana", activo=True, est=estado())
        r = self.estado_get(user="beto").get_json()
        self.assertIsNone(r["estado"])
        self.assertEqual(r["dispositivos"], [])


class TestLatidoEstado(SyncBase):
    def test_estado_vacio(self):
        r = self.estado_get()
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertIsNone(j["activo"])
        self.assertIsNone(j["estado"])
        self.assertEqual(j["dispositivos"], [])
        self.assertEqual(j["comandos"], [])

    def test_latido_activo_guarda_estado_con_ts_del_servidor(self):
        antes = time.time()
        r = self.latido(A, nombre="Firefox · Linux", activo=True, est=estado(ts=1))
        j = r.get_json()
        self.assertEqual(j["activo"], A)
        self.assertGreaterEqual(j["estado"]["ts"], antes)   # el ts del cliente se ignora
        self.assertEqual(j["estado"]["songId"], "s1")
        self.assertEqual(j["estado"]["cola"], ["s0", "s1", "s2"])
        d = j["dispositivos"][0]
        self.assertEqual((d["dev"], d["nombre"], d["tipo"], d["activo"]), (A, "Firefox · Linux", "web", True))
        # GET estado lo ve igual y no entrega comandos ni registra
        g = self.estado_get().get_json()
        self.assertEqual(g["estado"]["songId"], "s1")
        self.assertEqual(g["activo"], A)

    def test_latido_pasivo_registra_pero_no_toca_estado(self):
        self.latido(A, activo=True, est=estado())
        j = self.latido(B, nombre="Pixel 8", tipo="apk").get_json()
        self.assertEqual(j["activo"], A)
        self.assertEqual({d["dev"] for d in j["dispositivos"]}, {A, B})
        self.assertEqual(j["estado"]["songId"], "s1")

    def test_estado_get_no_registra_dispositivo(self):
        self.estado_get()
        self.assertEqual(self.estado_get().get_json()["dispositivos"], [])

    def test_el_ultimo_activo_gana_y_el_anterior_recibe_soltar(self):
        self.latido(A, activo=True, est=estado("s1"))
        j = self.latido(B, activo=True, est=estado("s9", cola=["s9"], indice=0)).get_json()
        self.assertEqual(j["activo"], B)
        self.assertEqual(j["estado"]["songId"], "s9")
        ja = self.latido(A).get_json()
        self.assertEqual([c["accion"] for c in ja["comandos"]], ["soltar"])
        # entregado una sola vez
        self.assertEqual(self.latido(A).get_json()["comandos"], [])

    def test_desplazado_no_recupera_el_sitio_con_latido_atrasado(self):
        self.latido(A, activo=True, est=estado("s1"))
        self.latido(B, activo=True, est=estado("s9", cola=["s9"], indice=0))
        # A aun no ha leido su soltar y manda otro latido activo
        j = self.latido(A, activo=True, est=estado("s1")).get_json()
        self.assertEqual(j["activo"], B)
        self.assertEqual([c["accion"] for c in j["comandos"]], ["soltar"])
        self.assertEqual(j["estado"]["songId"], "s9")
        # ya con el soltar entregado, si vuelve a reproducir algo nuevo, gana
        j = self.latido(A, activo=True, est=estado("s5", cola=["s5"], indice=0)).get_json()
        self.assertEqual(j["activo"], A)
        self.assertEqual([c["accion"] for c in self.latido(B).get_json()["comandos"]], ["soltar"])

    def test_pausado_no_le_quita_el_sitio_a_otro_activo_vivo(self):
        self.latido(A, activo=True, est=estado("s1"))
        j = self.latido(B, activo=True, est=estado("s9", pausado=True)).get_json()
        self.assertEqual(j["activo"], A)
        self.assertEqual(j["estado"]["songId"], "s1")

    def test_activo_muerto_se_ignora_pero_el_estado_sirve_para_retomar(self):
        self.latido(A, activo=True, est=estado())
        web._sync["ana"]["disp"][A]["visto"] -= web.SYNC_VIVO + 1
        j = self.estado_get().get_json()
        self.assertIsNone(j["activo"])
        self.assertEqual(j["dispositivos"], [])
        self.assertEqual(j["estado"]["songId"], "s1")
        self.assertEqual(j["estado"]["nombre"], A)    # dispositivo que lo dejo

    def _post(self, dev, **extra):
        return self.c.post("/api/sync/latido" + self.q(),
                           json={"dev": dev, "nombre": dev, "tipo": "apk", "activo": True, **extra}).get_json()

    def test_cada_alarga_la_vida_solo_lo_anunciado(self):
        self.assertEqual(self._post(A, estado=estado(), cada=30)["cadaMax"], web.SYNC_CADA_MAX)
        info = web._sync["ana"]["disp"][A]
        info["visto"] -= web.SYNC_VIVO + 20
        j = self.estado_get().get_json()
        self.assertEqual((j["activo"], len(j["dispositivos"])), (A, 1))
        self.assertEqual(self.comando(A, "pause").status_code, 200)
        info["visto"] -= 15
        self.assertIsNone(self.estado_get().get_json()["activo"])
        # sin anunciarlo, o con un valor absurdo, nunca pasa del maximo
        self._post(A, estado=estado())
        self.assertEqual(web._sync["ana"]["disp"][A]["cada"], 0)
        self._post(A, estado=estado(), cada=99999)
        self.assertEqual(web._sync["ana"]["disp"][A]["cada"], web.SYNC_CADA_MAX)
        self._post(A, estado=estado(), cada="x")
        self.assertEqual(web._sync["ana"]["disp"][A]["cada"], 0)

    def test_breve_no_devuelve_la_cola_propia_pero_si_la_de_otro(self):
        j = self._post(A, estado=estado(cola=["a", "b"], indice=0, song="a"), breve=True)
        self.assertNotIn("cola", j["estado"])
        self.assertEqual(j["estado"]["colaN"], 2)
        self.assertEqual(self.estado_get().get_json()["estado"]["cola"], ["a", "b"])
        self.assertNotIn("colaN", self.estado_get().get_json()["estado"])
        j = self._post(B, estado=estado("z", pausado=True, cola=["z"]), breve=True)
        self.assertEqual(j["estado"]["cola"], ["a", "b"])

    def test_sin_cola_se_conserva_la_anterior_del_mismo_dispositivo(self):
        self.latido(A, activo=True, est=estado(cola=["a", "b", "c"], indice=2, song="c"))
        j = self.latido(A, activo=True, est=estado(cola=None, indice=2, song="c", pos=50)).get_json()
        self.assertEqual(j["estado"]["cola"], ["a", "b", "c"])
        self.assertEqual(j["estado"]["posicion"], 50)
        # otro dispositivo sin cola no hereda la de A
        web._sync["ana"]["estado"]["dev"] = A
        j = self.latido(B, activo=True, est=estado(cola=None, indice=0, song="z")).get_json()
        self.assertEqual(j["estado"]["cola"], [])

    def test_latido_pasivo_con_estado_lo_ignora(self):
        j = self.latido(A, activo=False, est=estado()).get_json()
        self.assertIsNone(j["estado"])
        self.assertIsNone(j["activo"])


class TestAjustes(SyncBase):
    URL = "/api/sync/ajustes"

    def cambiar(self, user="ana", **cuerpo):
        return self.c.post(self.URL + self.q(user), json=cuerpo)

    def test_se_guardan_por_cuenta_y_avisan_en_el_latido(self):
        self.assertEqual(self.c.get(self.URL + self.q()).get_json(), {"v": 0, "valores": {}})
        r = self.cambiar(cambios={"estilo": "neon", "radioLargo": 50}).get_json()
        self.assertEqual(r, {"v": 1, "valores": {"estilo": "neon", "radioLargo": 50}})
        self.assertEqual(self.latido(A).get_json()["ajustes"], 1)
        self.assertEqual(self.estado_get().get_json()["ajustes"], 1)
        self.assertEqual(self.c.get(self.URL + self.q("bea")).get_json()["valores"], {})
        # Repetir lo mismo no despierta a los demás aparatos.
        self.assertEqual(self.cambiar(cambios={"estilo": "neon"}).get_json()["v"], 1)
        # Sobreviven a un reinicio.
        web._sync.clear()
        self.assertEqual(self.c.get(self.URL + self.q()).get_json(), r)

    def test_iniciales_solo_rellenan_huecos(self):
        self.cambiar(cambios={"estilo": "neon"})
        r = self.cambiar(iniciales={"estilo": "hifi", "colas": 30}).get_json()
        self.assertEqual(r["valores"], {"estilo": "neon", "colas": 30})

    def test_descarta_lo_desconocido(self):
        r = self.cambiar(cambios={"estilo": "<b>", "colas": False, "radioAuto": 1, "modo": ["dark"], "otro": 1})
        self.assertEqual(r.get_json(), {"v": 0, "valores": {}})
        self.assertEqual(self.cambiar(cambios="x").status_code, 200)
        self.assertEqual(self.c.post(self.URL + self.q(), data="[]").status_code, 400)

    def test_exige_usuario_y_no_acepta_lo_que_no_guarda(self):
        self.assertEqual(self.c.get(self.URL).status_code, 401)
        with patch.object(web, "_ajustes_volcar", side_effect=OSError):
            self.assertEqual(self.cambiar(cambios={"estilo": "neon"}).status_code, 503)
        self.assertEqual(self.c.get(self.URL + self.q()).get_json()["v"], 0)


class TestValidacion(SyncBase):
    def test_dev_invalido(self):
        for dev in ("corto", "x" * 65, "con espacio!", "a/b/c/d/e/f", "", None, 123):
            r = self.c.post("/api/sync/latido" + self.q(),
                            json={"dev": dev, "nombre": "n", "tipo": "web", "activo": False})
            self.assertEqual(r.status_code, 400, dev)

    def test_tipo_invalido(self):
        r = self.c.post("/api/sync/latido" + self.q(), json={"dev": A, "tipo": "tv", "activo": False})
        self.assertEqual(r.status_code, 400)

    def test_cuerpo_no_json_o_no_objeto(self):
        for cuerpo in ("no json", "[1,2]", "null"):
            r = self.c.post("/api/sync/latido" + self.q(), data=cuerpo,
                            content_type="application/json")
            self.assertEqual(r.status_code, 400, cuerpo)

    def test_cuerpo_demasiado_grande(self):
        r = self.c.post("/api/sync/latido" + self.q(), data=b"{" + b" " * (web.SYNC_MAX_BODY + 10) + b"}",
                        content_type="application/json")
        self.assertEqual(r.status_code, 413)

    def test_nombre_se_recorta_a_40(self):
        j = self.latido(A, nombre="N" * 100).get_json()
        self.assertEqual(len(j["dispositivos"][0]["nombre"]), 40)

    def test_cola_maxima_500(self):
        ok = [f"id{i}" for i in range(500)]
        self.assertEqual(self.latido(A, activo=True, est=estado(cola=ok, indice=3)).status_code, 200)
        r = self.latido(A, activo=True, est=estado(cola=ok + ["extra"], indice=3))
        self.assertEqual(r.status_code, 400)

    def test_estado_invalido(self):
        for malo in (estado(song="con espacios y /"), estado(cola=["ok", 5]), estado(cola="no lista"),
                     estado(cola=["a/b c"]), estado(indice=-5), estado(indice="1"), "texto", [1]):
            r = self.latido(A, activo=True, est=malo)
            self.assertEqual(r.status_code, 400, malo)

    def test_numeros_se_acotan(self):
        j = self.latido(A, activo=True, est=estado(pos=-5, volumen=7, duracion="x")).get_json()
        e = j["estado"]
        self.assertEqual((e["posicion"], e["volumen"], e["duracion"]), (0, 1, 0))

    def test_textos_se_recortan(self):
        j = self.latido(A, activo=True, est=estado(titulo="T" * 999, artista=5)).get_json()
        self.assertEqual(len(j["estado"]["titulo"]), 200)
        self.assertEqual(j["estado"]["artista"], "")


class TestComandos(SyncBase):
    def setUp(self):
        super().setUp()
        self.latido(A, activo=True, est=estado())
        self.latido(B, nombre="Mando")

    def test_se_entrega_una_vez_y_en_orden(self):
        self.assertEqual(self.comando(A, "pause").status_code, 200)
        self.assertEqual(self.comando(A, "seek", {"posicion": 42.5}).status_code, 200)
        self.assertEqual(self.comando(A, "volumen", {"valor": 0.3}).status_code, 200)
        cmds = self.latido(A, activo=True, est=estado()).get_json()["comandos"]
        self.assertEqual([c["accion"] for c in cmds], ["pause", "seek", "volumen"])
        self.assertEqual(cmds[1]["args"], {"posicion": 42.5})
        self.assertEqual(cmds[2]["args"], {"valor": 0.3})
        self.assertEqual([c["id"] for c in cmds], sorted(c["id"] for c in cmds))
        self.assertEqual(len({c["id"] for c in cmds}), 3)
        self.assertEqual(self.latido(A, activo=True, est=estado()).get_json()["comandos"], [])

    def test_otro_dispositivo_no_recibe_lo_de_A(self):
        self.comando(A, "next")
        self.assertEqual(self.latido(B).get_json()["comandos"], [])
        self.assertEqual(len(self.latido(A).get_json()["comandos"]), 1)

    def test_estado_get_no_entrega_comandos(self):
        self.comando(A, "next")
        self.assertEqual(self.estado_get().get_json()["comandos"], [])
        self.assertEqual(len(self.latido(A).get_json()["comandos"]), 1)

    def test_todas_las_acciones_validas(self):
        casos = [("play", None), ("pause", None), ("toggle", None), ("next", None), ("prev", None),
                 ("seek", {"posicion": 0}), ("volumen", {"valor": 1}),
                 ("encolar", {"ids": ["x1", "x2"]}), ("siguiente", {"ids": ["x1"]}),
                 ("saltar", {"indice": 3})]
        for accion, args in casos:
            self.assertEqual(self.comando(A, accion, args).status_code, 200, accion)

    def test_accion_fuera_de_whitelist(self):
        for accion in ("tomar", "soltar", "borrar", "", None, 3):
            self.assertEqual(self.comando(A, accion).status_code, 400, accion)

    def test_argumentos_invalidos(self):
        malos = [("seek", None), ("seek", {"posicion": "a"}), ("seek", {"posicion": True}),
                 ("volumen", {"valor": None}), ("volumen", {"valor": "0.5"}),
                 ("encolar", {"ids": []}), ("encolar", {"ids": "x"}), ("encolar", {"ids": ["a b"]}),
                 ("encolar", {"ids": [f"i{n}" for n in range(101)]}),
                 ("saltar", {"indice": -1}), ("saltar", {"indice": 500}), ("saltar", {"indice": 1.5}),
                 ("play", [1])]
        for accion, args in malos:
            self.assertEqual(self.comando(A, accion, args).status_code, 400, (accion, args))

    def test_volumen_y_posicion_se_acotan(self):
        self.comando(A, "volumen", {"valor": 9})
        self.comando(A, "seek", {"posicion": -3})
        cmds = self.latido(A).get_json()["comandos"]
        self.assertEqual(cmds[0]["args"], {"valor": 1})
        self.assertEqual(cmds[1]["args"], {"posicion": 0})

    def test_hacia_invalido_400(self):
        for hacia in ("corto", "x" * 70, None):
            r = self.c.post("/api/sync/comando" + self.q(), json={"hacia": hacia, "accion": "pause"})
            self.assertEqual(r.status_code, 400)

    def test_destino_desconocido_409(self):
        self.assertEqual(self.comando("dev-zzzzzzzz", "pause").status_code, 409)

    def test_destino_de_otro_usuario_409(self):
        self.latido("dev-ajeno-12", user="beto")
        self.assertEqual(self.comando("dev-ajeno-12", "pause", user="ana").status_code, 409)
        self.assertEqual(self.latido("dev-ajeno-12", user="beto").get_json()["comandos"], [])

    def test_destino_muerto_409(self):
        web._sync["ana"]["disp"][A]["visto"] -= web.SYNC_VIVO + 1
        r = self.comando(A, "pause")
        self.assertEqual(r.status_code, 409)

    def test_maximo_50_pendientes(self):
        for _ in range(web.SYNC_MAX_CMDS):
            self.assertEqual(self.comando(A, "next").status_code, 200)
        self.assertEqual(self.comando(A, "next").status_code, 429)
        self.assertEqual(len(self.latido(A).get_json()["comandos"]), web.SYNC_MAX_CMDS)
        self.assertEqual(self.comando(A, "next").status_code, 200)


class TestTransferir(SyncBase):
    def test_transferir_con_posicion_extrapolada(self):
        self.latido(A, activo=True, est=estado(pos=100.0))
        self.latido(B)
        web._sync["ana"]["estado"]["ts"] -= 5          # el estado tiene 5 s
        r = self.transferir(B)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["ok"])
        jb = self.latido(B).get_json()
        tomar = [c for c in jb["comandos"] if c["accion"] == "tomar"]
        self.assertEqual(len(tomar), 1)
        est = tomar[0]["args"]["estado"]
        self.assertAlmostEqual(est["posicion"], 105.0, delta=0.5)
        self.assertEqual(est["cola"], ["s0", "s1", "s2"])
        self.assertEqual(est["indice"], 1)
        self.assertEqual(est["songId"], "s1")
        self.assertFalse(est["pausado"])
        # el activo anterior recibe soltar y el activo es B
        ja = self.latido(A).get_json()
        self.assertEqual([c["accion"] for c in ja["comandos"]], ["soltar"])
        self.assertEqual(ja["activo"], B)
        self.assertEqual(self.estado_get().get_json()["activo"], B)

    def test_pausado_no_extrapola(self):
        self.latido(A, activo=True, est=estado(pos=100.0, pausado=True))
        self.latido(B)
        web._sync["ana"]["estado"]["ts"] -= 30
        self.transferir(B)
        est = [c for c in self.latido(B).get_json()["comandos"] if c["accion"] == "tomar"][0]["args"]["estado"]
        self.assertEqual(est["posicion"], 100.0)
        self.assertTrue(est["pausado"])

    def test_reproducir_aqui_desde_un_dispositivo_pasivo(self):
        self.latido(A, activo=True, est=estado())
        self.latido(B)
        self.transferir(B)                         # B = el que llama
        self.assertEqual([c["accion"] for c in self.latido(B).get_json()["comandos"]], ["tomar"])

    def test_retomar_cuando_el_activo_murio_sin_soltar(self):
        self.latido(A, activo=True, est=estado(pos=100.0))
        self.latido(B)
        web._sync["ana"]["disp"][A]["visto"] -= web.SYNC_VIVO + 1
        web._sync["ana"]["estado"]["ts"] -= 3600
        self.transferir(B)
        jb = self.latido(B).get_json()
        est = jb["comandos"][0]["args"]["estado"]
        self.assertEqual(est["posicion"], 100.0)    # no se extrapola sobre un dispositivo muerto
        # al muerto no se le acumula basura util, pero tampoco da error
        self.assertEqual(jb["activo"], B)

    def test_transferir_al_que_ya_es_activo_no_hace_nada(self):
        self.latido(A, activo=True, est=estado())
        r = self.transferir(A)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.latido(A).get_json()["comandos"], [])

    def test_destino_muerto_409(self):
        self.latido(A, activo=True, est=estado())
        self.latido(B)
        web._sync["ana"]["disp"][B]["visto"] -= web.SYNC_VIVO + 1
        self.assertEqual(self.transferir(B).status_code, 409)
        self.assertEqual(self.transferir("dev-desconocido").status_code, 409)
        self.assertEqual(self.latido(A).get_json()["comandos"], [])   # sin efectos secundarios

    def test_sin_nada_que_transferir_409(self):
        self.latido(A)
        self.assertEqual(self.transferir(A).status_code, 409)

    def test_destino_invalido_400(self):
        self.assertEqual(self.transferir("x").status_code, 400)
        self.assertEqual(self.c.post("/api/sync/transferir" + self.q(), json={}).status_code, 400)

    def test_cadena_A_B_C(self):
        self.latido(A, activo=True, est=estado())
        self.latido(B)
        self.latido(C)
        self.transferir(B)
        self.latido(A)                              # A lee su soltar
        self.latido(B, activo=True, est=estado())  # B arranca
        self.transferir(C)
        self.assertEqual([c["accion"] for c in self.latido(B).get_json()["comandos"]], ["soltar"])
        self.assertEqual(self.latido(C).get_json()["activo"], C)


class TestPersistencia(SyncBase):
    def fichero(self, user="ana"):
        return Path(self.tmp.name) / f"{user}.json"

    def test_se_vuelca_a_disco_con_permisos_0600(self):
        self.latido(A, nombre="PC", activo=True, est=estado())
        f = self.fichero()
        self.assertTrue(f.exists())
        self.assertEqual(oct(f.stat().st_mode & 0o777), "0o600")
        datos = json.loads(f.read_text())
        self.assertEqual(datos["estado"]["songId"], "s1")
        self.assertEqual(datos["estado"]["cola"], ["s0", "s1", "s2"])
        self.assertEqual([p.name for p in Path(self.tmp.name).iterdir()], ["ana.json"])  # sin .tmp

    def test_volcado_limitado_cada_10_s_salvo_cambio_de_tema_o_pausa(self):
        self.latido(A, activo=True, est=estado(pos=1))
        f = self.fichero()
        self.assertEqual(json.loads(f.read_text())["estado"]["posicion"], 1)
        self.latido(A, activo=True, est=estado(pos=3))        # mismo tema, dentro de los 10 s
        self.assertEqual(json.loads(f.read_text())["estado"]["posicion"], 1)
        self.latido(A, activo=True, est=estado(pos=5, pausado=True))   # pausa: se vuelca ya
        self.assertEqual(json.loads(f.read_text())["estado"]["posicion"], 5)
        self.latido(A, activo=True, est=estado(song="s2", pos=0, indice=2))   # cambio de tema
        self.assertEqual(json.loads(f.read_text())["estado"]["songId"], "s2")
        web._sync["ana"]["volcado"] -= web.SYNC_VOLCADO + 1
        self.latido(A, activo=True, est=estado(song="s2", pos=9, indice=2))   # pasados 10 s
        self.assertEqual(json.loads(f.read_text())["estado"]["posicion"], 9)

    def test_se_carga_al_arrancar_sin_dispositivos_ni_comandos(self):
        self.latido(A, activo=True, est=estado(song="s2", indice=2))
        self.comando(A, "next")
        web._sync.clear()                                   # "reinicio" del servicio
        j = self.estado_get().get_json()
        self.assertEqual(j["estado"]["songId"], "s2")
        self.assertEqual(j["estado"]["cola"], ["s0", "s1", "s2"])
        self.assertEqual(j["dispositivos"], [])
        self.assertIsNone(j["activo"])
        self.assertEqual(j["comandos"], [])

    def test_transferir_tras_reinicio_sirve_para_retomar(self):
        self.latido(A, activo=True, est=estado(pos=77.0, pausado=True))
        web._sync.clear()
        self.latido(B)
        self.assertEqual(self.transferir(B).status_code, 200)
        est = self.latido(B).get_json()["comandos"][0]["args"]["estado"]
        self.assertEqual(est["posicion"], 77.0)

    def test_fichero_corrupto_se_ignora(self):
        self.fichero().write_text("{ no es json")
        j = self.estado_get().get_json()
        self.assertIsNone(j["estado"])

    def test_usuarios_en_ficheros_distintos(self):
        self.latido(A, user="ana", activo=True, est=estado(song="sa"))
        self.latido(B, user="beto", activo=True, est=estado(song="sb"))
        self.assertEqual(json.loads(self.fichero("ana").read_text())["estado"]["songId"], "sa")
        self.assertEqual(json.loads(self.fichero("beto").read_text())["estado"]["songId"], "sb")

    def test_dispositivos_olvidados_tras_10_min(self):
        self.latido(A)
        self.latido(B)
        web._sync["ana"]["disp"][A]["visto"] -= web.SYNC_OLVIDO + 1
        self.latido(B)
        self.assertNotIn(A, web._sync["ana"]["disp"])


class TestUiConnect(unittest.TestCase):
    """La UI estatica de Connect existe y esta cableada."""

    def setUp(self):
        self.html = (STATIC / "index.html").read_text()
        self.js = (STATIC / "sync.js").read_text()
        self.css = (STATIC / "style.css").read_text()
        self.player = (STATIC / "player.js").read_text()
        self.app = (STATIC / "app.js").read_text()

    def test_html_tiene_selector_y_avisos(self):
        for ident in ("btn-devices", "np-devices", "devices-pop", "sync-resume", "sync-autoplay", "p-remote"):
            self.assertIn(f'id="{ident}"', self.html)
        self.assertIn(f'src="/static/{web_session.VERSION}/app.js"', self.html)

    def test_js_usa_endpoints_y_polling_de_la_spec(self):
        for ruta in ("/api/sync/latido", "/api/sync/estado", "/api/sync/comando", "/api/sync/transferir"):
            self.assertIn(ruta, self.js)
        self.assertIn("BroadcastChannel", self.js)
        self.assertIn("musiquita-sync", self.js)
        self.assertIn("visibilitychange", self.js)
        self.assertIn("sessionStorage", self.js)
        self.assertRegex(self.js, r"2000")
        self.assertRegex(self.js, r"10000")

    def test_app_arranca_sync_y_player_expone_ganchos(self):
        self.assertIn('import("./sync.js")', self.app)
        for nombre in ("setRemote", "adoptQueue", "onBeforeLocalPlay", "currentSeconds", "durationSeconds"):
            self.assertIn(f"export function {nombre}", self.player)

    def test_css_con_hoja_inferior_movil_y_sin_degradados_en_titulos(self):
        self.assertIn(".devices-pop", self.css)
        bloque = self.css[self.css.index(".devices-pop"):]
        self.assertRegex(bloque, r"@media \(max-width: 820px\)")
        self.assertNotRegex(self.css[self.css.index("/* connect"):], r"(font-weight:\s*[7-9]00|\bbold\b)")

    def test_sw_sin_cachear_api_sync(self):
        sw = (STATIC / "sw.js").read_text()
        self.assertIn('"/api/"', sw)

    def test_sin_textos_crudos_en_ui(self):
        # los errores del backend nunca se pintan tal cual
        self.assertNotRegex(self.js, r"toast\(\s*(e|err|error)\.message\s*\)")
        self.assertNotIn("HTTP ", self.js.replace("// HTTP", ""))


if __name__ == "__main__":
    unittest.main()
