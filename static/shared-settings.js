// Ajustes compartidos con la app y otros navegadores. Ver /api/sync/ajustes en web.py.
// `known` es lo último acordado con el servidor: lo que difiera de ahí lo ha cambiado este
// aparato, así que un cambio hecho sin conexión se manda al volver.
import { conAuth, getAuth, userKey, webFetch } from "./api.js";
import { read, write } from "./widgets.js";
import { atmosphere } from "./atmosphere.js";
import { COVERS, currentLook, setLook } from "./stage.js";
import * as player from "./player.js";

export const SCOPES = { all:"Todo", listening:"Solo colas y radio", none:"Nada" };
const LOOK = ["estilo", "modo", "caratula"];
const COVER_IDS = { skin:"estilo", classic:"clasica", full:"completa", vinyl:"vinilo", cassette:"casete", cd:"cd", polaroid:"polaroid" };
const COVER_OF = Object.fromEntries(Object.entries(COVER_IDS).map(([web, shared]) => [shared, web]));
const DEFAULTS = { estilo:"original", modo:"dark", caratula:"estilo", radioAuto:true, radioLargo:0, radioGuardar:"manual", mezclaLargo:50, colas:12 };

/** Qué enviar: `cambios` pisa lo del servidor; `iniciales` solo rellena huecos. */
export function plan(local, known, seed = true) {
  const cambios = {}, iniciales = {};
  for (const [key, value] of Object.entries(local)) {
    if (key in known) { if (known[key] !== value) cambios[key] = value; }
    else if (seed && value !== DEFAULTS[key]) iniciales[key] = value;
  }
  return { cambios, iniciales };
}

/** Qué aplicar aquí con la respuesta. Lo tocado mientras viajaba la petición se respeta. */
export function settle(server, sent, now) {
  const apply = {}, known = {};
  for (const key of Object.keys(now)) {
    known[key] = key in server ? server[key] : sent[key];
    if (now[key] === sent[key] && known[key] !== now[key]) apply[key] = known[key];
  }
  return { apply, known };
}

const AT_END = { ask: "preguntar", go: "seguir", stop: "nada" };
const scopeKey = () => userKey("mk-share");
const knownKey = () => userKey("mk-share-known");
export const shareScope = () => { const v = read(scopeKey(), "all"); return Object.hasOwn(SCOPES, v) ? v : "all"; };

function local() {
  const scope = shareScope(), s = player.state.settings, app = atmosphere.getAppearance();
  const values = {
    estilo: app.skin, modo: app.mode, caratula: COVER_IDS[currentLook().cover],
    radioAuto: s.autoRadio, radioLargo: s.radioLength, radioGuardar: s.radioSave, mezclaLargo: s.mixLength, colas: s.keptQueues,
    alTerminar: AT_END[s.atEnd],
  };
  return Object.fromEntries(Object.entries(values).filter(([key]) => scope === "all" || (scope === "listening" && !LOOK.includes(key))));
}

function applyHere(values) {
  const look = {}, queue = {};
  if ("estilo" in values) look.skin = values.estilo;
  if ("modo" in values) look.mode = values.modo;
  if (Object.keys(look).length) atmosphere.setAppearance(look);
  if (COVERS[COVER_OF[values.caratula]]) setLook({ cover: COVER_OF[values.caratula] });
  if ("radioAuto" in values) player.setAutoRadio(values.radioAuto);
  for (const [key, own, list] of [["radioLargo","radioLength",player.RADIO_LENGTHS], ["radioGuardar","radioSave",["manual","auto"]],
    ["mezclaLargo","mixLength",player.MIX_LENGTHS], ["colas","keptQueues",player.KEPT_QUEUES]]) {
    if (list.includes(values[key])) queue[own] = values[key];
  }
  const atEnd = Object.keys(AT_END).find(key => AT_END[key] === values.alTerminar);
  if (atEnd) queue.atEnd = atEnd;
  if (Object.keys(queue).length) player.setQueueOptions(queue);
}

let known = null, seen = 0, seed = true, busy = false, again = false, timer = 0, applied = () => {};
export const onApplied = fn => { applied = fn || (() => {}); };

async function round() {
  if (!known || !getAuth() || shareScope() === "none") return;
  if (busy) { again = true; return; }
  busy = true;
  const user = getAuth().user;
  try {
    const sent = local(), body = plan(sent, known, seed);
    const post = Object.keys(body.cambios).length || Object.keys(body.iniciales).length;
    const res = await webFetch(conAuth("/api/sync/ajustes"), post
      ? { method:"POST", headers:{ "Content-Type":"application/json" }, body:JSON.stringify(body) } : undefined);
    if (!res.ok) return;
    const data = await res.json();
    if (getAuth()?.user !== user || !data?.valores) return;
    const next = settle(data.valores, sent, local());
    known = next.known;
    seed = true;
    seen = data.v;
    write(knownKey(), known);
    if (Object.keys(next.apply).length) { applyHere(next.apply); applied(); }
  } catch { /* sin conexión: se reintenta con el próximo cambio o latido */ }
  finally {
    busy = false;
    if (again) { again = false; shareSoon(); }
  }
}

/** Tras cambiar un ajuste. Agrupa los cambios seguidos en una petición. */
export function shareSoon() {
  clearTimeout(timer);
  timer = setTimeout(round, 800);
}

/** El latido trae la versión de los ajustes: solo se piden si hay novedades o algo sin enviar. */
export function noteVersion(version) {
  if (!known || !Number.isInteger(version) || busy) return;
  if (version !== seen || Object.keys(plan(local(), known).cambios).length) void round();
}

export function setShareScope(scope) {
  write(scopeKey(), scope);
  // Lo que se deja de compartir se olvida: al volver, manda lo de la cuenta.
  const mine = local();
  known = Object.fromEntries(Object.entries(known || {}).filter(([key]) => key in mine));
  write(knownKey(), known);
  return round();
}

export function initShare() {
  const user = getAuth().user.toLowerCase();
  // Los ajustes de reproducción son del navegador: los que dejó otra cuenta no se suben a esta.
  const previous = read("mk-share-user", user);
  seed = previous === user;
  known = seed ? read(knownKey(), {}) : {};
  write("mk-share-user", user);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) void round(); });
  return round();
}
