"""Biblioteca por cuenta en Musiquita web: admin no ve lo de Alice (Navidrome da todas las bibliotecas a los admin)."""
import errno, sqlite3, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, __import__("os").environ.get("YTM_DIR", str(__import__("pathlib").Path(__file__).resolve().parent.parent)))
import porusuario  # noqa: E402
import web  # noqa: E402


class TestBibliotecaPorCuenta(unittest.TestCase):
    def setUp(self):
        self._alias = dict(porusuario.ALIAS)
        self._admin_lib = web.ADMIN_LIBRARY_PATH
        self._folder_id = web.BIBLIOTECA_COMUN_ID
        porusuario.ALIAS = {"legacy": porusuario.ADMIN}
        web.ADMIN_LIBRARY_PATH = str(web.MUSICA)
        web.BIBLIOTECA_COMUN_ID = "1"

    def tearDown(self):
        porusuario.ALIAS = self._alias
        web.ADMIN_LIBRARY_PATH = self._admin_lib
        web.BIBLIOTECA_COMUN_ID = self._folder_id

    def test_proxy_fuerza_comun_para_admin(self):
        p = web.forzar_biblioteca_comun("getAlbumList2.view", [("u", "admin"), ("type", "newest")])
        self.assertIn(("musicFolderId", "1"), p)
        p = web.forzar_biblioteca_comun("search3", [("u", "legacy"), ("query", "x")])
        self.assertIn(("musicFolderId", "1"), p)

    def test_proxy_no_toca_a_alice_ni_otros_endpoints_ni_peticion_explicita(self):
        self.assertEqual(web.forzar_biblioteca_comun("getAlbumList2", [("u", "alice")]), [("u", "alice")])
        self.assertEqual(web.forzar_biblioteca_comun("stream.view", [("u", "admin")]), [("u", "admin")])
        self.assertEqual(web.forzar_biblioteca_comun("getAlbumList2", [("u", "admin"), ("musicFolderId", "2")]),
                         [("u", "admin"), ("musicFolderId", "2")])

    def test_proxy_llega_a_navidrome_con_musicfolderid(self):
        resp = mock.Mock(status_code=200, headers={"content-type": "application/json"}, content=b"{}")
        with mock.patch.object(web.requests, "request", return_value=resp) as req:
            web.app.test_client().get("/rest/getAlbumList2.view?u=admin&type=newest")
            self.assertIn(("musicFolderId", "1"), req.call_args.kwargs["params"])
            web.app.test_client().get("/rest/getAlbumList2.view?u=alice&type=newest")
            self.assertNotIn("musicFolderId", [k for k, _ in req.call_args.kwargs["params"]])

    def test_filtro_bibliotecas_en_sql(self):
        con = sqlite3.connect(":memory:")
        con.executescript("""create table library(id integer primary key, path text);
          insert into library values(1,'%s'),(2,'/music/alice');
          create table user(id text, user_name text); insert into user values('u1','admin'),('u2','alice');
          create table user_library(user_id text, library_id int);
          insert into user_library values('u1',1),('u2',1),('u2',2);
          create table media_file(title text, library_id int);
          insert into media_file values('comun',1),('de alice',2);""" % web.MUSICA)
        def ver(u):
            sql, par = web.filtro_bibliotecas(u)
            return sorted(t for (t,) in con.execute("select title from media_file where 1=1" + sql, par))
        self.assertEqual(ver("admin"), ["comun"])
        self.assertEqual(ver("alice"), ["comun", "de alice"])

    def test_ids_descargados_suma_indice_de_la_cuenta(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d) / "index.tsv"; base.write_text("a\t/x\n")
            (Path(d) / "index-alice.tsv").write_text("b\t/y\n")
            with mock.patch.object(web, "INDEX", base):
                self.assertEqual(web.ids_descargados("admin"), {"a"})
                self.assertEqual(web.ids_descargados("alice"), {"a", "b"})

    def test_papelera_acepta_biblioteca_de_cuenta(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d).resolve(); com, alice, pap = d / "biblioteca", d / "alice", d / "pap"
            f = alice / "A" / "B" / "t.opus"; f.parent.mkdir(parents=True); f.write_text("x")
            ajeno = d / "otro" / "t.opus"; ajeno.parent.mkdir(); ajeno.write_text("x")
            com.mkdir()
            with mock.patch.object(web, "MUSICA", com), mock.patch.object(web, "PAPELERA", pap), \
                 mock.patch.object(web, "raices_bibliotecas", return_value=[com, alice]):
                self.assertTrue(web.a_papelera(str(f), "s"))
                self.assertFalse(web.a_papelera(str(ajeno), "s"))
            self.assertTrue((pap / "s" / "alice" / "A" / "B" / "t.opus").exists())
            self.assertTrue(ajeno.exists() and not alice.joinpath("A").exists())


    def test_papelera_en_otro_sistema_de_ficheros(self):
        """Biblioteca en ZFS y papelera en NFS: rename() da EXDEV y hay que copiar + borrar."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d).resolve(); com, pap = d / "biblioteca", d / "pap"
            f = com / "A" / "t.opus"; f.parent.mkdir(parents=True); f.write_text("audio")
            exdev = OSError(errno.EXDEV, "Invalid cross-device link")
            with mock.patch.object(web, "MUSICA", com), mock.patch.object(web, "PAPELERA", pap), \
                 mock.patch.object(web, "raices_bibliotecas", return_value=[com]), \
                 mock.patch("os.rename", side_effect=exdev):
                self.assertTrue(web.a_papelera(str(f), "s"))
            self.assertEqual((pap / "s" / "A" / "t.opus").read_text(), "audio")
            self.assertFalse(f.exists())

if __name__ == "__main__":
    unittest.main()
