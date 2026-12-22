"""Asistente "Importar musica" (2026-12-06): enlace de cuenta de YouTube Music por OAuth device flow."""
import json
import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

WEB_DIR = os.environ.get("YTM_WEB_DIR", os.environ.get("YTM_DIR", str(__import__("pathlib").Path(__file__).resolve().parent.parent)))
sys.path.insert(0, WEB_DIR)
import cuentayt  # noqa: E402
import porusuario  # noqa: E402
import web  # noqa: E402
import web_session  # noqa: E402

STATIC = Path(WEB_DIR) / "static"
TOKEN = {"scope": "https://www.googleapis.com/auth/youtube", "token_type": "Bearer",
         "access_token": "AT", "refresh_token": "RT", "expires_at": 9999999999, "expires_in": 3600}
GOOGLE = {"device_code": "DEV", "user_code": "ABC-DEF-GHI", "verification_url": "https://www.google.com/device",
          "expires_in": 1800, "interval": 5}


class Base(unittest.TestCase):
    COLA_FALSA = True

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.etc = Path(self.tmp.name)
        (self.etc / "cuentas").mkdir()
        self.patches = [
            patch.object(porusuario, "ALIAS", {"legacy": porusuario.ADMIN}),
            patch.object(cuentayt, "ETC", self.etc),
            patch.object(cuentayt, "GOOGLE_ENV", self.etc / "google-oauth.env"),
            patch.object(web, "usuario_verificado", side_effect=self.verificar),
            patch.object(web, "IMPORTAR_DIR", self.etc / "imp"),
        ]
        if self.COLA_FALSA:
            self.patches.append(patch.object(web, "cola", web.queue.Queue()))
        for p in self.patches:
            p.start()
        web._flujos.clear()
        with web.trabajos_lock:
            web.trabajos.clear()
        self.c = web.app.test_client()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        web._flujos.clear()
        with web.trabajos_lock:
            web.trabajos.clear()
        self.tmp.cleanup()

    @staticmethod
    def verificar():
        u = web.request.args.get("u")
        return u if u in ("admin", "alice", "Alice", "legacy", "Mal.Nombre") else None

    def configurar(self):
        (self.etc / "google-oauth.env").write_text("GOOGLE_CLIENT_ID=id.apps\nGOOGLE_CLIENT_SECRET='sec'\n")

    Q = "?u=alice&t=tok&s=sal"


class TestCredencialesYAuth(Base):
    def test_credenciales_google(self):
        self.assertIsNone(cuentayt.credenciales_google())
        (self.etc / "google-oauth.env").write_text("# c\nGOOGLE_CLIENT_ID=\nGOOGLE_CLIENT_SECRET=\n")
        self.assertIsNone(cuentayt.credenciales_google())
        self.configurar()
        self.assertEqual(cuentayt.credenciales_google(), ("id.apps", "sec"))

    def test_es_oauth_y_abrir(self):
        cook = self.etc / "c.json"
        cook.write_text(json.dumps({"Cookie": "x"}))
        tok = self.etc / "t.json"
        tok.write_text(json.dumps(TOKEN))
        self.assertFalse(cuentayt.es_oauth(cook))
        self.assertTrue(cuentayt.es_oauth(tok))
        with patch("ytmusicapi.YTMusic") as yt:
            cuentayt.abrir(cook)
            yt.assert_called_with(str(cook))
        with self.assertRaises(RuntimeError):           # token OAuth sin credenciales de Google
            cuentayt.abrir(tok)
        self.configurar()
        self.assertIsInstance(cuentayt.abrir(tok), cuentayt.YTDataAPI)   # OAuth ya no va por ytmusicapi

    def test_consultar_flujo(self):
        self.configurar()
        casos = [({"error": "authorization_pending"}, "esperando"), ({"error": "slow_down"}, "lento"),
                 ({"error": "access_denied"}, "denegado"), ({"error": "expired_token"}, "caducado"),
                 ({"error": "otra"}, "error")]
        for raw, esperado in casos:
            with patch.object(cuentayt, "_oauth") as o:
                o.return_value.token_from_code.return_value = raw
                self.assertEqual(cuentayt.consultar_flujo("D")[0], esperado, raw)
        with patch.object(cuentayt, "_oauth") as o:
            o.return_value.token_from_code.return_value = {"access_token": "a", "refresh_token": "r", "expires_in": 3600,
                                                            "scope": "s", "token_type": "Bearer"}
            res, tok = cuentayt.consultar_flujo("D")
        self.assertEqual(res, "ok")
        self.assertEqual(set(tok), {"scope", "token_type", "access_token", "refresh_token", "expires_at", "expires_in"})

    def test_guardar_cuenta_600_en_oauth_y_backup(self):
        cuentayt.guardar_cuenta("alice", TOKEN)
        f = self.etc / "oauth" / "alice.json"
        self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(f.parent.stat().st_mode), 0o700)
        self.assertFalse((self.etc / "cuentas" / "alice.json").exists())   # las cookies no se tocan
        self.assertFalse((self.etc / "auth-alice.json").exists())
        copia = cuentayt.guardar_cuenta("alice", dict(TOKEN, refresh_token="R2"))
        self.assertTrue(copia and Path(copia).exists())
        self.assertEqual(json.loads(Path(copia).read_text())["refresh_token"], "RT")
        self.assertEqual(json.loads(f.read_text())["refresh_token"], "R2")
        for malo in ("../x", "A B"):
            with self.assertRaises(ValueError):
                cuentayt.guardar_cuenta(malo, TOKEN)

    def test_guardar_navidrome(self):
        cuentayt.guardar_navidrome("alice", "http://127.0.0.1:4533", "alice", "sal", "tok")
        f = self.etc / "navidrome-alice.env"
        self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)
        self.assertIn("NAVIDROME_TOKEN=tok", f.read_text())
        with self.assertRaises(ValueError):
            cuentayt.guardar_navidrome("alice", "http://x", "alice\nX=1", "s", "t")


class TestEndpoints(Base):
    def test_sin_credenciales_401(self):
        for m, url in (("get", "/api/cuenta-yt/estado"), ("post", "/api/cuenta-yt/iniciar"),
                       ("post", "/api/cuenta-yt/importar")):
            self.assertEqual(getattr(self.c, m)(url).status_code, 401, url)
        self.assertEqual(self.c.get("/api/cuenta-yt/estado?u=hacker&t=x&s=y").status_code, 401)

    def test_admin_puede_iniciar_y_reemplazar(self):
        self.configurar()
        (self.etc / "auth.json").write_text(json.dumps({"Cookie": "x"}))
        for u in ("admin", "legacy"):
            r = self.c.post(f"/api/cuenta-yt/iniciar?u={u}&t=x&s=y")      # ya conectada: pide reemplazar
            self.assertEqual(r.status_code, 409)
            self.assertTrue(r.get_json()["puede_reemplazar"])
        with patch.object(cuentayt, "iniciar_flujo", return_value=GOOGLE):
            r = self.c.post("/api/cuenta-yt/iniciar?u=admin&t=x&s=y", json={"reemplazar": True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["user_code"], "ABC-DEF-GHI")

    def test_admin_estado_puede_reemplazar(self):
        r = self.c.get("/api/cuenta-yt/estado?u=admin&t=x&s=y")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["puede_reemplazar"])

    def test_admin_guardar_oauth_va_a_oauth_y_no_toca_auth_json(self):
        self.configurar()
        auth = self.etc / "auth.json"
        auth.write_text(json.dumps({"Cookie": "vieja"}))
        with patch.object(cuentayt, "iniciar_flujo", return_value=GOOGLE):
            self.c.post("/api/cuenta-yt/iniciar?u=admin&t=x&s=y", json={"reemplazar": True})
        web._flujos["admin"]["proxima"] = 0
        web._api["yt"] = object()
        with patch.object(cuentayt, "consultar_flujo", return_value=("ok", dict(TOKEN))), \
             patch.object(cuentayt, "guardar_navidrome", side_effect=AssertionError("admin no")):
            e = self.c.get("/api/cuenta-yt/estado?u=admin&t=x&s=y").get_json()
        self.assertEqual(e["estado"], "conectada")
        self.assertEqual(json.loads(auth.read_text()), {"Cookie": "vieja"})     # cookies intactas
        self.assertFalse(list(self.etc.glob("auth.json.bak-*")))
        tok = self.etc / "oauth" / "admin.json"
        self.assertEqual(json.loads(tok.read_text())["refresh_token"], "RT")
        self.assertEqual(stat.S_IMODE(tok.stat().st_mode), 0o600)
        self.assertFalse(list((self.etc / "oauth").glob("*.tmp")))
        self.assertFalse((self.etc / "cuentas" / "admin.json").exists())
        self.assertIsNotNone(web._api["yt"])                # la API principal no se reabre
        with web.trabajos_lock:
            self.assertTrue(all("YTM_CUENTA" not in t["env"] for t in web.trabajos))

    def test_api_principal_usa_cuentayt_abrir(self):
        auth = self.etc / "auth.json"
        auth.write_text(json.dumps(TOKEN))
        with patch.object(web, "AUTH", auth), patch.object(cuentayt, "abrir", return_value="CLI") as ab:
            web._api["yt"] = None
            self.assertEqual(web.api(), "CLI")
        ab.assert_called_once_with(auth)
        web._api["yt"] = None

    def test_nombre_no_compatible(self):
        self.configurar()
        self.assertEqual(self.c.post("/api/cuenta-yt/iniciar?u=Mal.Nombre&t=x&s=y").status_code, 400)

    def test_sin_google_env_503_y_estado_no_configurado(self):
        r = self.c.post("/api/cuenta-yt/iniciar" + self.Q)
        self.assertEqual(r.status_code, 503)
        self.assertIn("Pendiente de configurar por el administrador", r.get_json()["error"])
        e = self.c.get("/api/cuenta-yt/estado" + self.Q).get_json()
        self.assertEqual((e["configurado"], e["conectada"], e["estado"]), (False, False, "nada"))

    def test_flujo_completo(self):
        self.configurar()
        with patch.object(cuentayt, "iniciar_flujo", return_value=GOOGLE):
            r = self.c.post("/api/cuenta-yt/iniciar" + self.Q)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["user_code"], "ABC-DEF-GHI")
        # aun no toca consultar (intervalo): sigue esperando sin llamar a Google
        with patch.object(cuentayt, "consultar_flujo", side_effect=AssertionError("pronto")):
            e = self.c.get("/api/cuenta-yt/estado" + self.Q).get_json()
        self.assertEqual(e["estado"], "esperando")
        self.assertEqual(e["user_code"], "ABC-DEF-GHI")
        web._flujos["alice"]["proxima"] = 0
        with patch.object(cuentayt, "consultar_flujo", return_value=("esperando", None)):
            self.assertEqual(self.c.get("/api/cuenta-yt/estado" + self.Q).get_json()["estado"], "esperando")
        web._flujos["alice"]["proxima"] = 0
        with patch.object(cuentayt, "consultar_flujo", return_value=("ok", dict(TOKEN))):
            e = self.c.get("/api/cuenta-yt/estado" + self.Q).get_json()
        self.assertEqual(e["estado"], "conectada")
        self.assertEqual(len(e["trabajos"]), 2)
        self.assertEqual(stat.S_IMODE((self.etc / "oauth" / "alice.json").stat().st_mode), 0o600)
        self.assertIn("NAVIDROME_USER=alice", (self.etc / "navidrome-alice.env").read_text())
        with web.trabajos_lock:
            cmds = sorted((t["cmd"][0], t["env"]["YTM_CUENTA"], t["importar"], t["sin_total"]) for t in web.trabajos)
        self.assertEqual(cmds, [("megusta", "alice", True, True), ("sincronizar", "alice", True, True)])
        # y a partir de ahi "conectada"
        self.assertTrue(self.c.get("/api/cuenta-yt/estado" + self.Q).get_json()["conectada"])

    def test_denegado_y_error(self):
        self.configurar()
        for res, dato in (("denegado", None), ("caducado", None), ("error", "boom")):
            with patch.object(cuentayt, "iniciar_flujo", return_value=GOOGLE):
                self.c.post("/api/cuenta-yt/iniciar" + self.Q)
            web._flujos["alice"]["proxima"] = 0
            with patch.object(cuentayt, "consultar_flujo", return_value=(res, dato)):
                e = self.c.get("/api/cuenta-yt/estado" + self.Q).get_json()
            self.assertEqual(e["estado"], res)
            self.assertFalse((self.etc / "oauth" / "alice.json").exists())
            self.assertNotIn("alice", web._flujos)

    def test_ya_conectada_pide_reemplazar(self):
        self.configurar()
        cuentayt.guardar_cuenta("alice", TOKEN)
        r = self.c.post("/api/cuenta-yt/iniciar" + self.Q)
        self.assertEqual(r.status_code, 409)
        self.assertTrue(r.get_json()["puede_reemplazar"])
        with patch.object(cuentayt, "iniciar_flujo", return_value=GOOGLE):
            r = self.c.post("/api/cuenta-yt/iniciar" + self.Q, json={"reemplazar": True})
        self.assertEqual(r.status_code, 200)

    def test_iniciar_dos_veces_reutiliza_codigo(self):
        self.configurar()
        with patch.object(cuentayt, "iniciar_flujo", return_value=GOOGLE) as f:
            self.c.post("/api/cuenta-yt/iniciar" + self.Q)
            self.c.post("/api/cuenta-yt/iniciar" + self.Q)
        self.assertEqual(f.call_count, 1)

    def test_google_caido_502(self):
        self.configurar()
        with patch.object(cuentayt, "iniciar_flujo", side_effect=RuntimeError("Google no responde")):
            self.assertEqual(self.c.post("/api/cuenta-yt/iniciar" + self.Q).status_code, 502)

    def test_importar_de_nuevo(self):
        self.assertEqual(self.c.post("/api/cuenta-yt/importar" + self.Q).status_code, 409)
        cuentayt.guardar_cuenta("alice", TOKEN)
        r = self.c.post("/api/cuenta-yt/importar" + self.Q)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.get_json()["trabajos"]), 2)
        self.assertTrue((self.etc / "navidrome-alice.env").exists())


class TestTrabajadorCuenta(Base):
    COLA_FALSA = False      # aqui hace falta la cola real: el hilo trabajador ya espera en ella

    def test_cmd_y_env_propios(self):
        d = tempfile.mkdtemp()
        script = Path(d) / "fake"
        script.write_text("#!/bin/sh\necho \"cuenta=$YTM_CUENTA args=$*\"\n")
        script.chmod(0o755)
        with patch.object(web, "YTM_IMPORT", str(script)), web.app.app_context():
            web.encolar("sincronizar", "cuenta:zz:sincronizar", {"titulo": "t"}, id_trabajo="yt-zz-1",
                        importar=True, cmd=["sincronizar"], env={"YTM_CUENTA": "zz"}, sin_total=True)
            t = None
            for _ in range(100):
                with web.trabajos_lock:
                    t = web.trabajos[0]
                    if t["estado"] in ("listo", "error"):
                        break
                time.sleep(0.1)
        self.assertEqual(t["estado"], "listo")
        self.assertEqual(t["ultima"], "cuenta=zz args=sincronizar")


class TestUi(unittest.TestCase):
    def test_estaticos(self):
        app = (STATIC / "app.js").read_text()
        api = (STATIC / "api.js").read_text()
        css = (STATIC / "style.css").read_text()
        for token in ("openImportModal", "Pendiente de configurar por el administrador", "exportify.net",
                      "Pegar enlace", "Spotify completo", "Conectar YouTube Music", "home-open-import",
                      "primeros 100 temas", "watchCuentaJobs"):
            self.assertIn(token, app, token)
        for token in ("/api/cuenta-yt/estado", "/api/cuenta-yt/iniciar", "/api/cuenta-yt/importar"):
            self.assertIn(token, api, token)
        self.assertIn(".imp-code", css)
        self.assertNotIn("background-clip: text", css)
        self.assertIn(f"musiquita-shell-{web_session.VERSION}", (STATIC / "sw.js").read_text())

    def test_welcome_abre_el_asistente(self):
        app = (STATIC / "app.js").read_text()
        i = app.index('id="welcome-go"')
        self.assertIn("openImportModal();", app[app.index('getElementById("welcome-go")'):][:200])
        self.assertGreater(i, 0)
