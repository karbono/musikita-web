import importlib.machinery
import importlib.util
import json
import sqlite3
from pathlib import Path

_l = importlib.machinery.SourceFileLoader("mixes", str(Path(__file__).resolve().parent.parent / "bin" / "ytm-mixes"))
_s = importlib.util.spec_from_loader("mixes", _l)
mixes = importlib.util.module_from_spec(_s)
_l.exec_module(mixes)


def test_genero_del_tema_manda_sobre_el_del_artista():
    assert mixes.genero_final("Ella (Remix)", "Electronic", "Urbano latino") == "reggaeton"
    # iTunes llama Dance a casi todo el pop de fiesta: no es electrónica
    assert mixes.genero_final("Pizza", "Pop", "Dance") == "pop"


def test_electronica_corta_y_coherente():
    assert mixes.genero_final("Haciendo na", "Electronic", "Pop") == "pop"
    assert mixes.genero_final("Qué Prefieres?", "Electronic", "") == "otros"
    assert mixes.genero_final("WELCOME", "Electronic", None) == "electronica"
    assert mixes.genero_final("Barranquilla", "Electronic", "Dance") == "electronica"
    assert mixes.genero_final("DE JUERGA", "Pop", "Dance") == "pop"
    assert mixes.genero_final("All I Want", "Rock", "Dance") == "rock"
    assert mixes.genero_final("Sun Go Down", "Electronic", "Afro-house") == "electronica"
    assert mixes.genero_final("Loco", "Pop", "Afro-beat") == "afrobeats"
    assert mixes.genero_final("HARDTECHAZO", "Soul", "") == "electronica"
    assert mixes.genero_final("RHYTHM IS A DANCER HYPERTECHNO", "Electronic", "") == "electronica"
    assert mixes.genero_final("BEST AFRO HOUSE VIBE", "Afrobeats", "") == "electronica"
    assert mixes.genero_final("Our House", "Pop", "") == "pop"
    # Ambiental con tag de clásica: Tranquila, no el mix de electrónica.
    assert mixes.genero_final("Needed Love", "Classical", "Ambient") == "clasica"
    assert mixes.genero_final("Night Walk", "Classical", "Downtempo") == "clasica"
    assert mixes.genero_final("Moonlight", "Classical", "Electrónica") == "clasica"
    assert mixes.genero_final("secrets", "Classical", "Electronic") == "clasica"
    assert mixes.genero_final("i think i love you", "Trap", "Ambient") == "clasica"
    assert mixes.genero_final("Weightless", "Electronic", "House") == "electronica"
    assert mixes.genero_final("Ascend", "Classical", "House") == "electronica"
    assert mixes.genero_final("Api", "Electronic", "Trance") == "electronica"


def test_generico_no_pisa_un_tag_concreto():
    assert mixes.genero_final("La Bachata", "Flamenco", "Pop en español") == "flamenco"
    assert mixes.genero_final("La Perla", "Latin", "Pop") == "pop"


def test_pistas_del_titulo():
    assert mixes.genero_final("Odiarte (Bachata Version)", "Electronic", None) == "bachata"
    assert mixes.genero_final("Party Beach (House Mix)", "Pop", None) == "electronica"
    assert mixes.genero_final("NI**AS IN PARIS (TECHNO)", "Hip-Hop", None) == "electronica"
    assert mixes.genero_final("Our House", "Pop", None) == "pop"


def test_mismo_tema_es_estricto():
    item = {"artistName": "Boza & Beéle", "trackName": "Ella (feat. X)"}
    assert mixes.mismo_tema("Boza • Lunay", "Ella", item)
    assert not mixes.mismo_tema("Boza", "Ella (Remix)", item)
    assert not mixes.mismo_tema("Dosh", "Dime", {"artistName": "BEA1991", "trackName": "Dime"})
    assert mixes.mismo_tema("Natos y Waor", "Hola", {"artistName": "Natos y Waor", "trackName": "Hola"})


def test_adornos_no_come_palabras_que_empiezan_igual():
    assert mixes._titulo("Hola (Contigo)") != mixes._titulo("Hola (Concierto)")
    assert mixes._titulo("Hola (feat. X)") == mixes._titulo("Hola")


def _tema(artista, n):
    return {"ruta": f"{artista}/{n}", "artista": artista, "clave": f"{artista}|{n}"}


def test_elegir_limita_por_artista_y_quita_duplicados():
    temas = [_tema("a", n) for n in range(40)] + [_tema(f"b{n}", 0) for n in range(60)]
    elegidos = mixes.elegir(temas + temas, "s")
    assert len(elegidos) == 50 and len({t["clave"] for t in elegidos}) == 50
    assert sum(t["artista"] == "a" for t in elegidos) <= 3
    assert len(mixes.elegir([_tema("a", n) for n in range(40)], "s")) == 25


def test_reglas_filtran_biblioteca_y_vacio_no_casa_con_todo():
    r = mixes.reglas(1, "Mix: X", "x", [])
    assert r["all"] == [{"is": {"library_id": 1}}, {"any": [{"is": {"filepath": ""}}]}]


def test_main_solo_biblioteca_principal(tmp_path, monkeypatch):
    musica = tmp_path / "musica"
    (musica / "Playlists").mkdir(parents=True)
    nsp = musica / "Playlists" / "Mix - Electronica.nsp"
    nsp.write_text("{}")
    db = tmp_path / "navidrome.db"
    nav = sqlite3.connect(db)
    nav.execute("CREATE TABLE library(id INTEGER, path TEXT)")
    nav.execute("CREATE TABLE media_file(path, artist, title, tags, missing, library_id, created_at)")
    nav.execute("INSERT INTO library VALUES(1,?)", (str(musica),))
    tag = json.dumps({"genre": [{"value": "Electronic"}]})
    nav.executemany("INSERT INTO media_file VALUES(?,?,?,?,0,?,0)",
                    [("a.opus", "A", "uno", tag, 1), ("b.opus", "B", "dos", tag, 2)])
    nav.commit()
    nav.close()
    monkeypatch.setattr(mixes.config, "MUSIC_DIR", musica)
    monkeypatch.setattr(mixes.config, "has_navidrome_db", lambda *_: True)
    monkeypatch.setattr(mixes.rec, "NAVIDROME", f"file:{db}?mode=ro")
    monkeypatch.setattr(mixes.rec, "abrir", lambda: sqlite3.connect(tmp_path / "e.db"))
    assert mixes.main(["--max", "0"]) == 0
    datos = json.loads(nsp.read_text())
    assert datos["all"][1]["any"] == [{"is": {"filepath": "a.opus"}}]
    assert list((musica / "Playlists").iterdir()) == [nsp]


def test_varias_bibliotecas_sin_coincidencia_no_mezcla(tmp_path, monkeypatch):
    nav = sqlite3.connect(":memory:")
    nav.execute("CREATE TABLE library(id INTEGER, path TEXT)")
    nav.executemany("INSERT INTO library VALUES(?,?)", [(1, "/a"), (2, "/b")])
    monkeypatch.setattr(mixes.config, "MUSIC_DIR", tmp_path)
    assert mixes.biblioteca(nav) == (None, [])
