import { sub, ytm, streamUrl, coverUrl } from "./api.js";
import * as cuenta from "./api.js";

const SETTINGS_KEY = "musiquita_web_settings";
let QUEUE_KEY = "musiquita_web_queue";
let lastSnapshot = null;
export function setQueueKey(key) { QUEUE_KEY = key; lastSnapshot = null; }

const RADIO_INITIAL_SIZE = 50;
const RADIO_REFILL_BATCH = 10;
const RADIO_REFILL_AHEAD = 1;
const RADIO_LOOKAHEAD_INITIAL = 6;
const RADIO_LOOKAHEAD_REFILL = 10;
const RADIO_MAX_EXCLUIR = 120;
const RADIO_MAX_REFILL_ATTEMPTS = 3;
const RADIO_FAIL_COOLDOWN_MS = 15000;
// Mismas opciones que la app. 0 en el largo es «sin fin» y en el historial, «ninguna».
export const RADIO_LENGTHS = [25, 50, 100, 0];
export const MIX_LENGTHS = [20, 30, 50, 100];
export const KEPT_QUEUES = [0, 12, 30, 50];
export const AT_END = ["ask", "go", "stop"];
const QUEUE_DEFAULTS = { radioLength: 0, radioSave: "manual", mixLength: 50, keptQueues: 12, atEnd: "ask" };
const QUEUE_PERSIST_MAX = 150;

const hasDom = typeof document !== "undefined";
const storage = typeof localStorage !== "undefined" ? localStorage : null;

function loadSettings() {
  try {
    const saved = { ...QUEUE_DEFAULTS, autoRadio: true, volume: 1, ...JSON.parse(storage?.getItem(SETTINGS_KEY) || "{}") };
    for (const [key, list] of [["radioLength", RADIO_LENGTHS], ["mixLength", MIX_LENGTHS], ["keptQueues", KEPT_QUEUES], ["radioSave", ["manual", "auto"]], ["atEnd", AT_END]]) {
      if (!list.includes(saved[key])) saved[key] = QUEUE_DEFAULTS[key];
    }
    return saved;
  } catch {
    return { ...QUEUE_DEFAULTS, autoRadio: true, volume: 1 };
  }
}

function saveSettings(s) {
  storage?.setItem(SETTINGS_KEY, JSON.stringify(s));
}

function norm(s) {
  return String(s || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

export function baseTitle(title) {
  const cleaned = String(title || "")
    .replace(
      /\s*[\(\[]\s*(?:official(?:\s+music)?\s*(?:video|audio|lyric\s*video)|lyric\s*video|lyrics?|audio|visualizer|hd|4k|explicit|clean|radio\s*edit|remaster(?:ed)?(?:\s+\d{4})?|\d{4}\s+remaster(?:ed)?)\s*[\)\]]/gi,
      ""
    )
    .trim();
  return norm(cleaned || title);
}

function mainArtist(a) {
  return String(a || "").split("•")[0].split(",")[0].trim();
}

function trackKey(artist, title) {
  return `${norm(mainArtist(artist))}|${baseTitle(title)}`;
}

const audio = hasDom ? document.getElementById("audio-main") : null;
const previewAudio = hasDom ? document.getElementById("audio-preview") : null;
// La velocidad elegida en «Ajustes» vale desde el arranque, sin abrir «Ahora suena».
const velocidad = hasDom ? Number(globalThis.localStorage?.getItem("musikita_velocidad")) : 0;
if (audio && velocidad >= 0.5 && velocidad <= 2) audio.defaultPlaybackRate = audio.playbackRate = velocidad;

const listeners = new Set();
let onToast = () => {};

export function setToastHandler(fn) {
  onToast = fn;
}

export function syncSliderValue(slider) {
  if (!slider) return;
  slider.style.setProperty("--attr-min", slider.min || "0");
  slider.style.setProperty("--attr-max", slider.max || "100");
  slider.style.setProperty("--control-value", slider.value);
}

const initialSettings = loadSettings();
let prevVolume = initialSettings.volume > 0 ? initialSettings.volume : 1;
let isDraggingSeek = false;

export const state = {
  queue: [],         // [{ id, title, artist, album, albumId, artistId, coverArt, duration, starred }]
  index: -1,
  playing: false,
  shuffle: false,
  repeat: "off",     // off | all | one
  muted: false,
  mode: "normal",    // normal | radio | mixup
  radioSeed: null,   // { id, title, artist }
  radioPending: [],  // temas de /api/mezcla pendientes de bajar
  radioSeen: new Set(),
  radioSeenIds: [],
  radioUsedSeeds: new Set(),
  radioLastSeedKey: "",
  radioRefills: 0,
  radioBusy: false,
  radioDownloading: false,
  radioLastFailAt: 0,
  radioSaved: false,
  radioStatus: "",
  radioCount: 1,     // canciones de esta radio, contando la primera
  radioList: null,   // { id, ids } de la lista creada por «Guardar radios: todas»
  mixupFamily: "",
  mixupBusy: false,
  preview: null,     // { videoId, title, artist }
  gustosMap: {},     // clave norm(artist)|norm(title) -> "like"|"dislike"
  gustosById: {},    // videoId -> { gusto, titulo, artista }
  settings: initialSettings,
  finish: null,      // cola terminada: { track, phase: "ask" | "loading" }
  remote: null,      // { nombre } si se controla a otro dispositivo (Musiquita Connect)
};

let scrobbledNow = false;
let scrobbledSubmit = false;
let radioRunId = 0;
let adelantoOp = 0;   // un play o una radio más nuevos invalidan la búsqueda anterior
export function invalidarAdelanto() { return ++adelantoOp; }
export function adelantoSigue(op) { return op === adelantoOp; }

// --- Musiquita Connect: modo mando ---
let remote = null;   // null o interfaz de sync.js; con ella los controles mandan ordenes al otro dispositivo
const hooks = { beforePlay: null, archive:null, nextSource:null, stopAtEnd:false, afterPreviewPlay:null };
export function setAfterPreviewPlay(fn) { hooks.afterPreviewPlay = fn; }
export function listeningHooks(archive, nextSource) {
  hooks.archive = archive;
  hooks.nextSource = nextSource;
}
export function stopAtEnd(value) { hooks.stopAtEnd = value; }
export function setPrefetch(value) {
  state.settings.prefetch = value;
  saveSettings(state.settings);
}
function archive() {
  if (!remote && state.queue.length && state.index >= 0)
    hooks.archive?.(state.queue, state.index, Math.floor(currentSeconds()));
}

export function setRemote(r, info) {
  remote = r || null;
  state.remote = remote ? { nombre: (info && info.nombre) || "" } : null;
}

export function onBeforeLocalPlay(fn) {
  hooks.beforePlay = fn;
}

export function refresh() {
  notify();
}

export function haltRadio() {
  radioRunId++;
  state.radioPending = [];
  state.radioStatus = "";
}

export function isSeeking() {
  return isDraggingSeek;
}

export function currentSeconds() {
  return remote ? remote.posicion() : audio?.currentTime || 0;
}

export function durationSeconds() {
  const d = remote ? remote.duracion() : audio?.duration;
  return Number.isFinite(d) && d > 0 ? d : 0;
}

export function seekSeconds(sec) {
  if (remote) remote.seek(Math.max(0, sec));
  else audio.currentTime = Math.max(0, sec);
}

// Toma una cola recibida de otro dispositivo (transferencia). Devuelve "ok" | "bloqueado" | "error" | "pausado".
export function adoptQueue(tracks, index, { posicion = 0, reproducir = true, volumen = null } = {}) {
  archive();
  stopPreview();
  radioRunId++;
  state.mode = "normal";
  state.radioSeed = null;
  state.radioPending = [];
  state.radioStatus = "";
  state.radioSaved = false;
  state.mixupFamily = "";
  state.queue = tracks.map(normalizeSong);
  state.index = Math.max(0, Math.min(index, state.queue.length - 1));
  const track = state.queue[state.index];
  if (!track) return Promise.resolve("error");
  if (volumen !== null && volumen !== undefined) setVolume(volumen);
  scrobbledNow = false;
  scrobbledSubmit = false;
  audio.src = urlDelTema(track);
  audio.muted = state.muted;
  if (posicion > 1) {
    const src = audio.src;
    audio.addEventListener("loadedmetadata", () => {
      if (audio.src !== src) return;        // ya suena otro tema: no saltar en él
      if (!audio.duration || posicion < audio.duration) audio.currentTime = posicion;
    }, { once: true });
  }
  updateMediaSession(track);
  saveQueueState();
  if (!reproducir) {
    state.playing = false;
    notify();
    return Promise.resolve("pausado");
  }
  return audio.play().then(
    () => {
      state.playing = true;
      if (!track.yt) {
        sub.scrobble(track.id, false).catch(() => {});
        scrobbledNow = true;
      }
      notify();
      return "ok";
    },
    (e) => {
      state.playing = false;
      notify();
      return e && e.name === "NotAllowedError" ? "bloqueado" : "error";
    }
  );
}

function seedIdent(track) {
  return track?.id || trackKey(track?.artist, track?.title);
}

export function pickNextRadioSeed(queue, originalSeed, usedSeeds, lastSeedKey = "") {
  if (!Array.isArray(queue) || !queue.length) return null;
  const origArtist = norm(mainArtist(originalSeed?.artist));
  const rev = [...queue].reverse();
  if (origArtist) {
    const sameArtist = rev.find(
      (t) => !usedSeeds.has(seedIdent(t)) && norm(mainArtist(t.artist)) === origArtist
    );
    if (sameArtist) return { seed: sameArtist, resetUsed: false };
  }
  const unused = rev.find((t) => !usedSeeds.has(seedIdent(t)));
  if (unused) return { seed: unused, resetUsed: false };
  const wrapped = rev.find((t) => seedIdent(t) !== lastSeedKey) || queue[queue.length - 1];
  return { seed: wrapped, resetUsed: true };
}

export function saveQueueState({ passive = false } = {}) {
  try {
    // Pausar, cerrar o completar metadatos no debe pisar las ediciones de otra pestaña.
    if (passive && (remote || storage?.getItem(QUEUE_KEY) !== lastSnapshot)) return;
    const len = state.queue.length;
    const start = len > QUEUE_PERSIST_MAX
      ? Math.max(0, Math.min(state.index - 50, len - QUEUE_PERSIST_MAX))
      : 0;
    const slim = state.queue.slice(start, start + QUEUE_PERSIST_MAX).map((t) => ({
      id: t.id, title: t.title, artist: t.artist, album: t.album,
      albumId: t.albumId, artistId: t.artistId, coverArt: t.coverArt,
      duration: t.duration, starred: t.starred, year: t.year || "", yt: t.yt || "",
    }));
    const savedIndex = state.index >= 0 ? Math.max(0, state.index - start) : -1;
    const snapshot = JSON.stringify({
      queue: slim,
      index: savedIndex,
      mode: state.mode === "radio" || state.mode === "mixup" ? state.mode : "normal",
      radioSeed: state.mode === "radio" ? state.radioSeed : null,
      radioCount: state.radioCount,
      radioList: state.mode === "radio" ? state.radioList : null,
      mixupFamily: state.mixupFamily,
      time: Math.floor(audio?.currentTime || 0),
    });
    storage?.setItem(QUEUE_KEY, snapshot);
    lastSnapshot = snapshot;
  } catch { /* quota */ }
}

export function restoreQueueState() {
  try {
    lastSnapshot = storage?.getItem(QUEUE_KEY);
    const saved = JSON.parse(lastSnapshot || "null");
    if (!saved || !Array.isArray(saved.queue) || !saved.queue.length) return;
    state.queue = saved.queue;
    state.index = Math.max(0, Math.min(saved.index || 0, saved.queue.length - 1));
    state.mode = saved.mode || "normal";
    state.radioSeed = state.mode === "radio" ? (saved.radioSeed || null) : null;
    state.radioCount = Number(saved.radioCount) || saved.queue.length;
    state.radioList = state.mode === "radio" ? saved.radioList || null : null;
    state.radioSaved = Boolean(state.radioList?.id);
    state.radioPending = [];
    state.radioSeen = new Set(saved.queue.map((t) => trackKey(t.artist, t.title)));
    state.radioSeenIds = [];
    state.radioUsedSeeds = new Set();
    state.radioLastSeedKey = "";
    state.radioRefills = 0;
    state.radioLastFailAt = 0;
    state.mixupFamily = saved.mixupFamily || "";
    const track = state.queue[state.index];
    if (track && audio) {
      audio.src = urlDelTema(track);
      audio.volume = state.settings.volume ?? 1;
      if (saved.time > 0) {
        const src = audio.src;
        audio.addEventListener("loadedmetadata", () => {
          if (audio.src !== src) return;
          if (saved.time < (audio.duration || 0)) audio.currentTime = saved.time;
        }, { once: true });
      }
      updateMediaSession(track);
    }
    notify();
  } catch { /* corrupt */ }
}

function notify() {
  settleFinish();
  for (const fn of listeners) fn(state);
}

// --- Final de la cola: preguntar si se sigue, o esperar a lo que ya venía de camino ---
let waiting = null;   // canción en la que se quedó la cola mientras llegan más

const moreComing = () => preparingRadio() || (state.mode === "radio"
  && (state.radioBusy || state.radioDownloading || state.radioPending.length > 0));

function settleFinish() {
  const track = state.queue[state.index];
  if (state.playing || remote || (state.finish && (state.finish.track !== track || state.index + 1 < state.queue.length))) state.finish = null;
  if (!waiting) return;
  if (state.playing || remote || waiting !== track) { waiting = null; return; }
  if (state.index + 1 < state.queue.length) {
    waiting = null;
    playIndex(state.index + 1, { passive: true });
  } else if (!moreComing()) {
    waiting = null;
    state.finish = { track, phase: "ask" };
  }
}

function queueFinished() {
  state.playing = false;
  const track = state.queue[state.index], { atEnd } = state.settings;
  if (moreComing()) waiting = track;
  else if (atEnd === "go" && state.mode === "normal" && state.queue.length > 1) return void continueList();
  else if (atEnd !== "stop") state.finish = { track, phase: "ask" };
  notify();
}

/** Sigue la cola terminada con música parecida a su última canción. */
export async function continueList() {
  const track = state.queue[state.index];
  if (!track || remote || state.playing || state.finish?.phase === "loading") return;
  const mode = state.mode;
  state.mode = "normal";   // una radio completa también se puede alargar
  state.finish = { track, phase: "loading" };
  waiting = track;
  await continueWithRadio(track);
  if (state.mode === "normal" && state.queue[state.index] === track) state.mode = mode;
}

export function dismissFinish() {
  waiting = null;
  state.finish = null;
  notify();
}

export function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function setQueueOptions(patch) {
  Object.assign(state.settings, patch);
  saveSettings(state.settings);
  notify();
  if ("radioLength" in patch) maybeRefill();
}

// Canciones que aún caben en la radio según el largo elegido.
function radioRoom() {
  const max = state.settings.radioLength;
  return max ? Math.max(0, max - state.radioCount) : Infinity;
}
function radioLabel() {
  return radioRoom() ? `Radio infinita (${state.queue.length} temas)` : `Radio completa (${state.queue.length} temas)`;
}
function addToRadio(song) {
  state.queue.push(song);
  state.radioCount++;
  state.radioSaved = false;
}

// «Guardar radios: todas»: la lista nace al llegar a la segunda canción y crece con la radio.
let savingRadio = false;
let saveAgain = false;
async function autoSaveRadio() {
  if (savingRadio) { saveAgain = true; return; }
  if (remote || state.mode !== "radio" || state.settings.radioSave !== "auto") return;
  const current = state.queue[state.index];
  // Si la radio continúa otra cola, la lista empieza donde empieza la radio.
  const songs = () => {
    const ids = state.queue.map(t => t.id);
    const desde = Math.max(0, ids.lastIndexOf(state.radioSeed?.id));
    return ids.slice(desde).filter(id => id && !String(id).startsWith("yt:"));
  };
  if (!state.radioList && (!current || current.id === state.radioSeed?.id)) return;
  if (state.radioList?.failed) return;
  const runId = radioRunId;
  savingRadio = true;
  try {
    if (!state.radioList) {
      const now = new Date();
      const ids = songs();
      if (!ids.length) return;
      const name = `Radio: ${state.radioSeed?.title || current.title} · ${now.getDate()}/${now.getMonth() + 1}`;
      const list = (await sub.createPlaylist(name, ids))?.playlist?.id;
      if (runId !== radioRunId) return;
      state.radioList = list ? { id: list, ids } : { failed: true };
    } else {
      const { id, ids } = state.radioList;
      const fresh = songs().filter(song => !ids.includes(song));
      if (fresh.length) {
        await sub.updatePlaylist(id, { songIdToAdd: fresh });
        ids.push(...fresh);
      }
      if (runId !== radioRunId) return;
    }
    state.radioSaved = !state.radioList.failed;
    saveQueueState({ passive: true });
    notify();
  } catch {
    if (runId === radioRunId) state.radioList = { failed: true };   // un intento por radio
  } finally {
    savingRadio = false;
    // Lo que se añadió mientras se guardaba también entra en la lista.
    if (saveAgain) { saveAgain = false; void autoSaveRadio(); }
  }
}

export function setAutoRadio(val) {
  state.settings.autoRadio = Boolean(val);
  saveSettings(state.settings);
  notify();
}

// Los pulgares que el servidor aún no ha recibido se guardan y se reintentan.
const GUSTOS_PENDIENTES = "musikita_gustos_pendientes";
const gustosEnVuelo = new Map();
const GUSTO_CADUCA = 30 * 86400_000;   // una marca más vieja ya no representa nada
const usuarioActual = () => cuenta.getAuth?.()?.user?.toLowerCase() || "";

let pendientesEnMemoria = null;   // solo si localStorage no admite escribir

function leerPendientes() {
  try {
    const todos = pendientesEnMemoria || JSON.parse(storage?.getItem(GUSTOS_PENDIENTES)) || {};
    return Object.fromEntries(Object.entries(todos).filter(([, p]) => Date.now() - p.n < GUSTO_CADUCA));
  } catch { return {}; }
}

function ponerPendiente(clave, dato) {
  const todos = leerPendientes();
  if (dato) todos[clave] = dato;
  else delete todos[clave];
  try {
    storage.setItem(GUSTOS_PENDIENTES, JSON.stringify(todos));
    pendientesEnMemoria = null;
  } catch {
    pendientesEnMemoria = todos;
    // sin sitio: de lo que ya estaba guardado se quita solo la marca vieja de esta canción
    try {
      const guardados = JSON.parse(storage.getItem(GUSTOS_PENDIENTES)) || {};
      delete guardados[clave];
      storage.setItem(GUSTOS_PENDIENTES, JSON.stringify(guardados));
    } catch { /* se conserva lo que había: borrarlo todo perdería las demás */ }
  }
}

// Un envío por canción a la vez: una marca vieja no puede llegar después de la nueva.
function entregarGusto(clave) {
  let envio = gustosEnVuelo.get(clave);
  if (!envio) {
    // el candado evita que dos pestañas envíen a la vez la misma canción
    const vaciar = () => vaciarGusto(clave);
    const candados = globalThis.navigator?.locks;
    envio = (candados ? candados.request(`musikita-gusto:${clave}`, vaciar) : vaciar()).finally(() => gustosEnVuelo.delete(clave));
    gustosEnVuelo.set(clave, envio);
  }
  return envio;
}

async function vaciarGusto(clave) {
  for (;;) {
    const dato = leerPendientes()[clave];
    if (!dato || dato.usuario !== usuarioActual()) return;
    const sigueIgual = () => leerPendientes()[clave]?.n === dato.n;
    try {
      // la favorita se cambia antes; si falla, se reintenta todo junto
      const fav = dato.fav || (dato.quitar && { id: dato.quitar, valor: false });
      if (fav) await sub[fav.valor ? "star" : "unstar"](fav.id, "song").catch((error) => {
        // 400 / 404: la canción ya no está; el gusto se manda igual
        if (error.status !== 400 && error.status !== 404) throw error;
        if (fav.valor) {   // el alta se rechazó: no puede seguir pintada como favorita
          state.queue.filter((t) => t.id === fav.id).forEach((t) => { t.starred = false; });
          notify();
        }
      });
      if (!sigueIgual()) continue;
      await ytm.gusto({ artista: dato.artista, titulo: dato.titulo, gusto: dato.gusto });
    } catch (error) {
      if (!sigueIgual()) continue;
      if (error.status === 400 || error.status === 404) ponerPendiente(clave, null);
      throw error;
    }
    if (sigueIgual()) ponerPendiente(clave, null);
  }
}

const claveGusto = (track) =>
  `${usuarioActual()}|${norm(mainArtist(track.artist))}|${norm(track.title)}`;

let ultimoGusto = 0;
function enviarGusto(track, gusto, fav) {
  const usuario = usuarioActual();
  const clave = claveGusto(track);
  ultimoGusto = Math.max(Date.now(), ultimoGusto + 1);
  // lo nuevo no puede olvidar ni dejar puesta una favorita que aún va de camino
  const previo = leerPendientes()[clave];
  const id = previo?.fav?.id || previo?.quitar;
  if (!fav && id) {
    if (gusto !== "like") fav = { id, valor: false };
    else if (previo.fav?.valor) fav = previo.fav;
  }
  ponerPendiente(clave, { usuario, artista: track.artist, titulo: track.title, gusto, fav, n: ultimoGusto });
  return entregarGusto(clave);
}

export function reintentarGustos() {
  return Promise.all(Object.keys(leerPendientes()).map(clave => entregarGusto(clave).catch(() => {})));
}

if (typeof globalThis.window?.addEventListener === "function" && typeof document?.addEventListener === "function") {
  window.addEventListener("online", () => void reintentarGustos());
  document.addEventListener("visibilitychange", () => { if (!document.hidden) void reintentarGustos(); });
}

export async function loadGustos() {
  try {
    const antes = leerPendientes();
    const data = await ytm.gustos();
    state.gustosById = data || {};
    const map = {};
    for (const g of Object.values(state.gustosById)) {
      if (g?.titulo) {
        map[`${norm(mainArtist(g.artista))}|${norm(g.titulo)}`] = g.gusto;
      }
    }
    for (const p of Object.values({ ...antes, ...leerPendientes() })) {
      if (p.usuario !== usuarioActual()) continue;
      const k = `${norm(mainArtist(p.artista))}|${norm(p.titulo)}`;
      if (p.gusto === "nada") delete map[k];
      else map[k] = p.gusto;
    }
    state.gustosMap = map;
    notify();
    void reintentarGustos();
  } catch {
    // silencioso
  }
}

export function getTrackGusto(track) {
  if (!track) return null;
  const k = `${norm(mainArtist(track.artist))}|${norm(track.title)}`;
  return state.gustosMap[k] || null;
}

function updateMediaSession(track) {
  void reintentarGustos();
  if (!("mediaSession" in navigator) || !track) return;
  const art = coverUrl(track.coverArt || track.albumId, 300);
  navigator.mediaSession.metadata = new MediaMetadata({
    title: track.title || "",
    artist: track.artist || "",
    album: track.album || "",
    artwork: [{ src: art, sizes: "300x300" }],
  });
}

function resetRadioTracking() {
  state.radioPending = [];
  state.radioSeen = new Set();
  state.radioSeenIds = [];
  state.radioUsedSeeds = new Set();
  state.radioLastSeedKey = "";
  state.radioRefills = 0;
  state.radioBusy = false;
  state.radioDownloading = false;
  state.radioLastFailAt = 0;
  state.radioCount = 1;
  state.radioList = null;
}

function playIndex(idx, { passive = false, posicion = 0 } = {}) {
  if (idx < 0 || idx >= state.queue.length) return;
  if (hooks.beforePlay) hooks.beforePlay();
  stopPreview();
  state.index = idx;
  const track = state.queue[idx];
  scrobbledNow = false;
  scrobbledSubmit = false;
  if (audio) {
    audio.src = (track.yt ? null : hooks.nextSource?.(track.id)) || urlDelTema(track);
    audio.volume = state.muted ? 0 : (state.settings.volume ?? 1);
    audio.muted = state.muted;
    if (posicion > 1) {
      const src = audio.src;
      audio.addEventListener("loadedmetadata", () => {
        if (audio.src !== src) return;        // ya suena otro tema: no saltar en él
        if (!audio.duration || posicion < audio.duration) audio.currentTime = posicion;
      }, { once: true });
    }
    audio.play().catch(() => {});
  }
  state.playing = true;
  updateMediaSession(track);
  if (!track.yt) {
    sub.scrobble(track.id, false).catch(() => {});
    scrobbledNow = true;
  }
  notify();
  saveQueueState({ passive });
  maybeRefill();
  void autoSaveRadio();
  // «Seguir sola»: la música siguiente se busca durante la última canción, para que no haya corte.
  if (state.settings.atEnd === "go" && state.mode === "normal" && state.repeat === "off" && !state.shuffle
    && state.queue.length > 1 && idx === state.queue.length - 1) void continueWithRadio(track);
}

export function playQueue(tracks, startIndex = 0) {
  if (!tracks || !tracks.length) return;
  archive();
  adelantoOp++;
  radioRunId++;
  state.mode = "normal";
  state.radioSeed = null;
  resetRadioTracking();
  state.radioStatus = "";
  state.radioSaved = false;
  state.mixupFamily = "";
  state.queue = tracks.map(normalizeSong);
  playIndex(startIndex);
}

export function playShuffled(tracks) {
  if (!tracks || !tracks.length) return;
  const copy = [...tracks];
  for (let i = copy.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [copy[i], copy[j]] = [copy[j], copy[i]];
  }
  state.shuffle = true;
  playQueue(copy, 0);
}

export function playSingle(song) {
  adelantoOp++;
  if (state.settings.autoRadio) {
    startRadioFromSong(song);
    return;
  }
  archive();
  const track = normalizeSong(song);
  radioRunId++;
  state.queue = [track];
  resetRadioTracking();
  state.radioSeen = new Set([trackKey(track.artist, track.title)]);
  state.radioSaved = false;
  state.mixupFamily = "";
  state.mode = "normal";
  state.radioSeed = null;
  state.radioStatus = "";
  playIndex(0);
}

function setRadioSeed(track) {
  radioRunId++;
  resetRadioTracking();
  state.radioSeen = new Set(state.queue.map(t => trackKey(t.artist, t.title)));
  state.radioUsedSeeds = new Set([seedIdent(track)]);
  state.radioLastSeedKey = seedIdent(track);
  state.radioSaved = false;
  state.mixupFamily = "";
  state.mode = "radio";
  state.radioSeed = { id: track.id, title: track.title, artist: track.artist };
}

export function startRadioFromSong(song, { posicion = 0 } = {}) {
  adelantoOp++;
  archive();
  const track = normalizeSong(song);
  state.queue = [track];
  setRadioSeed(track);
  state.radioStatus = "Preparando radio...";
  state.radioBusy = true;
  playIndex(0, { posicion });
  startAutoRadio(track, radioRunId);
}

let pendingRadio = null;
export function preparingRadio() {
  return pendingRadio?.track === state.queue[state.index] && pendingRadio?.run === radioRunId;
}

// La radio pedida desde Ahora suena se añade tras la cola existente. Hasta tener
// candidatos válidos tampoco se interrumpe el relleno de una mezcla en curso.
export async function continueWithRadio(track) {
  if (!track || remote || track !== state.queue[state.index] || state.mode === "radio" || preparingRadio()) return;
  const job = { track, run: radioRunId };
  pendingRadio = job;
  const current = () => !remote && pendingRadio === job && preparingRadio();
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 30000);
  notify();
  try {
    const res = await ytm.mezcla({
      artista: track.artist, titulo: track.title, semilla_artista: track.artist,
      incluir_semilla: 0, n: RADIO_INITIAL_SIZE,
    }, controller.signal);
    if (!current()) return;
    const tracks = (res.temas || []).filter(t => t.id && t.titulo);
    const known = tracks.filter(t => t.ya);
    const resolved = new Map();
    for (let i = 0; i < known.length; i += 5) {
      await Promise.all(known.slice(i,i+5).map(async t => {
        const song = await findSongInNavidrome(t.artista, t.titulo, false, controller.signal).catch(() => null);
        if (song) resolved.set(t.id, song);
      }));
      if (!current()) return;
      if (controller.signal.aborted) throw new Error();
    }
    const ids = new Set(state.queue.map(t => t.id));
    const seen = new Set(state.queue.map(t => trackKey(t.artist, t.title)));
    const videos = new Set();
    const additions = [], pending = [];
    for (const t of tracks) {
      const key = trackKey(t.artista, t.titulo);
      const song = resolved.get(t.id);
      if (seen.has(key) || videos.has(t.id) || (t.ya && (!song || ids.has(song.id)))) continue;
      seen.add(key);
      videos.add(t.id);
      if (song) { ids.add(song.id); additions.push(song); }
      else pending.push(t);
    }
    if (!videos.size) return onToast("No hay temas nuevos para esta radio");
    setRadioSeed(track);
    state.radioSeen = seen;
    state.radioSeenIds = [...videos];
    additions.splice(radioRoom());
    additions.forEach(addToRadio);
    pending.splice(radioRoom());
    state.radioPending = pending;
    state.radioStatus = "Radio al final de la cola";
    saveQueueState({ passive:true });
    if (pending.length) void pumpRadioDownloads(radioRunId);
    onToast("Radio añadida al final de la cola");
  } catch {
    if (current()) onToast("No se pudo preparar la radio. Tu cola sigue igual.");
  } finally {
    clearTimeout(timer);
    if (pendingRadio === job) { pendingRadio = null; notify(); }
  }
}

export function addToQueue(song, next = false) {
  if (remote) {
    remote.encolar([song.id], next);
    onToast(next ? "Añadido a continuación" : "Añadido a la cola");
    return;
  }
  const track = normalizeSong(song);
  if (!state.queue.length) {
    playQueue([track], 0);
    return;
  }
  if (next && state.index >= 0) {
    // Esta operación cambia expresamente el orden, no es un añadido al final.
    removalOrders.delete(state.queue);
    state.queue.splice(state.index + 1, 0, track);
  } else {
    state.queue.push(track);
  }
  state.radioSaved = false;
  onToast(next ? "Añadido a continuación" : "Añadido a la cola");
  notify();
  saveQueueState();
}

export function addManyToQueue(songs) {
  if (!songs || !songs.length) return;
  if (remote) {
    remote.encolar(songs.map((x) => x.id), false);
    onToast(`${songs.length} temas añadidos a la cola`);
    return;
  }
  const tracks = songs.map(normalizeSong);
  if (!state.queue.length) {
    playQueue(tracks, 0);
    return;
  }
  state.queue.push(...tracks);
  state.radioSaved = false;
  onToast(`${tracks.length} temas añadidos a la cola`);
  notify();
  saveQueueState();
}

export function jumpTo(idx) {
  if (remote) return remote.saltar(idx);
  playIndex(idx);
}

// La posición pertenece a la aparición concreta del tema, incluso si se
// repite. Las referencias débiles permiten liberar temas una vez caducado
// «Deshacer», también en una radio que sigue añadiendo canciones.
const removalOrders = new WeakMap();
function queueOrder(queue) {
  if (!removalOrders.has(queue)) removalOrders.set(queue, { rank:new WeakMap(), next:0 });
  const order = removalOrders.get(queue);
  for (const track of queue) {
    if (!order.rank.has(track)) order.rank.set(track, order.next++);
  }
  return order;
}

export function undoMoveIndex(currentIdx, fromIdx, toIdx) {
  if (currentIdx === toIdx) return fromIdx;
  if (toIdx < currentIdx && fromIdx >= currentIdx) return currentIdx - 1;
  if (toIdx > currentIdx && fromIdx <= currentIdx) return currentIdx + 1;
  return currentIdx;
}

export function moveQueueItem(fromIdx, toIdx) {
  if (remote) return onToast("Desde el mando no se puede editar la cola");
  const len = state.queue.length;
  if (fromIdx < 0 || fromIdx >= len || toIdx < 0 || toIdx >= len || fromIdx === toIdx) return;
  const prevQueue = state.queue.slice();
  const [moved] = state.queue.splice(fromIdx, 1);
  state.queue.splice(toIdx, 0, moved);
  if (state.index === fromIdx) {
    state.index = toIdx;
  } else if (fromIdx < state.index && toIdx >= state.index) {
    state.index--;
  } else if (fromIdx > state.index && toIdx <= state.index) {
    state.index++;
  }
  const snapshot = state.queue.slice();
  saveQueueState();
  notify();
  onToast("Orden de la cola actualizado", () => {
    if (remote) return onToast("Desde el mando no se puede editar la cola");
    if (state.queue.length !== snapshot.length || state.queue.some((t, i) => t !== snapshot[i])) {
      return onToast("La cola ha cambiado");
    }
    const restoredIdx = undoMoveIndex(state.index, fromIdx, toIdx);
    state.queue.splice(0, state.queue.length, ...prevQueue);
    state.index = Math.max(0, Math.min(restoredIdx, prevQueue.length - 1));
    saveQueueState();
    notify();
  });
}

export function removeFromQueue(idx) {
  if (remote) return onToast("Desde el mando no se puede editar la cola");
  if (idx < 0 || idx >= state.queue.length) return;
  const order = queueOrder(state.queue);
  if (state.queue.length === 1) archive();
  const [removed] = state.queue.splice(idx, 1);
  const rank = order.rank.get(removed);
  const wasCurrent = idx === state.index;
  const position = wasCurrent ? currentSeconds() : 0;
  const playing = wasCurrent && state.playing;
  const undo = () => {
    if (remote || removalOrders.get(state.queue) !== order) return onToast("La cola ha cambiado");
    if (!state.queue.length) {
      adoptQueue([removed], 0, { posicion:position, reproducir:playing });
      order.rank.set(state.queue[0], rank);
      removalOrders.set(state.queue, order);
      return;
    }
    const next = state.queue.findIndex(t => (order.rank.get(t) ?? Infinity) > rank);
    const at = next < 0 ? state.queue.length : next;
    state.queue.splice(at, 0, removed);
    if (at <= state.index) state.index++;
    saveQueueState();
    notify();
  };
  onToast("Quitado de la cola", undo);
  if (idx < state.index) state.index--;
  else if (wasCurrent) {
    if (state.queue.length) {
      playIndex(Math.min(idx, state.queue.length - 1));
      if (!playing) audio?.pause();
    }
    else {
      clearQueue();
      removalOrders.set(state.queue, order);
    }
    return;
  }
  notify();
  saveQueueState();
}

export function clearQueue() {
  if (remote) return onToast("Desde el mando no se puede editar la cola");
  archive();
  radioRunId++;
  if (audio) {
    audio.pause();
    audio.removeAttribute("src");
  }
  state.queue = [];
  state.index = -1;
  state.playing = false;
  state.mode = "normal";
  state.radioSeed = null;
  resetRadioTracking();
  state.radioStatus = "";
  state.mixupFamily = "";
  renderProgress(0, 0, true);
  notify();
  saveQueueState();
}

export function togglePlay() {
  if (remote) return remote.toggle();
  if (!state.queue.length) return;
  if (audio.paused) {
    stopPreview();
    state.playing = true;
    audio.play().catch(() => {
      if (audio.paused) {
        state.playing = false;
        notify();
      }
    });
  } else {
    audio.pause();
    state.playing = false;
  }
  notify();
}

export function nextTrack({ passive = false } = {}) {
  if (remote) return remote.next();
  if (!state.queue.length) return;
  if (state.repeat === "one") {
    audio.currentTime = 0;
    audio.play().catch(() => {});
    return;
  }
  if (state.shuffle && state.queue.length > 1) {
    let r = state.index;
    while (r === state.index) r = Math.floor(Math.random() * state.queue.length);
    playIndex(r, { passive });
    return;
  }
  if (state.index + 1 < state.queue.length) {
    playIndex(state.index + 1, { passive });
  } else if (state.repeat === "all") {
    playIndex(0, { passive });
  } else if (passive) {
    queueFinished();
  } else {
    state.playing = false;
    notify();
  }
}

export function prevTrack() {
  if (remote) return remote.prev();
  if (!state.queue.length) return;
  if (audio.currentTime > 4) {
    audio.currentTime = 0;
    return;
  }
  if (state.index > 0) playIndex(state.index - 1);
  else audio.currentTime = 0;
}

export function toggleShuffle() {
  state.shuffle = !state.shuffle;
  notify();
}

export function cycleRepeat() {
  const order = ["off", "all", "one"];
  state.repeat = order[(order.indexOf(state.repeat) + 1) % order.length];
  notify();
}

export function setVolume(v) {
  if (remote) return remote.volumen(v);
  const val = Math.max(0, Math.min(1, Number(v)));
  if (val > 0) {
    prevVolume = val;
    state.muted = false;
    audio.muted = false;
    previewAudio.muted = false;
  } else {
    state.muted = true;
  }
  audio.volume = val;
  previewAudio.volume = val;
  state.settings.volume = val;
  saveSettings(state.settings);
  for (const volBar of [document.getElementById("vol-bar"), document.getElementById("np-vol-bar")]) {
    if (!volBar) continue;
    volBar.value = String(val);
    volBar.setAttribute("aria-valuetext", `${Math.round(val * 100)}%`);
    syncSliderValue(volBar);
  }
  notify();
}

export function toggleMute() {
  if (remote) return remote.toggleMute();
  if (state.muted || state.settings.volume === 0) {
    const restore = prevVolume > 0 ? prevVolume : 0.8;
    setVolume(restore);
  } else {
    prevVolume = state.settings.volume || 1;
    state.muted = true;
    audio.muted = true;
    previewAudio.muted = true;
    for (const volBar of [document.getElementById("vol-bar"), document.getElementById("np-vol-bar")]) {
      if (!volBar) continue;
      volBar.value = "0";
      volBar.setAttribute("aria-valuetext", "Silenciado");
      syncSliderValue(volBar);
    }
    notify();
  }
}

export function setDraggingSeek(dragging) {
  isDraggingSeek = Boolean(dragging);
}

// Una sola lectura para las dos barras, también al controlar otro dispositivo.
export function renderProgress(cur = currentSeconds(), dur = durationSeconds(), preview = false) {
  if (!hasDom || (isDraggingSeek && !preview)) return;
  const total = Number.isFinite(dur) && dur > 0 ? dur : Number(state.queue[state.index]?.duration) || 0;
  const time = formatTime(cur), end = formatTime(total);
  const fraction = total > 0 ? Math.max(0, Math.min(1, cur / total)) : 0;
  const value = String(Math.round(fraction * 1000));
  for (const prefix of ["p", "np"]) {
    const seek = document.getElementById(prefix === "p" ? "seek-bar" : "np-seek-bar");
    if (!seek || (!preview && seek.matches(":active"))) continue;
    const pos = document.getElementById(prefix + "-cur");
    const duration = document.getElementById(prefix + "-dur");
    if (pos && pos.textContent !== time) pos.textContent = time;
    if (duration && duration.textContent !== end) duration.textContent = end;
    const label = time + " de " + end;
    if (seek.getAttribute("aria-valuetext") !== label) seek.setAttribute("aria-valuetext", label);
    if (seek.value !== value) seek.value = value;
    if (seek.style.getPropertyValue("--control-value") !== value) syncSliderValue(seek);
  }
}

export function previewSeekFraction(frac) {
  const dur = durationSeconds() || Number(state.queue[state.index]?.duration) || 0;
  if (!Number.isFinite(dur) || dur <= 0) return;
  renderProgress(Math.max(0, Math.min(1, frac)) * dur, dur, true);
}

export function seekFraction(frac) {
  isDraggingSeek = false;
  const seekEl = document.getElementById("seek-bar");
  if (seekEl) syncSliderValue(seekEl);
  if (remote) {
    const d = remote.duracion();
    if (d > 0) remote.seek(Math.max(0, Math.min(1, frac)) * d);
    return;
  }
  if (!audio.duration || !Number.isFinite(audio.duration)) return;
  audio.currentTime = Math.max(0, Math.min(audio.duration, frac * audio.duration));
}

export function seekRelative(deltaSec) {
  if (remote) {
    const d = remote.duracion();
    if (d > 0) remote.seek(Math.max(0, Math.min(d, remote.posicion() + deltaSec)));
    return;
  }
  if (!audio.duration || !Number.isFinite(audio.duration)) return;
  audio.currentTime = Math.max(0, Math.min(audio.duration, (audio.currentTime || 0) + deltaSec));
}

// Un tema elegido en Descubrir sustituye la cola y suena en el reproductor,
// con videoclip y letra. El icono de radio deja ese tema el primero.
export async function playPreview(videoId, title, artist, extra = {}) {
  if (!videoId && !title && !artist) return;
  const op = ++adelantoOp;
  stopPreview();
  const song = await temaDeAdelanto(videoId, title, artist, extra || {});
  if (op !== adelantoOp) return;
  if (!song) return onToast("No pude reproducir este tema");
  playSingle(song);
  hooks.afterPreviewPlay?.();
}

export function stopPreview() {
  if (!state.preview) return;
  previewAudio?.pause();
  previewAudio?.removeAttribute("src");
  state.preview = null;
  notify();
}

function videoDeSemilla(seed) {
  if (!seed) return "";
  let id = String(seed.videoId || seed.yt || "");
  if (!id) {
    const raw = String(seed.id || "");
    if (raw.startsWith("yt:")) id = raw.slice(3);
    else if (/^[A-Za-z0-9_-]{11}$/.test(raw)) id = raw;
  }
  return id.replace(/^yt:/, "").trim();
}

function semillaEnCurso() {
  const t = state.queue[state.index];
  if (!t) return null;
  return { videoId: t.yt || "", id: t.id, title: t.title, artist: t.artist, year: t.year, cover: t.coverArt };
}

export async function startRadioFromPreview(seed) {
  const op = ++adelantoOp;
  const base = seed || state.preview || semillaEnCurso();
  const videoId = videoDeSemilla(base);
  const title = base?.title || base?.titulo || "";
  const artist = base?.artist || base?.artista || "";
  if (!videoId && !title && !artist) return;
  if (remote) return onToast("Desconecta el modo mando para iniciar una radio nueva");
  stopPreview();
  const song = await temaDeAdelanto(videoId, title, artist, base || {});
  if (op !== adelantoOp) return;
  if (!song) return onToast("No se pudo preparar este tema");
  const actual = state.queue[state.index];
  const misma = Boolean(actual && ((song.yt && actual.yt === song.yt) || (!song.yt && actual.id === song.id)));
  const posicion = misma && audio ? (audio.currentTime || 0) : 0;
  startRadioFromSong(song, { posicion });
  hooks.afterPreviewPlay?.();
}

// Likes / Dislikes sincronizados
export async function toggleLikeCurrent() {
  const track = state.queue[state.index];
  if (!track) return;
  const liked = Boolean(track.starred) || getTrackGusto(track) === "like";
  const nextGusto = liked ? "nada" : "like";
  const deBiblioteca = track.id && !track.yt && !String(track.id).startsWith("yt:");
  const fav = deBiblioteca ? { id: track.id, valor: !liked } : undefined;
  if (fav) track.starred = fav.valor;
  try {
    const k = `${norm(mainArtist(track.artist))}|${norm(track.title)}`;
    if (nextGusto === "nada") delete state.gustosMap[k];
    else state.gustosMap[k] = "like";
    notify();
    try {
      await enviarGusto(track, nextGusto, fav);
    } catch (e) {
      if (e.status === 400 || e.status === 404) throw e;
      onToast("Guardado. Se enviará cuando haya conexión");
      return;
    }
    onToast(liked ? "Quitado de favoritos" : "Marcado me gusta");
  } catch (e) {
    onToast(e.message || "Error al guardar gusto");
  }
}

export async function dislikeCurrent() {
  const track = state.queue[state.index];
  if (!track) return;
  const k = `${norm(mainArtist(track.artist))}|${norm(track.title)}`;
  state.gustosMap[k] = "dislike";
  onToast("No me gusta guardado");
  const deBiblioteca = track.id && !track.yt && !String(track.id).startsWith("yt:");
  // una canción con «no me gusta» no se queda como favorita
  const fav = track.starred && deBiblioteca ? { id: track.id, valor: false } : undefined;
  if (fav) track.starred = false;
  enviarGusto(track, "dislike", fav).catch(() => {});   // no bloquea el salto
  if (remote) {
    remote.next();
    return;
  }
  const idx = state.index;
  if (idx + 1 < state.queue.length) {
    playIndex(idx + 1);
  } else {
    nextTrack();
  }
}

// Mix It Up por familia
export async function startMixup(familia = "") {
  const runId = ++radioRunId;
  state.mode = "mixup";
  state.mixupFamily = familia;
  state.radioSeed = null;
  state.radioPending = [];
  state.radioSaved = false;
  state.radioStatus = "Cargando Mix It Up...";
  notify();
  try {
    const res = await ytm.mixup(state.settings.mixLength, familia);
    if (runId !== radioRunId) return;      // el usuario ya puso otra cosa
    state.mixupFamily = res.familia || familia;
    const songs = (res.temas || []).map(normalizeSong);
    if (!songs.length) {
      state.radioStatus = "";
      onToast("No hay temas en esta familia");
      notify();
      return;
    }
    archive();
    state.queue = songs;
    state.radioStatus = `Mix: ${state.mixupFamily}`;
    playIndex(0);
  } catch (e) {
    if (runId !== radioRunId) return;
    state.radioStatus = "";
    onToast(e.message || "Error en Mix It Up");
    notify();
  }
}

// Radio automática (mezcla YT + descarga silenciosa en background)
export async function findSongInNavidrome(artist, title, strict = false, signal) {
  const q = `${title} ${mainArtist(artist)}`.trim();
  const res = await sub.search(q, { artistCount: 0, albumCount: 0, songCount: 8, signal });
  const songs = res.song || [];
  const tNorm = norm(title);
  const aNorm = norm(mainArtist(artist));
  const exact = songs.find(
    (s) => norm(s.title) === tNorm && (!aNorm || norm(s.artist).includes(aNorm))
  );
  if (exact) return normalizeSong(exact);
  if (strict) return null;
  const partial = songs.find(
    (s) => norm(s.title).includes(tNorm) && (!aNorm || norm(s.artist).includes(aNorm))
  );
  return partial ? normalizeSong(partial) : null;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function rememberRadioId(id) {
  if (!id || state.radioSeenIds.includes(id)) return;
  state.radioSeenIds.push(id);
  if (state.radioSeenIds.length > RADIO_MAX_EXCLUIR * 2) {
    state.radioSeenIds = state.radioSeenIds.slice(-RADIO_MAX_EXCLUIR);
  }
}

function collectFreshMixTracks(temas) {
  const yaList = [];
  const faltaList = [];
  const seenIds = new Set(state.radioSeenIds);
  for (const t of temas) {
    const key = trackKey(t.artista, t.titulo);
    if ((t.id && seenIds.has(t.id)) || state.radioSeen.has(key)) continue;
    state.radioSeen.add(key);
    rememberRadioId(t.id);
    if (t.id) seenIds.add(t.id);
    if (t.ya) yaList.push(t);
    else faltaList.push(t);
  }
  return { yaList, faltaList };
}

async function resolveLibraryBatchToQueue(yaList, runId) {
  let added = 0;
  for (let i = 0; i < yaList.length; i += 5) {
    if (runId !== radioRunId || !radioRoom()) return added;
    const found = await Promise.all(
      yaList.slice(i, i + 5).map((t) => findSongInNavidrome(t.artista, t.titulo).catch(() => null))
    );
    if (runId !== radioRunId) return added;
    for (const s of found) {
      if (s && radioRoom() && !state.queue.some((q) => q.id === s.id)) {
        addToRadio(s);
        added++;
      }
    }
    if (added > 0) {
      saveQueueState({ passive:true });
      void autoSaveRadio();
    }
    state.radioStatus = `Radio: ${state.queue.length} en cola`;
    notify();
  }
  return added;
}

async function startAutoRadio(seedTrack, runId) {
  state.radioBusy = true;
  try {
    const params = {
      artista: seedTrack.artist,
      titulo: seedTrack.title,
      semilla_artista: seedTrack.artist,
      n: RADIO_INITIAL_SIZE,
    };
    if (seedTrack.yt) params.video = seedTrack.yt;
    const res = await ytm.mezcla(params);
    if (runId !== radioRunId) return;
    const rawAll = res.temas || [];
    if (seedTrack.yt) rememberRadioId(seedTrack.yt);
    else if (rawAll[0]?.id && esSemillaMix(rawAll[0], seedTrack)) rememberRadioId(rawAll[0].id);
    const { yaList, faltaList } = collectFreshMixTracks(rawAll.filter((t) => !esSemillaMix(t, seedTrack)));

    await resolveLibraryBatchToQueue(yaList, runId);
    if (runId !== radioRunId) return;

    state.radioPending = faltaList;
    if (faltaList.length) {
      void pumpRadioDownloads(runId);
    } else if (state.queue.length <= 1) {
      state.radioStatus = "Radio sin temas nuevos";
      notify();
    }
  } catch (e) {
    if (runId !== radioRunId) return;
    state.radioStatus = `Radio: ${e.message || "error"}`;
    notify();
  } finally {
    if (runId === radioRunId) {
      state.radioBusy = false;
      const remaining = state.queue.length - 1 - state.index;
      if (!state.radioPending.length && state.queue.length >= 2 && remaining <= RADIO_REFILL_AHEAD) {
        void maybeRefill();
      }
      if (waiting) notify();
    }
  }
}

async function pumpRadioDownloads(runId) {
  if (state.radioDownloading) return;
  state.radioDownloading = true;
  try {
    while (runId === radioRunId && state.radioPending.length > 0) {
      if (!radioRoom()) { state.radioPending = []; break; }
      const ahead = state.queue.length - 1 - state.index;
      const lookahead = state.radioRefills > 0 ? RADIO_LOOKAHEAD_REFILL : RADIO_LOOKAHEAD_INITIAL;
      if (ahead >= lookahead) {
        state.radioStatus = `Radio lista (${state.radioPending.length} por bajar)`;
        notify();
        await sleep(2500);
        continue;
      }

      const item = state.radioPending.shift();
      state.radioStatus = `Bajando para radio: ${item.titulo}`;
      notify();
      try {
        await ytm.bajar({
          tipo: "tema",
          id: item.id,
          titulo: item.titulo,
          artista: item.artista,
          portada: item.portada || "",
          silencio: true,
        });
        for (let tries = 0; tries < 45; tries++) {
          if (runId !== radioRunId) return;
          await sleep(1500);
          const cola = await ytm.cola().catch(() => []);
          const job = cola.find((j) => j.id === item.id);
          if (!job) break;
          if (job.estado === "listo") {
            if ((job.hechos || 0) > 0) {
              for (let sTry = 0; sTry < 5; sTry++) {
                const s = await findSongInNavidrome(item.artista, item.titulo).catch(() => null);
                if (runId !== radioRunId) return;
                if (s && !state.queue.some((q) => q.id === s.id)) {
                  addToRadio(s);
                  saveQueueState({ passive:true });
                  void autoSaveRadio();
                  state.radioStatus = `Radio: +${item.titulo}`;
                  notify();
                  break;
                }
                await sleep(2000);
              }
            }
            break;
          }
          if (job.estado === "error") break;
        }
      } catch {
        // sigue con el siguiente
      }
    }
    if (runId === radioRunId && state.mode === "radio") {
      state.radioStatus = radioLabel();
      notify();
    }
  } finally {
    if (runId === radioRunId) {
      state.radioDownloading = false;
      if (state.mode === "radio" && !state.radioPending.length) {
        void maybeRefill();
      }
      if (waiting) notify();
    }
  }
}

async function refillRadio(runId) {
  let collected = 0;
  let attempts = 0;
  const origArtist = state.radioSeed?.artist || state.queue[0]?.artist || "";

  while (runId === radioRunId && collected < RADIO_REFILL_BATCH && attempts < RADIO_MAX_REFILL_ATTEMPTS) {
    attempts++;
    const pick = pickNextRadioSeed(
      state.queue,
      state.radioSeed,
      state.radioUsedSeeds,
      state.radioLastSeedKey
    );
    if (!pick) break;
    if (pick.resetUsed) state.radioUsedSeeds = new Set();
    const idKey = seedIdent(pick.seed);
    state.radioUsedSeeds.add(idKey);
    state.radioLastSeedKey = idKey;

    const need = RADIO_REFILL_BATCH - collected;
    const excluir = state.radioSeenIds.slice(-RADIO_MAX_EXCLUIR).join(",");
    try {
      const params = {
        artista: pick.seed.artist,
        titulo: pick.seed.title,
        n: need,
        incluir_semilla: 0,
        semilla_artista: origArtist || pick.seed.artist,
      };
      if (excluir) params.excluir = excluir;
      const res = await ytm.mezcla(params);
      if (runId !== radioRunId) return;
      const { yaList, faltaList } = collectFreshMixTracks(res.temas || []);
      const addedNow = await resolveLibraryBatchToQueue(yaList, runId);
      if (runId !== radioRunId) return;
      if (faltaList.length) state.radioPending.push(...faltaList);
      collected += addedNow + faltaList.length;
    } catch {
      // prueba siguiente tema candidato
    }
  }

  if (runId !== radioRunId) return;
  if (state.radioPending.length > 0) void pumpRadioDownloads(runId);

  if (collected > 0) {
    state.radioRefills++;
    state.radioLastFailAt = 0;
    state.radioStatus = `Radio infinita: +${collected} (${state.queue.length} en cola)`;
    saveQueueState({ passive:true });
    notify();
  } else {
    state.radioLastFailAt = Date.now();
    state.radioStatus = radioLabel();
    notify();
  }
}

export async function maybeRefill() {
  if (state.index < 0 || !state.queue.length) return;
  const remaining = state.queue.length - 1 - state.index;

  if (state.mode === "mixup") {
    if (remaining > 5 || state.mixupBusy) return;
    state.mixupBusy = true;
    const runId = radioRunId;
    try {
      const res = await ytm.mixup(25, state.mixupFamily);
      if (runId !== radioRunId || state.mode !== "mixup") return;
      const existing = new Set(state.queue.slice(-40).map((s) => s.id));
      const fresh = (res.temas || []).filter((t) => !existing.has(t.id));
      const songs = fresh.map(normalizeSong);
      if (runId !== radioRunId || state.mode !== "mixup") return;   // no mezclar con la cola nueva
      state.queue.push(...songs);
      saveQueueState({ passive: true });
      notify();
    } catch { /* */ }
    finally { state.mixupBusy = false; }
  } else if (state.mode === "radio") {
    if (
      !radioRoom() ||
      remaining > RADIO_REFILL_AHEAD ||
      state.radioBusy ||
      state.radioPending.length > 0 ||
      state.radioDownloading
    ) {
      return;
    }
    if (state.radioLastFailAt && Date.now() - state.radioLastFailAt < RADIO_FAIL_COOLDOWN_MS) {
      return;
    }
    state.radioBusy = true;
    const runId = radioRunId;
    try {
      await refillRadio(runId);
    } finally {
      if (runId === radioRunId) state.radioBusy = false;
      if (waiting) notify();
    }
  }
}

export async function saveRadioAsPlaylist(customName = "") {
  if (!state.queue.length || state.radioSaved) return;
  const defaultName = state.radioSeed
    ? `Radio: ${state.radioSeed.title}`
    : state.mode === "mixup" && state.mixupFamily
    ? `Mix: ${state.mixupFamily}`
    : `Cola (${new Date().toLocaleDateString("es-ES")})`;
  const name = (customName || defaultName).trim();
  if (!name) return;
  try {
    const todos = state.queue.map((t) => t.id);
    const ids = todos.filter((id) => id && !String(id).startsWith("yt:"));
    if (!ids.length) return onToast("No hay temas de la biblioteca para guardar");
    await sub.createPlaylist(name, ids);
    state.radioSaved = true;
    onToast(ids.length < todos.length ? `Playlist guardada (sin los de YouTube): ${name}` : `Playlist guardada: ${name}`);
    notify();
  } catch (e) {
    onToast(e.message || "Error al guardar playlist");
  }
}

export function normalizeSong(s) {
  if (typeof s === "string") s = { id: s };
  const year = s.year || s.anio || "";
  return {
    id: s.id,
    title: s.title || s.titulo || "",
    artist: s.artist || s.artista || "",
    album: s.album || "",
    albumId: s.albumId || "",
    artistId: s.artistId || "",
    coverArt: s.coverArt || s.albumId || s.id,
    duration: Number(s.duration || 0),
    starred: Boolean(s.starred),
    year: year && String(year) !== "0" ? year : "",
    yt: s.yt || "",
  };
}

function urlDelTema(track) {
  return track?.yt ? ytm.oirUrl(track.yt) : streamUrl(track.id);
}

function esSemillaMix(t, seed) {
  if (!t || !seed) return false;
  if (seed.yt && t.id === seed.yt) return true;
  const key = trackKey(t.artista, t.titulo);
  return Boolean(key) && key === trackKey(seed.artist, seed.title);
}

export function paramsLetra(track) {
  if (!track) return null;
  const params = {
    titulo: track.title || "",
    artista: track.artist || "",
    album: track.album || "",
  };
  if (track.yt) params.vid = track.yt;
  else if (track.id && !String(track.id).startsWith("yt:")) params.id = track.id;
  if (track.duration) params.duracion = Math.round(Number(track.duration));
  if (!params.id && !params.vid && !(params.artista && params.titulo)) return null;
  return params;
}

async function temaDeAdelanto(videoId, title, artist, extra = {}) {
  const year = extra.year || extra.anio || "";
  const cover = extra.cover || extra.portada || "";
  if (title || artist) {
    const local = await findSongInNavidrome(artist, title).catch(() => null);
    if (local) {
      if (year && !local.year) local.year = year;
      return local;
    }
  }
  if (!videoId) return null;
  return {
    id: "yt:" + videoId,
    yt: videoId,
    title: title || "",
    artist: artist || "",
    coverArt: cover,
    year: year && String(year) !== "0" ? year : "",
  };
}

// Eventos de audio
if (audio) {
  audio.addEventListener("ended", () => {
    if (hooks.stopAtEnd && !remote) {
      hooks.stopAtEnd = false;
      audio.currentTime = 0;
      state.playing = false;
      saveQueueState({ passive:true });
      notify();
      audio.dispatchEvent(new Event("mk-slept"));
      return;
    }
    nextTrack({ passive: true });
  });
  audio.addEventListener("play", () => { if (remote) return; state.playing = true; notify(); });
  audio.addEventListener("pause", () => { if (remote) return; state.playing = false; saveQueueState({ passive:true }); notify(); });

  audio.addEventListener("durationchange", () => {
    if (!remote) renderProgress();
  });
  audio.addEventListener("timeupdate", () => {
    if (remote) return;
    const cur = audio.currentTime || 0;
    const dur = audio.duration || 0;
    renderProgress(cur, dur);
    const track = state.queue[state.index];
    if (track && !track.yt && scrobbledNow && !scrobbledSubmit && dur > 10 && (cur >= dur * 0.5 || cur >= 240)) {
      scrobbledSubmit = true;
      sub.scrobble(track.id, true).catch(() => {});
    }
  });
}

if (previewAudio) {
  previewAudio.addEventListener("ended", () => stopPreview());
}

if (typeof navigator !== "undefined" && "mediaSession" in navigator) {
  navigator.mediaSession.setActionHandler("play", togglePlay);
  navigator.mediaSession.setActionHandler("pause", togglePlay);
  navigator.mediaSession.setActionHandler("previoustrack", prevTrack);
  navigator.mediaSession.setActionHandler("nexttrack", nextTrack);
  navigator.mediaSession.setActionHandler("seekto", (d) => {
    if (d.seekTime != null) seekSeconds(d.seekTime);
  });
}

export function formatTime(sec) {
  if (!Number.isFinite(sec) || sec <= 0) return "0:00";
  const s = Math.floor(sec);
  const m = Math.floor(s / 60);
  const r = s % 60;
  const minutes = m < 60 ? String(m) : `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}`;
  return `${minutes}:${String(r).padStart(2, "0")}`;
}
