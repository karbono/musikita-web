import sqlite3
from datetime import datetime
from unittest.mock import patch

import web


def test_recuerdos_por_usuario_y_calendario(tmp_path):
    ruta = tmp_path / "escuchas.db"
    with sqlite3.connect(ruta) as db:
        db.execute("CREATE TABLE escuchas(ts, usuario, artistas, titulo)")
        db.execute("INSERT INTO escuchas VALUES(1e80,'ana','X','Corrupta')")
        for dia, user in [("2026-03-01", "ana"), ("2026-03-01", "ana"), ("2026-02-28", "ana"),
                          ("2025-03-01", "ana"), ("2024-03-02", "ana"), ("2026-03-02", "ana"),
                          ("2026-03-01", "otro")]:
            db.execute("INSERT INTO escuchas VALUES(?,?,?,?)",
                       (datetime.fromisoformat(dia).timestamp(), user, "A • B", "Uno"))
    cliente = web.app.test_client()
    url = "/api/recuerdos?fecha=2026-03-01"
    with patch.object(web, "usuario_verificado", return_value=None):
        assert cliente.get(url).status_code == 401
    with patch.object(web, "usuario_verificado", return_value="ana"), patch.object(web, "ESCUCHAS", ruta):
        assert cliente.get("/api/recuerdos?fecha=2026-02-29").status_code == 400
        r = cliente.get(url)
        assert r.cache_control.no_store
        datos = r.get_json()
        assert datos["mes"]["escuchas"] == 2
        assert datos["anio"]["dias"] == 2
        assert datos["anio"]["escuchas"] == 3
        assert datos["efemerides"]["escuchas"] == 1
        assert datos["mes"]["temas"] == [{"artista": "A • B", "titulo": "Uno", "veces": 2}]
        assert len(datos["mes"]["artistas"]) == 2
        with sqlite3.connect(ruta) as db:
            db.execute("ALTER TABLE escuchas RENAME COLUMN usuario TO antiguo")
        assert cliente.get(url).get_json()["anio"]["escuchas"] == 0
