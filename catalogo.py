"""Consultas de la web. Catálogo e historial en modo de solo lectura."""
import random
import sqlite3
import time
from collections import Counter, deque
from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import abort, g, jsonify, request
import requests

import config
import porusuario

LOCAL_TZ = config.local_tz()
DAY = 86400
MOODS = {
    "calma": {"clasica", "soul", "jazz", "folk", "indie", "flamenco"},
    "energia": {"rock", "rap", "trap", "metal", "punk", "electronica"},
    "baile": {"pop", "salsa", "reggaeton", "latino", "merengue", "bachata", "afrobeats", "cumbia"},
}


def principal(artist):
    return " ".join((artist or "").split("•", 1)[0].split())


def key(artist, title):
    return principal(artist).casefold(), (title or "").strip().casefold()


def tag(raw, fallback=""):
    name = (raw or "").strip().casefold() or (fallback or "").strip().casefold() or "otros"
    return {"electrónica": "electronica", "clásica": "clasica", "reggaetón": "reggaeton"}.get(name, name)


def source(nav, user, scope, genres, ids=None):
    """El mismo ámbito de lectura para listas, sesiones, estadísticas y mezclas."""
    where, params = scope(user, col="m.library_id")
    if ids is not None:
        where += " AND m.id IN (" + ",".join("?" for _ in ids) + ")"
        params = (*params, *ids)
    nav.create_function("mk_genre", 2, lambda raw, artist:
                        tag(raw, genres.get(principal(artist).casefold())), deterministic=True)
    nav.create_function("mk_fold", 1, lambda x: (x or "").casefold(), deterministic=True)
    sql = """
        SELECT m.id, coalesce(m.title,'') AS title, coalesce(m.artist,'') AS artist,
               m.artist_id AS artistId, m.album, m.album_id AS albumId, m.album_artist AS albumArtist,
               m.duration, coalesce(m.year,0) AS year, mk_genre(m.genre,m.artist) AS genre,
               coalesce(m.bit_rate,0) AS bitrate, coalesce(m.bpm,0) AS bpm,
               CASE WHEN lower(m.suffix) IN ('flac','alac','wav','aiff','ape')
                    THEN 'lossless' ELSE 'compressed' END AS quality,
               coalesce(unixepoch(m.created_at),0) AS added, coalesce(a.play_count,0) AS plays,
               coalesce(unixepoch(a.play_date),0) AS last, coalesce(a.starred,0) AS starred
        FROM media_file m
        LEFT JOIN annotation a ON a.item_id=m.id AND a.item_type='media_file'
            AND a.user_id=(SELECT id FROM user WHERE lower(user_name)=?)
        WHERE m.missing=0
    """ + where
    return sql, (user, *params)


def tracks(cursor):
    columns = [c[0] for c in cursor.description]
    for row in cursor:
        song = dict(zip(columns, row))
        song["coverArt"] = "al-" + song["albumId"] if song["albumId"] else song["id"]
        song["duration"] = round(song["duration"] or 0)
        song["starred"] = bool(song["starred"])
        yield song


def _subsonic_call(subsonic_url, auth, endpoint, **params):
    q = dict(auth, v="1.16.1", c="MusiKitaWeb", f="json", **params)
    res = requests.get(f"{subsonic_url.rstrip('/')}/rest/{endpoint}.view",
                       params=q, allow_redirects=False, timeout=10)
    res.raise_for_status()
    body = res.json().get("subsonic-response", {})
    if body.get("status") != "ok":
        raise requests.RequestException(f"{endpoint} failed")
    return body


def _parse_iso_ts(raw):
    if not raw:
        return 0
    if isinstance(raw, (int, float)):
        return int(raw)
    try:
        text = str(raw).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        return int(datetime.fromisoformat(text).timestamp())
    except ValueError:
        return 0


def _normalize_subsonic_song(s, genres=None):
    artist = s.get("artist") or ""
    raw_genre = s.get("genre") or ""
    fallback = (genres or {}).get(principal(artist).casefold(), "")
    suffix = (s.get("suffix") or "").lower()
    album_id = s.get("albumId") or ""
    return {
        "id": s.get("id") or "",
        "title": s.get("title") or "",
        "artist": artist,
        "artistId": s.get("artistId") or "",
        "album": s.get("album") or "",
        "albumId": album_id,
        "albumArtist": s.get("albumArtist") or artist,
        "duration": round(s.get("duration") or 0),
        "year": int(s.get("year") or 0),
        "genre": tag(raw_genre, fallback),
        "bitrate": int(s.get("bitRate") or 0),
        "bpm": int(s.get("bpm") or 0),
        "quality": "lossless" if suffix in {"flac", "alac", "wav", "aiff", "ape"} else "compressed",
        "added": _parse_iso_ts(s.get("created")),
        "plays": int(s.get("playCount") or 0),
        "last": _parse_iso_ts(s.get("played")),
        "starred": bool(s.get("starred")),
        "coverArt": s.get("coverArt") or ("al-" + album_id if album_id else s.get("id") or ""),
    }


def wanted_genres():
    """Géneros pedidos (?genre=rock&genre=pop), normalizados, sin repetir y en orden."""
    return list(dict.fromkeys(tag(raw) for raw in request.args.getlist("genre") if raw.strip()))[:50]


def _filter_and_sort_songs(songs):
    target_genres = set(wanted_genres())
    quality = request.args.get("quality")
    year_arg = request.args.get("year")
    rule = request.args.get("rule")
    target_year = request.args.get("year", -1, type=int) if year_arg else None
    if target_year is not None and not (0 <= target_year <= 9999):
        target_year = -1
    now = time.time()
    out = []
    for song in songs:
        if target_genres and song["genre"] not in target_genres:
            continue
        if target_year is not None and song["year"] != target_year:
            continue
        if quality == "high" and song["bitrate"] < 192:
            continue
        elif quality and quality != "high" and song["quality"] != quality:
            continue
        if rule == "starred" and not song["starred"]:
            continue
        if rule == "unplayed" and song["plays"] != 0:
            continue
        if rule == "recent" and song["last"] <= 0:
            continue
        if rule == "rediscover" and not (song["plays"] >= 2 and 0 < song["last"] < now - 60 * DAY):
            continue
        if rule == "new" and song["added"] < now - 30 * DAY:
            continue
        out.append(song)
    sort = request.args.get("sort")
    if sort == "alphabeticalByArtist":
        out.sort(key=lambda s: (s["artist"].casefold(), s["id"]))
    elif sort == "alphabeticalByName":
        out.sort(key=lambda s: (s["title"].casefold(), s["id"]))
    elif sort == "frequent":
        out.sort(key=lambda s: (-s["plays"], s["id"]))
    elif sort == "recent":
        out.sort(key=lambda s: (-s["last"], s["id"]))
    elif sort == "byYear":
        out.sort(key=lambda s: (-s["year"], s["id"]))
    else:
        out.sort(key=lambda s: (-s["added"], s["id"]))
    return out


def _subsonic_collection(subsonic_url, auth, genres):
    offset = number("offset", 0, 0, 1000000)
    limit = number("limit", 60, 1, 300)
    if request.args.get("kind") == "albums":
        sort = request.args.get("sort") or "newest"
        rule = request.args.get("rule")
        genre = request.args.get("genre")
        year_arg = request.args.get("year")
        list_type = {
            "alphabeticalByArtist": "alphabeticalByArtist",
            "alphabeticalByName": "alphabeticalByName",
            "frequent": "frequent",
            "recent": "recent",
            "byYear": "byYear",
        }.get(sort, "newest")
        params = {"size": limit, "offset": offset}
        if rule == "starred":
            list_type = "starred"
        elif rule == "recent":
            list_type = "recent"
        elif rule == "new":
            list_type = "newest"
        elif genre:
            list_type = "byGenre"
            params["genre"] = genre
        elif year_arg:
            year = request.args.get("year", -1, type=int)
            list_type = "byYear"
            params["fromYear"] = year
            params["toYear"] = year
        elif list_type == "byYear":
            params["fromYear"] = 9999
            params["toYear"] = 0
        params["type"] = list_type
        resp = _subsonic_call(subsonic_url, auth, "getAlbumList2", **params)
        raw_albums = (resp.get("albumList2") or {}).get("album") or []
        items = [
            {
                "id": a.get("id") or "",
                "name": a.get("name") or a.get("title") or "",
                "title": a.get("name") or a.get("title") or "",
                "artist": a.get("artist") or "",
                "year": int(a.get("year") or 0),
                "added": _parse_iso_ts(a.get("created")),
                "plays": int(a.get("playCount") or 0),
                "last": _parse_iso_ts(a.get("played")),
                "coverArt": a.get("coverArt") or ("al-" + (a.get("id") or "")),
            }
            for a in raw_albums
        ]
        result = {"items": items, "total": offset + len(items) + (1 if len(items) == limit else 0)}
        if request.args.get("meta") != "0":
            result["years"] = sorted({i["year"] for i in items if i["year"]}, reverse=True)
            try:
                g_resp = _subsonic_call(subsonic_url, auth, "getGenres")
                raw_genres = (g_resp.get("genres") or {}).get("genre") or []
                result["genres"] = sorted({tag(g.get("value")) for g in raw_genres if g.get("value")})
            except (requests.RequestException, ValueError):
                result["genres"] = []
        return result

    rule = request.args.get("rule")
    if rule == "starred":
        resp = _subsonic_call(subsonic_url, auth, "getStarred2")
        raw_songs = (resp.get("starred2") or {}).get("song") or []
    else:
        params = {"size": min(max(limit + offset, 200), 500)}
        if request.args.get("genre"):
            params["genre"] = request.args.get("genre")
        if request.args.get("year"):
            y = request.args.get("year", -1, type=int)
            if 0 <= y <= 9999:
                params["fromYear"] = y
                params["toYear"] = y
        resp = _subsonic_call(subsonic_url, auth, "getRandomSongs", **params)
        raw_songs = (resp.get("randomSongs") or {}).get("song") or []
    normalized = [_normalize_subsonic_song(s, genres) for s in raw_songs]
    filtered_songs = _filter_and_sort_songs(normalized)
    result = {"items": filtered_songs[offset:offset + limit], "total": len(filtered_songs)}
    if request.args.get("meta") != "0":
        result["years"] = sorted({s["year"] for s in normalized if s["year"]}, reverse=True)
        result["genres"] = sorted({s["genre"] for s in normalized if s["genre"]})
    return result


def _subsonic_songs_for_mix(subsonic_url, auth, genres):
    seen = {}
    resp = _subsonic_call(subsonic_url, auth, "getRandomSongs", size=250)
    for raw in (resp.get("randomSongs") or {}).get("song") or []:
        song = _normalize_subsonic_song(raw, genres)
        if song["id"]:
            seen[song["id"]] = song
    try:
        st_resp = _subsonic_call(subsonic_url, auth, "getStarred2")
        for raw in (st_resp.get("starred2") or {}).get("song") or []:
            song = _normalize_subsonic_song(raw, genres)
            if song["id"] and song["id"] not in seen:
                seen[song["id"]] = song
    except (requests.RequestException, ValueError):
        pass
    return _filter_and_sort_songs(list(seen.values()))


def ordered_tracks(database, user, scope, ids, subsonic_url=None, auth=None):
    if not ids:
        return []
    fields = ("id", "title", "artist", "artistId", "album", "albumId", "duration", "coverArt", "starred")
    if not config.has_navidrome_db(database):
        if not subsonic_url or not auth:
            return []
        found = {}
        for ident in ids[:50]:
            try:
                song = _subsonic_call(subsonic_url, auth, "getSong", id=ident).get("song")
                if song:
                    norm = _normalize_subsonic_song(song)
                    found[norm["id"]] = norm
            except (requests.RequestException, ValueError):
                continue
        return [{field: found[ident][field] for field in fields} for ident in ids if ident in found]
    with closing(sqlite3.connect(database, uri=True, timeout=3)) as nav:
        sql, params = source(nav, user, scope, {}, ids)
        found = {s["id"]: s for s in tracks(nav.execute(sql, params))}
    return [{field: found[ident][field] for field in fields} for ident in ids if ident in found]


def number(name, default, low, high):
    return max(low, min(request.args.get(name, default, type=int), high))


def filtered(sql, params):
    # Todas las expresiones son fijas. Los valores del navegador se enlazan
    # como parámetros, también el género y las fechas de corte.
    filters, values = [], list(params)
    genres = wanted_genres()
    quality = request.args.get("quality")
    if genres:
        filters.append("genre IN (" + ",".join("?" for _ in genres) + ")")
        values.extend(genres)
    if request.args.get("year"):
        filters.append("year=?")
        year = request.args.get("year", -1, type=int)
        values.append(year if 0 <= year <= 9999 else -1)
    if quality == "high":
        filters.append("bitrate >= 192")
    elif quality:
        filters.append("quality=?")
        values.append(quality)
    rule = request.args.get("rule")
    clauses = {"starred":"starred<>0", "unplayed":"plays=0", "recent":"last>0",
               "rediscover":"plays>=2 AND last>0 AND last<?", "new":"added>=?"}
    if rule in clauses:
        filters.append(clauses[rule])
        if rule in ("rediscover", "new"):
            values.append(time.time() - (60 if rule == "rediscover" else 30) * DAY)
    if filters:
        sql = "SELECT * FROM (" + sql + ") WHERE " + " AND ".join(filters)
    return sql, values


def collection(nav, sql, params):
    # Una sola instantánea para la página, el total y los filtros. Solo se
    # convierten a dict los resultados que vamos a devolver a la interfaz.
    nav.execute("BEGIN")
    query, values = filtered(sql, params)
    albums = request.args.get("kind") == "albums"
    if albums:
        query = """
            SELECT albumId AS id, min(album) AS name, coalesce(min(album),'') AS title,
                   min(coalesce(nullif(albumArtist,''), artist)) AS artist, max(year) AS year,
                   max(added) AS added, sum(plays) AS plays, max(last) AS last, min(id) AS first_id
            FROM (""" + query + """) WHERE albumId IS NOT NULL AND albumId<>'' GROUP BY albumId"""
    order = {"alphabeticalByArtist": "mk_fold(artist)", "alphabeticalByName": "mk_fold(title)",
             "frequent":"plays DESC", "recent":"last DESC", "byYear":"year DESC"
             }.get(request.args.get("sort"), "added DESC")
    # Si hay empates, el orden por id evita perder filas entre dos páginas.
    order += ", first_id" if albums else ", id"
    offset = number("offset", 0, 0, 1000000)
    limit = number("limit", 60, 1, 300)
    # En la consulta agrupada, mk_fold(title) resolvería el título de la
    # pista antes que el alias del disco. Ordenamos solo el resultado final.
    cursor = nav.execute("SELECT * FROM (" + query + ") ORDER BY " + order + " LIMIT ? OFFSET ?",
                         (*values, limit, offset))
    if albums:
        items = [dict(id=i, name=n, title=t, artist=a, year=y, added=d, plays=p, last=l, coverArt="al-"+i)
                 for i, n, t, a, y, d, p, l, _ in cursor]
    else:
        items = list(tracks(cursor))
    if len(items) < limit and (items or not offset):
        total = offset + len(items)
    else:
        total = nav.execute("SELECT count(*) FROM (" + query + ")", values).fetchone()[0]
    result = dict(items=items, total=total)
    if request.args.get("meta") != "0":
        metadata = nav.execute("SELECT year, genre, count(*) FROM (" + sql + ") GROUP BY year, genre", params).fetchall()
        result["years"] = sorted({y for y, _, _ in metadata}, reverse=True)
        counts = Counter()
        for _, name, n in metadata:
            counts[name] += n
        result["genres"] = sorted(counts)
        result["genreCounts"] = counts
    return result


def mix(songs, avoid):
    mood = request.args.get("mood")
    length = number("minutes", 45, 10, 180) * 60
    ratio = number("discovery", 40, 0, 100) / 100
    # Con varios géneros se reparte el tiempo entre ellos: si no, el más grande
    # de la biblioteca taparía al resto. Sin elección, un único grupo (None).
    chosen = wanted_genres()
    split = len(chosen) > 1

    def preferred(song):
        if mood not in MOODS:
            return False
        if song["bpm"]:
            return {"calma": song["bpm"] <= 95, "energia": song["bpm"] >= 120,
                    "baile": 95 <= song["bpm"] <= 140}[mood]
        return song["genre"] in MOODS[mood]

    # Una pasada. Dentro de cada grupo se alternan artistas sin recorrer
    # toda la biblioteca otra vez por cada canción elegida.
    groups = {}
    random.shuffle(songs)
    for song in songs:
        ident = key(song["artist"], song["title"])
        if ident in avoid or not 0 < song["duration"] <= length:
            continue
        new = not song["plays"] and not song["starred"]
        bucket = groups.setdefault((song["genre"] if split else None, new, preferred(song)), {})
        bucket.setdefault(ident[0], deque()).append((ident, song))
    pools = {k: deque(v.items()) for k, v in groups.items()}
    queue, seen = [], set()
    fresh = total = 0
    previous = None
    served = dict.fromkeys(random.sample(chosen, len(chosen)) if split else [None], 0)

    def take(genre, new):
        for fav in (True, False):
            pool = pools.get((genre, new, fav), ())
            while pool:
                if len(pool) > 1 and pool[0][0] == previous:
                    pool.rotate(-1)
                artist, choices = pool.popleft()
                while choices:
                    ident, song = choices.popleft()
                    if ident in seen or song["duration"] > length - total + 30:
                        continue
                    if choices:
                        pool.append((artist, choices))
                    seen.add(ident)
                    return song
        return None

    while total < length and len(queue) < 200:
        prefer = fresh < (len(queue) + 1) * ratio
        # Le toca al género con menos tiempo; si ya no le quedan temas, al siguiente.
        for genre in sorted(served, key=served.get):
            new = prefer
            song = take(genre, new)
            if song is None:
                new = not new
                song = take(genre, new)
            if song is not None:
                break
        else:
            break
        served[genre] += song["duration"]
        queue.append(song)
        previous = principal(song["artist"]).casefold()
        total += song["duration"]
        fresh += int(new)
    return dict(items=queue, seconds=total, discovery=fresh)


def statistics(db, user, songs, genres):
    # El journal registra reproducciones, no segundos. Solo se estiman
    # minutos de pistas identificadas por título y artista principal.
    matches = {key(s["artist"], s["title"]): s for s in songs}
    window = number("days", 365, 1, 3650)
    now = int(time.time())
    where, params = porusuario.filtro_escuchas(db, user)
    artists, styles, months, tracks = Counter(), Counter(), Counter(), Counter()
    seconds = matched = count = 0
    for ts, names, title in db.execute(
        f"SELECT ts, artistas, titulo FROM escuchas WHERE ts BETWEEN ? AND ? AND {where}",
        (now - window * DAY, now, *params)
    ):
        artist = principal(names)
        month = datetime.fromtimestamp(ts, LOCAL_TZ).strftime("%Y-%m")
        months[month] += 1
        count += 1
        if artist:
            artists[artist] += 1
        tracks[(artist, title)] += 1
        track = matches.get(key(artist, title))
        styles[track["genre"] if track else tag(genres.get(artist.casefold()))] += 1
        duration = track and track["duration"]
        if duration:
            seconds += duration
            matched += 1
    return dict(plays=count, matched=matched, minutes=round(seconds/60),
                artists=artists.most_common(8), genres=styles.most_common(6),
                tracks=[(a, t, n) for (a, t), n in tracks.most_common(6)],
                months=sorted(months.items()), distinct=len(artists))


def health(nav, sql, params):
    # La consulta base ya excluye pistas ausentes y bibliotecas de otras cuentas.
    totals = nav.execute("""
        SELECT count(*), count(*) FILTER (WHERE quality='lossless'),
               count(*) FILTER (WHERE bitrate>0 AND bitrate<128 AND quality='compressed'),
               count(*) FILTER (WHERE trim(title)='' OR trim(artist)='' OR coalesce(trim(album),'')='')
        FROM (""" + sql + ")", params).fetchone()
    duplicates = nav.execute("""
        SELECT min(artist), min(title), count(*)
        FROM (""" + sql + """)
        WHERE trim(artist)<>'' AND trim(title)<>'' AND duration>0
        GROUP BY mk_fold(trim(artist)), mk_fold(trim(title)), round(duration)
        HAVING count(*)>1 ORDER BY count(*) DESC, min(title) LIMIT 20""", params)
    return dict(total=totals[0], lossless=totals[1], low=totals[2], incomplete=totals[3],
                duplicates=list(duplicates))


def _empty_stats():
    return dict(plays=0, matched=0, minutes=0, artists=[], genres=[], tracks=[], months=[], distinct=0)


def register(app, nav_db, listens, scope, likes, subsonic_url=None, app_auth=None):
    @app.get("/api/web/<resource>")
    def library_browser(resource):
        if resource not in {"catalogo", "sesion", "estadisticas", "salud"}:
            abort(404)
        return consult(resource, g.web_auth)

    @app.get("/api/sesion")
    @app.get("/api/sesion/<resource>")
    def app_session(resource="sesion"):
        """Sesión a medida para la app móvil, con credenciales Subsonic en vez de la cookie web.
        /api/sesion/generos: géneros de la biblioteca con su número de temas."""
        if resource not in {"sesion", "generos"} or not app_auth:
            abort(404)
        auth = app_auth()
        if not auth:
            return jsonify(error="autenticacion requerida"), 401
        res = app.make_response(consult("catalogo" if resource == "generos" else "sesion", auth))
        if resource == "generos" and res.status_code == 200:
            data = res.get_json()
            res = jsonify(genres=data.get("genres", []), genreCounts=data.get("genreCounts", {}))
        res.headers["Cache-Control"] = "private, no-store"
        return res

    def consult(resource, auth):
        user = porusuario.canon(auth["u"])
        try:
            genres = {}
            try:
                with closing(listens()) as db:
                    genres = {artist.casefold(): genre for artist, genre in
                              db.execute("SELECT artista, genero FROM generos") if artist and genre}
            except sqlite3.Error:
                pass
            db_uri = nav_db()
            if not config.has_navidrome_db(db_uri):
                if resource == "salud":
                    return jsonify(error="Sin acceso al índice local. Revisa cada álbum o playlist en Más opciones."), 503
                if resource == "estadisticas":
                    try:
                        with closing(listens()) as db:
                            return jsonify(statistics(db, user, [], genres))
                    except sqlite3.Error:
                        return jsonify(_empty_stats())
                base_url = subsonic_url() if callable(subsonic_url) else (subsonic_url or "")
                if not base_url:
                    return jsonify(dict(items=[], total=0, years=[], genres=[]) if resource == "catalogo"
                                   else dict(items=[], seconds=0, discovery=0))
                try:
                    if resource == "catalogo":
                        return jsonify(_subsonic_collection(base_url, auth, genres))
                    songs = _subsonic_songs_for_mix(base_url, auth, genres)
                except (requests.RequestException, ValueError):
                    return jsonify(error="No se ha podido consultar el servidor de música"), 503
                avoid = {key(v.get("artista"), v.get("titulo")) for v in likes(user).values()
                         if v.get("gusto") == "dislike"}
                return jsonify(mix(songs, avoid))

            with closing(sqlite3.connect(db_uri, uri=True, timeout=3)) as nav:
                sql, params = source(nav, user, scope, genres)
                if resource == "salud":
                    return jsonify(health(nav, sql, params))
                if resource == "catalogo":
                    return jsonify(collection(nav, sql, params))
                if resource == "sesion":
                    sql, params = filtered(sql, params)
                songs = list(tracks(nav.execute(sql, params)))
            if resource == "estadisticas":
                try:
                    with closing(listens()) as db:
                        return jsonify(statistics(db, user, songs, genres))
                except sqlite3.Error:
                    return jsonify(_empty_stats())
            if resource == "sesion":
                avoid = {key(v.get("artista"), v.get("titulo")) for v in likes(user).values()
                         if v.get("gusto") == "dislike"}
                return jsonify(mix(songs, avoid))
        except sqlite3.Error:
            return jsonify(error="No se ha podido consultar la biblioteca"), 503
