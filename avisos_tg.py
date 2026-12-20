"""Cola agrupada y edición en vivo de notificaciones Telegram para ytm-import."""

from __future__ import annotations

import fcntl
import html
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

import config

TELEGRAM_ENV = Path(os.environ.get("YTM_TELEGRAM_ENV") or (config.CONFIG_DIR / "telegram.env"))
COLA = Path(os.environ.get("YTM_AVISOS_COLA") or (config.STATE_DIR / "cola-avisos.jsonl"))
LOCK = Path(os.environ.get("YTM_AVISOS_LOCK") or (config.STATE_DIR / "avisos.lock"))
ULTIMO = Path(os.environ.get("YTM_AVISOS_ULTIMO") or (config.STATE_DIR / "ultimo-aviso.json"))

ESPERA = int(os.environ.get("YTM_AVISOS_ESPERA", "90"))
MAXIMO = int(os.environ.get("YTM_AVISOS_MAXIMO", "600"))
VENTANA_EDICION = int(os.environ.get("YTM_AVISOS_EDICION", "1800"))
MAX_CHARS = 3800


def _norm(texto: str) -> str:
    return re.sub(r"\s+", " ", (texto or "").strip().lower())


def _leer_env() -> tuple[str | None, str | None]:
    token = os.environ.get("TELEGRAM_BOT_TOKEN") or os.environ.get("BOT_TOKEN")
    chat = os.environ.get("TELEGRAM_CHAT_ID") or os.environ.get("CHAT_ID")
    if token and chat:
        return token.strip(), chat.strip()
    if not TELEGRAM_ENV.exists():
        return None, None
    conf = {}
    for linea in TELEGRAM_ENV.read_text(encoding="utf-8").splitlines():
        if "=" in linea and not linea.lstrip().startswith("#"):
            k, v = linea.split("=", 1)
            conf[k.strip()] = v.strip().strip("\"'")
    return (conf.get("BOT_TOKEN") or conf.get("TELEGRAM_BOT_TOKEN"),
            conf.get("CHAT_ID") or conf.get("TELEGRAM_CHAT_ID"))


def encolar(
    tipo: str,
    titulo: str,
    artista: str = "",
    origen: str = "manual",
    nuevos: int = 1,
) -> bool:
    """Añade un lanzamiento o lista a la cola JSONL bajo flock. Respeta YTM_SILENCIO."""
    if os.environ.get("YTM_SILENCIO"):
        return False
    titulo = (titulo or "").strip()
    if not titulo:
        return False
    entrada = {
        "t": time.time(),
        "tipo": tipo,
        "titulo": titulo,
        "artista": (artista or "").strip(),
        "origen": origen,
        "nuevos": int(nuevos or 1),
    }
    COLA.parent.mkdir(parents=True, exist_ok=True)
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with LOCK.open("w", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        with COLA.open("a", encoding="utf-8") as out:
            out.write(json.dumps(entrada, ensure_ascii=False) + "\n")
    return True


def fusionar_items(items: list[dict]) -> list[dict]:
    """Deduplica items por (tipo, artista_norm, titulo_norm); en listas suma nuevos."""
    orden: list[tuple[str, str, str]] = []
    mapa: dict[tuple[str, str, str], dict] = {}
    for it in items:
        tipo = it.get("tipo") or "tema"
        artista = (it.get("artista") or "").strip()
        titulo = (it.get("titulo") or "").strip()
        if not titulo:
            continue
        clave = (tipo, _norm(artista), _norm(titulo))
        if clave not in mapa:
            orden.append(clave)
            mapa[clave] = {
                "t": it.get("t") or 0,
                "tipo": tipo,
                "titulo": titulo,
                "artista": artista,
                "origen": it.get("origen") or "manual",
                "nuevos": int(it.get("nuevos") or 1),
            }
        else:
            if tipo == "lista":
                mapa[clave]["nuevos"] += int(it.get("nuevos") or 1)
            if it.get("origen") == "novedad":
                mapa[clave]["origen"] = "novedad"
    return [mapa[k] for k in orden]


def _trocear(cabecera: str, bloques: list[str], max_chars: int = MAX_CHARS) -> list[str]:
    """Trocea en mensajes <= max_chars respetando líneas completas."""
    lineas: list[str] = []
    for b in bloques:
        lineas.extend(b.splitlines())
    chunks: list[str] = []
    actual = cabecera
    for linea in lineas:
        candidato = f"{actual}\n{linea}" if actual else linea
        if len(candidato) > max_chars and actual:
            chunks.append(actual.rstrip())
            actual = f"🎵 <i>(sigue)</i>\n{linea}"
        else:
            actual = candidato
    if actual:
        chunks.append(actual.rstrip())
    return chunks or [cabecera]


def formatear(items: list[dict]) -> list[str]:
    """Formatea una lista de items en uno o varios mensajes HTML para Telegram."""
    items = fusionar_items(items)
    if not items:
        return []

    if len(items) == 1:
        it = items[0]
        esc_t = html.escape(it["titulo"])
        esc_a = html.escape(it["artista"])
        pref = "🔔 " if it.get("origen") == "novedad" else ""
        if it["tipo"] == "lista":
            n = int(it.get("nuevos") or 1)
            suf = "tema nuevo" if n == 1 else "temas nuevos"
            return [f"📃 <b>{esc_t}</b> — {n} {suf}"]
        icono = "💿" if it["tipo"] == "album" else "🎵"
        cola = f" — {esc_a}" if esc_a else ""
        return [f"{pref}{icono} <b>{esc_t}</b>{cola}"]

    listas = [it for it in items if it["tipo"] == "lista"]
    musica = [it for it in items if it["tipo"] != "lista"]

    artistas_orden: list[str] = []
    por_artista: dict[str, list[dict]] = {}
    for it in musica:
        art = it["artista"] or "Varios"
        if art not in por_artista:
            artistas_orden.append(art)
            por_artista[art] = []
        por_artista[art].append(it)

    if len(artistas_orden) == 1 and not listas:
        art = artistas_orden[0]
        grupo = por_artista[art]
        discos = [x for x in grupo if x["tipo"] == "album"]
        sencillos = [x for x in grupo if x["tipo"] != "album"]
        partes_cnt = []
        if discos:
            partes_cnt.append(f"{len(discos)} disco{'s' if len(discos) != 1 else ''}")
        if sencillos:
            partes_cnt.append(f"{len(sencillos)} sencillo{'s' if len(sencillos) != 1 else ''}")
        pref = "🔔 " if any(x.get("origen") == "novedad" for x in grupo) else "🎵 "
        cabecera = f"{pref}<b>Música añadida · {html.escape(art)}</b> ({' · '.join(partes_cnt)})"
        bloques: list[str] = []
        if discos:
            bloques.append("\n💿 <b>Álbumes</b>\n" + "\n".join(f"• {html.escape(d['titulo'])}" for d in discos))
        if sencillos:
            bloques.append("\n🎵 <b>Sencillos</b>\n" + "\n".join(f"• {html.escape(s['titulo'])}" for s in sencillos))
        return _trocear(cabecera, bloques)

    if not musica and listas:
        cabecera = f"📃 <b>Listas actualizadas</b> ({len(listas)})"
        bloques = [
            "\n" + "\n".join(
                f"• <b>{html.escape(l['titulo'])}</b> — {l['nuevos']} tema{'s' if l['nuevos'] != 1 else ''} nuevo{'s' if l['nuevos'] != 1 else ''}"
                for l in listas
            )
        ]
        return _trocear(cabecera, bloques)

    resumen_parts = []
    if artistas_orden:
        resumen_parts.append(f"{len(artistas_orden)} artista{'s' if len(artistas_orden) != 1 else ''}")
    if musica:
        resumen_parts.append(f"{len(musica)} lanzamiento{'s' if len(musica) != 1 else ''}")
    if listas:
        resumen_parts.append(f"{len(listas)} lista{'s' if len(listas) != 1 else ''}")
    cabecera = f"🎵 <b>Música añadida</b> ({' · '.join(resumen_parts)})"

    bloques = []
    for art in artistas_orden:
        grupo = por_artista[art]
        lineas_art = [f"\n👤 <b>{html.escape(art)}</b>"]
        for it in grupo:
            ico = "💿" if it["tipo"] == "album" else "🎵"
            lineas_art.append(f"• {ico} {html.escape(it['titulo'])}")
        bloques.append("\n".join(lineas_art))
    if listas:
        lineas_l = ["\n📃 <b>Listas</b>"]
        for l in listas:
            n = l["nuevos"]
            lineas_l.append(f"• <b>{html.escape(l['titulo'])}</b> — {n} tema{'s' if n != 1 else ''} nuevo{'s' if n != 1 else ''}")
        bloques.append("\n".join(lineas_l))
    return _trocear(cabecera, bloques)


def _tg_call(token: str, metodo: str, payload: dict) -> tuple[bool, int | None, str]:
    url = f"https://api.telegram.org/bot{token}/{metodo}"
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, method="POST", headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if data.get("ok"):
                msg_id = (data.get("result") or {}).get("message_id")
                return True, msg_id, ""
            return False, None, str(data.get("description") or "error telegram")
    except urllib.error.HTTPError as exc:
        err_txt = exc.read().decode("utf-8", errors="replace")
        if exc.code == 400 and "message is not modified" in err_txt.lower():
            return True, payload.get("message_id"), "not_modified"
        return False, None, f"HTTP {exc.code}: {err_txt[:160]}"
    except Exception as exc:
        return False, None, str(exc)[:160]


def _leer_ultimo() -> dict | None:
    if not ULTIMO.exists():
        return None
    try:
        return json.loads(ULTIMO.read_text(encoding="utf-8"))
    except ValueError:
        return None


def _guardar_ultimo(data: dict | None) -> None:
    if data is None:
        ULTIMO.unlink(missing_ok=True)
        return
    ULTIMO.parent.mkdir(parents=True, exist_ok=True)
    tmp = ULTIMO.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(ULTIMO)


def enviar(forzar: bool = False) -> int:
    """Procesa la cola y envía/edita el mensaje en Telegram si toca. Devuelve nº de items enviados."""
    COLA.parent.mkdir(parents=True, exist_ok=True)
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with LOCK.open("w", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        if not COLA.exists():
            return 0
        lineas = [l.strip() for l in COLA.read_text(encoding="utf-8").splitlines() if l.strip()]
        if not lineas:
            return 0
        items = []
        for l in lineas:
            try:
                items.append(json.loads(l))
            except ValueError:
                continue
        if not items:
            COLA.write_text("", encoding="utf-8")
            return 0

        ahora = time.time()
        primer_t = min(float(it.get("t") or ahora) for it in items)
        ultimo_t = max(float(it.get("t") or ahora) for it in items)
        if not forzar and (ahora - ultimo_t < ESPERA) and (ahora - primer_t < MAXIMO):
            return 0

        token, chat_id = _leer_env()
        if not token or not chat_id:
            return 0

        nuevos = fusionar_items(items)
        ultimo = _leer_ultimo()
        if ultimo and ultimo.get("message_id") and (ahora - float(ultimo.get("ts") or 0) <= VENTANA_EDICION):
            combinados = fusionar_items((ultimo.get("items") or []) + nuevos)
            chunks_comb = formatear(combinados)
            if len(chunks_comb) == 1:
                ok, _, _ = _tg_call(
                    token,
                    "editMessageText",
                    {
                        "chat_id": chat_id,
                        "message_id": ultimo["message_id"],
                        "text": chunks_comb[0],
                        "parse_mode": "HTML",
                        "disable_web_page_preview": True,
                    },
                )
                if ok:
                    _guardar_ultimo({"message_id": ultimo["message_id"], "ts": ahora, "items": combinados})
                    COLA.write_text("", encoding="utf-8")
                    return len(nuevos)

        chunks = formatear(nuevos)
        if not chunks:
            COLA.write_text("", encoding="utf-8")
            return 0

        last_msg_id = None
        for idx, texto in enumerate(chunks):
            ok, msg_id, _ = _tg_call(
                token,
                "sendMessage",
                {
                    "chat_id": chat_id,
                    "text": texto,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                },
            )
            if not ok:
                return 0
            last_msg_id = msg_id
            if idx + 1 < len(chunks):
                time.sleep(0.3)

        if len(chunks) == 1 and last_msg_id:
            _guardar_ultimo({"message_id": last_msg_id, "ts": ahora, "items": nuevos})
        else:
            _guardar_ultimo(None)
        COLA.write_text("", encoding="utf-8")
        return len(nuevos)
