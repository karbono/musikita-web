"""Salas efímeras en el proceso único de Waitress. El invitado solo ve propuestas."""
import re
import secrets
import threading
import time
from flask import abort, g, jsonify, request
from itsdangerous import BadSignature, TimestampSigner
from web_session import browser_request, client_ip, cookie_name, cookie_secure

ROOMS = {}
LOCK = threading.Lock()
VOTER = "__Host-mk-voto"
VOTER_INSECURE = "mk_voto"
SIGNER = TimestampSigner(secrets.token_bytes(32), salt="musikita-fiesta")
HOURS = 4
GUESTS_PER_ADDRESS = 8
SONGS_PER_ADDRESS = 12


def room_for(key):
    room = ROOMS.get(key)
    if not room or time.monotonic() >= room["end"]:
        ROOMS.pop(key, None)
        abort(410)
    return room


def snapshot(room, voter=None):
    rows = [dict(id=k, text=v["text"], votes=len(v["votes"]), mine=voter in v["votes"])
            for k, v in room["songs"].items()]
    return dict(items=sorted(rows, key=lambda x: -x["votes"]), remaining=max(0, int(room["end"] - time.monotonic())))


def payload():
    request.max_content_length = 2048
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    return data


def register_voter(room, voter, *, proposing=False):
    guests = room["guests"]
    address = client_ip()
    sources = room.setdefault("sources", {})
    users, songs = sources.get(address, (0, 0))
    new = voter not in guests
    if new and (len(guests) >= 200 or users >= GUESTS_PER_ADDRESS):
        abort(429)
    if proposing and songs >= SONGS_PER_ADDRESS:
        abort(429)
    if new or proposing:
        sources[address] = (users + int(new), songs + int(proposing))
    if new:
        guests[voter] = (-100, 0)


def register(app):
    @app.post("/api/web/fiesta")
    def host():
        user = g.web_auth["u"].lower()
        body = payload()
        action = body.get("action")
        with LOCK:
            now = time.monotonic()
            for k in [k for k, r in ROOMS.items() if r["end"] <= now]:
                del ROOMS[k]
            key = next((k for k, r in ROOMS.items() if r["owner"] == user), None)
            if action == "start" and not key:
                if len(ROOMS) >= 32:
                    abort(429)
                key = secrets.token_urlsafe(24)
                ROOMS[key] = dict(owner=user, end=now + HOURS * 3600, songs={}, guests={})
            if not key:
                return jsonify(open=False)
            room = ROOMS[key]
            if action in ("close", "remove") and body.get("room") != key:
                abort(409)
            if action == "close":
                del ROOMS[key]
                return jsonify(open=False)
            if action == "remove":
                room["songs"].pop(str(body.get("id")), None)
            return jsonify(open=True, room=key, **snapshot(room))

    @app.post("/fiesta/votar")
    def guest():
        browser_request()
        body = payload()
        key = body.get("room")
        if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{32}", key):
            abort(400)
        cname = cookie_name(VOTER, VOTER_INSECURE)
        csec = cookie_secure()
        try:
            voter = SIGNER.unsign(request.cookies.get(cname, ""), max_age=HOURS*3600).decode("ascii")
        except (BadSignature, UnicodeError):
            voter = None
        with LOCK:
            room = room_for(key)
            action = body.get("action")
            issue = voter is None
            if issue:
                # Sin la cookie de una lectura previa no se puede participar.
                # Si el navegador no la conserva, no se gastan votos ni plazas.
                if action in ("propose", "vote"):
                    return jsonify(error="Activa las cookies para participar"), 428
                voter = secrets.token_urlsafe(24)
            guests = room["guests"]
            last, count = guests.get(voter, (-100, 0))
            songs = room["songs"]
            if action == "propose":
                raw = body.get("text")
                if not isinstance(raw, str):
                    abort(400)
                text = " ".join(raw.split())
                if not 2 <= len(text) <= 100:
                    abort(400)
                match = next((s for s in songs.values() if s["text"].casefold() == text.casefold()), None)
                if match:
                    register_voter(room, voter)
                    match["votes"].add(voter)
                else:
                    if time.monotonic() - last < 5 or count >= 12 or len(songs) >= 60:
                        abort(429)
                    register_voter(room, voter, proposing=True)
                    guests[voter] = (time.monotonic(), count+1)
                    songs[secrets.token_hex(8)] = dict(text=text, votes={voter})
            elif action == "vote":
                song = songs.get(str(body.get("id")))
                if not song:
                    abort(404)
                if type(body.get("yes")) is not bool:
                    abort(400)
                if body["yes"]:
                    register_voter(room, voter)
                    song["votes"].add(voter)
                else:
                    song["votes"].discard(voter)
            elif action != "read":
                abort(400)
            res = jsonify(snapshot(room, voter))
            if issue or action in ("propose", "vote"):
                signed = SIGNER.sign(voter.encode("ascii")).decode("ascii")
                res.set_cookie(cname, signed, max_age=HOURS*3600, secure=csec, httponly=True, samesite="Strict")
            return res
