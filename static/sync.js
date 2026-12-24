// Musiquita Connect: sincronizacion de reproduccion entre dispositivos de la misma cuenta.
// Protocolo en /api/sync/* (polling corto, sin conexiones largas). Ver web.py.
//
//  - dueno (owner): este dispositivo reproduce; manda latidos con su estado cada 2 s.
//  - mando (mando): otro dispositivo reproduce; la barra y "Ahora suena" reflejan su estado
//    (progreso extrapolado) y los controles se envian como comandos.
import { getAuth, conAuth, sub, webFetch } from "./api.js";
import * as player from "./player.js";
import { noteVersion } from "./shared-settings.js";

const MS_ACTIVO = 2000;     // reproduciendo, o hay otro dispositivo activo
const MS_REPOSO = 10000;    // visible, sin reproducir y sin nadie mas activo
const MS_RAPIDO = 700;      // justo despues de dar una orden o de un cambio de dueno
const COLA_MAX = 500;
const DEV_KEY = "musiquita_sync_dev";
const RESUME_KEY = "musiquita_sync_resume_x";

const $ = (id) => document.getElementById(id);
const audio = $("audio-main");

let toast = () => {};
let onTick = () => {};
let started = false;
let bc = null;

let dev = idDispositivo();
const base = nombreBase();
let nombre = base;

let owner = false;            // este dispositivo es el que reproduce
let mando = null;             // { dev, nombre } si controlamos a otro
let snapLocal = null;         // cola local guardada al entrar en modo mando
let last = null;              // { r, at } ultima respuesta del servidor
let espejo = null;            // estado remoto con posicion base + instante local
let espejoSig = "";
let needCola = true;
let lastColaSig = "";
let timer = null;
let inflight = null;
let again = false;
let fastUntil = 0;
let tickTimer = null;
let ultimaFirma = "";
let pickerOpen = false;
let prevVolRemoto = 0.8;
let habiaClaim = false;
const cache = new Map();      // id -> pista (normalizada)
const completas = new Set();  // ids con metadatos ya pedidos a Navidrome
let hidratarTimer = null;
const fallosHidratar = new Map();   // id -> intentos fallidos (se reintenta hasta 3 veces)
// pista que viene de un marcador o del estado remoto, sin metadatos completos
const incompleta = (t) => !t.title || t.title === "…" || !t.albumId;
let hidratando = false;
let hidratarOtra = false;

// ---------- identidad ----------
function idDispositivo() {
  let id = "";
  try { id = sessionStorage.getItem(DEV_KEY) || ""; } catch { /* modo privado */ }
  if (!/^[A-Za-z0-9_-]{8,64}$/.test(id)) id = nuevoId();
  try { sessionStorage.setItem(DEV_KEY, id); } catch { /* idem */ }
  return id;
}

function nuevoId() {
  const b = new Uint8Array(9);
  (globalThis.crypto || { getRandomValues: (a) => a.map(() => Math.random() * 256) }).getRandomValues(b);
  return "w-" + [...b].map((x) => x.toString(36).padStart(2, "0")).join("").slice(0, 14);
}

function nombreBase() {
  const ua = navigator.userAgent || "";
  let nav = "Navegador";
  if (/Edg\//.test(ua)) nav = "Edge";
  else if (/OPR\/|Opera/.test(ua)) nav = "Opera";
  else if (/Firefox\/|FxiOS/.test(ua)) nav = "Firefox";
  else if (/Chrome\/|CriOS/.test(ua)) nav = "Chrome";
  else if (/Safari\//.test(ua)) nav = "Safari";
  let so = "";
  if (/Android/.test(ua)) so = "Android";
  else if (/iPhone|iPad|iPod/.test(ua)) so = "iOS";
  else if (/Windows/.test(ua)) so = "Windows";
  else if (/CrOS/.test(ua)) so = "ChromeOS";
  else if (/Mac OS X|Macintosh/.test(ua)) so = "macOS";
  else if (/Linux/.test(ua)) so = "Linux";
  return so ? `${nav} · ${so}` : nav;
}

// Con varias pestanas del mismo navegador: "Firefox · Linux", "Firefox · Linux (2)"...
function actualizarNombre(dispositivos) {
  const iguales = (dispositivos || []).filter(
    (d) => d.dev !== dev && d.tipo === "web" && (d.nombre === base || d.nombre.startsWith(`${base} (`))
  );
  const n = 1 + iguales.filter((d) => d.dev < dev).length;
  nombre = iguales.length && n > 1 ? `${base} (${n})` : base;
}

// ---------- red ----------
async function enviar(ruta, cuerpo) {
  try {
    const res = await webFetch(conAuth(ruta), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(cuerpo),
    });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, data };
  } catch {
    return { ok: false, status: 0, data: {} };
  }
}

async function leerEstado() {
  try {
    const res = await webFetch(conAuth("/api/sync/estado"));
    return res.ok ? await res.json() : null;
  } catch {
    return null;
  }
}

// ---------- estado local -> servidor ----------
function snapshot() {
  const st = player.state;
  const track = st.queue[st.index];
  if (!track) {
    return { songId: null, titulo: "", artista: "", album: "", coverArt: "", duracion: 0,
             posicion: 0, pausado: true, volumen: st.muted ? 0 : st.settings.volume ?? 1,
             cola: [], indice: -1 };
  }
  let ids = st.queue.map((t) => t.id);
  let indice = st.index;
  if (ids.length > COLA_MAX) {
    const off = Math.max(0, Math.min(indice - 50, ids.length - COLA_MAX));
    ids = ids.slice(off, off + COLA_MAX);
    indice -= off;
  }
  const est = {
    songId: track.id,
    titulo: track.title || "",
    artista: track.artist || "",
    album: track.album || "",
    coverArt: String(track.coverArt || "").slice(0, 120),
    duracion: player.durationSeconds() || track.duration || 0,
    posicion: audio.currentTime || 0,
    pausado: audio.paused,
    volumen: st.muted ? 0 : st.settings.volume ?? 1,
    indice,
  };
  est._ids = ids;
  return est;
}

async function latido() {
  if (!getAuth()) return;
  if (inflight) {
    again = true;
    return inflight;
  }
  inflight = (async () => {
    try {
      const reclama = owner;
      const body = { dev, nombre, tipo: "web", activo: reclama };
      let firmaCola = "";
      let vacio = false;
      if (reclama) {
        const est = snapshot();
        vacio = est.songId === null;
        firmaCola = (est._ids || []).join(",");
        if (needCola || firmaCola !== lastColaSig) est.cola = est._ids || [];
        delete est._ids;
        body.estado = est;
      }
      const res = await enviar("/api/sync/latido", body);
      if (!res.ok) {
        needCola = true;
        return;
      }
      if (reclama && body.estado.cola) {
        lastColaSig = firmaCola;
        needCola = false;
      }
      await procesar(res.data, reclama);
      if (vacio && owner) owner = false;   // ya se informo de que no queda nada
    } finally {
      inflight = null;
      if (again) {
        again = false;
        latido();
      } else {
        programar();
      }
    }
  })();
  return inflight;
}

function intervalo() {
  if (!getAuth()) return null;
  const sonando = owner && !audio.paused;
  if (Date.now() < fastUntil) return MS_RAPIDO;
  if (sonando || pickerOpen) return MS_ACTIVO;
  if (document.hidden) return null;     // sin latidos con la pestana oculta y sin reproducir
  const otro = last && last.r.activo && last.r.activo !== dev;
  return mando || otro ? MS_ACTIVO : MS_REPOSO;
}

function programar() {
  clearTimeout(timer);
  timer = null;
  const ms = intervalo();
  if (ms != null) timer = setTimeout(latido, ms);
}

let ya = null;
function latidoYa(ms = 0) {
  clearTimeout(ya);
  return new Promise((res) => {
    ya = setTimeout(() => latido().then(res, res), ms);
  });
}

function rapido() {
  fastUntil = Date.now() + 4000;
  programar();
}

// ---------- respuesta del servidor ----------
async function procesar(r, reclama) {
  if (!r || typeof r !== "object") return;
  last = { r, at: performance.now() };
  noteVersion(r.ajustes);
  actualizarNombre(r.dispositivos);
  for (const c of r.comandos || []) {
    try { await aplicarComando(c, r); } catch { /* una orden mala no para el resto */ }
  }
  // Mi reclamo no valio (otro sigue activo y vivo): paso a mando
  if (reclama && owner && r.activo && r.activo !== dev && habiaClaim) {
    owner = false;
    audio.pause();
  }
  habiaClaim = owner;
  evaluarMando(r);
  evaluarResume(r);
  if (pickerOpen) pintarPicker();
  pintarBoton();
}

function otroActivo(r) {
  if (!r || !r.activo || r.activo === dev) return null;
  return (r.dispositivos || []).find((d) => d.dev === r.activo) || null;
}

function evaluarMando(r) {
  const e = r.estado;
  const otro = otroActivo(r);
  if (owner) {
    if (mando) salirMando(false);
    return;
  }
  if (mando) {
    if (!otro || !e || !e.songId) {
      salirMando(true);
      return;
    }
    if (otro.dev !== mando.dev) {
      mando = { dev: otro.dev, nombre: otro.nombre };
      player.setRemote(remoto, mando);
    } else {
      mando.nombre = otro.nombre;
    }
    aplicarEspejo(r);
    pintarEtiqueta();
    return;
  }
  if (otro && e && e.songId && (!e.pausado || player.state.queue.length === 0)) entrarMando(otro, r);
}

// ---------- modo mando ----------
function entrarMando(otro, r) {
  const st = player.state;
  snapLocal = { queue: st.queue, index: st.index, mode: st.mode, mixupFamily: st.mixupFamily,
                radioSeed: st.radioSeed, muted: st.muted };
  player.haltRadio();
  audio.pause();
  mando = { dev: otro.dev, nombre: otro.nombre };
  player.setRemote(remoto, mando);
  document.body.classList.add("mando");
  espejoSig = "";
  ocultarAvisos();
  aplicarEspejo(r);
  pintarEtiqueta();
  clearInterval(tickTimer);
  tickTimer = setInterval(tick, 500);
  tick();
}

function salirMando(restaurar, silencioso = false) {
  if (!mando) return;
  mando = null;
  espejo = null;
  espejoSig = "";
  clearInterval(tickTimer);
  tickTimer = null;
  player.setRemote(null);
  document.body.classList.remove("mando");
  const st = player.state;
  if (restaurar && snapLocal) {
    st.queue = snapLocal.queue;
    st.index = snapLocal.index;
    st.mode = snapLocal.mode;
    st.mixupFamily = snapLocal.mixupFamily;
    st.radioSeed = snapLocal.radioSeed;
  }
  if (snapLocal) st.muted = snapLocal.muted;
  st.playing = false;
  snapLocal = null;
  const vol = $("vol-bar");
  if (vol) {
    vol.value = String(st.muted ? 0 : st.settings.volume ?? 1);
    player.syncSliderValue(vol);
  }
  pintarEtiqueta();
  if (!silencioso) {
    player.refresh();
    tickLocal();
  }
}

function pistaDeEstado(e) {
  const previa = cache.get(e.songId) || {};
  return {
    id: e.songId,
    title: e.titulo || previa.title || "",
    artist: e.artista || previa.artist || "",
    album: e.album || previa.album || "",
    albumId: previa.albumId || "",
    artistId: previa.artistId || "",
    coverArt: e.coverArt || previa.coverArt || e.songId,
    duration: Number(e.duracion || previa.duration || 0),
    starred: Boolean(previa.starred),
  };
}

function marcador(id) {
  return cache.get(id) || { id, title: "…", artist: "", album: "", albumId: "", artistId: "",
                            coverArt: id, duration: 0, starred: false };
}

function aplicarEspejo(r) {
  const e = r.estado;
  if (!e || !e.songId) return;
  const extra = e.pausado ? 0 : Math.max(0, (r.ahora || e.ts) - e.ts);
  espejo = { ...e, base: Number(e.posicion || 0) + extra, at: performance.now() };
  cache.set(e.songId, pistaDeEstado(e));
  const st = player.state;
  const ids = e.cola && e.cola.length ? e.cola : [e.songId];
  const sig = `${ids.join(",")}|${e.songId}`;
  if (sig !== espejoSig) {
    espejoSig = sig;
    st.queue = ids.map((id) => (id === e.songId ? cache.get(id) : marcador(id)));
    hidratar();
  } else {
    const i = st.queue.findIndex((t) => t.id === e.songId);
    if (i >= 0) st.queue[i] = cache.get(e.songId);
  }
  let idx = Number.isInteger(e.indice) ? e.indice : 0;
  if (!st.queue[idx] || st.queue[idx].id !== e.songId) idx = Math.max(0, st.queue.findIndex((t) => t.id === e.songId));
  st.index = idx;
  st.playing = !e.pausado;
  st.mode = "normal";
  st.muted = Number(e.volumen) === 0;
  const vol = $("vol-bar");
  if (vol) {
    vol.value = String(e.volumen ?? 1);
    vol.setAttribute("aria-valuetext", `${Math.round((e.volumen ?? 1) * 100)}%`);
    player.syncSliderValue(vol);
  }
  player.refresh();
}

function posRemota() {
  if (!espejo) return 0;
  const dur = Number(espejo.duracion || 0);
  const p = espejo.base + (espejo.pausado ? 0 : (performance.now() - espejo.at) / 1000);
  return Math.max(0, dur > 0 ? Math.min(dur, p) : p);
}

function durRemota() {
  return espejo ? Number(espejo.duracion || 0) : 0;
}

function tick() {
  if (!mando) return;
  player.renderProgress(posRemota(), durRemota());
  onTick();
}

function tickLocal() {
  const cur = audio.currentTime || 0;
  const dur = audio.duration || 0;
  player.renderProgress(cur, dur);
}

// Orden al dispositivo que reproduce. Las acciones de reproduccion se reflejan al momento.
const remoto = {
  posicion: posRemota,
  duracion: durRemota,
  toggle() {
    if (!espejo) return;
    const reproducir = espejo.pausado;
    espejo = { ...espejo, base: posRemota(), at: performance.now(), pausado: !reproducir };
    player.state.playing = reproducir;
    player.refresh();
    orden(reproducir ? "play" : "pause");
  },
  next: () => orden("next"),
  prev: () => orden("prev"),
  seek(seg) {
    if (!espejo) return;
    espejo = { ...espejo, base: Math.max(0, seg), at: performance.now() };
    tick();
    orden("seek", { posicion: Math.max(0, seg) });
  },
  volumen(v) {
    const val = Math.max(0, Math.min(1, Number(v) || 0));
    if (espejo) espejo = { ...espejo, volumen: val };
    if (val > 0) prevVolRemoto = val;
    player.state.muted = val === 0;
    const vol = $("vol-bar");
    if (vol) {
      vol.value = String(val);
      player.syncSliderValue(vol);
    }
    player.refresh();
    orden("volumen", { valor: val });
  },
  toggleMute() {
    remoto.volumen(espejo && Number(espejo.volumen) > 0 ? 0 : prevVolRemoto || 0.8);
  },
  saltar: (i) => orden("saltar", { indice: i }),
  encolar: (ids, siguiente) => orden(siguiente ? "siguiente" : "encolar", { ids }),
};

async function orden(accion, args) {
  if (!mando) return;
  const res = await enviar("/api/sync/comando", { hacia: mando.dev, accion, args });
  if (res.ok) {
    rapido();
    return;
  }
  if (res.status === 409) toast("Ese dispositivo ya no está disponible");
  else if (res.status === 429) toast("Demasiadas órdenes seguidas, espera un momento");
  else toast("No se pudo enviar la orden");
  latidoYa();
}

// ---------- ordenes recibidas (dueno) ----------
async function aplicarComando(c, r) {
  const a = c.args || {};
  if (c.accion === "tomar") return aplicarTomar(a.estado, r);
  if (c.accion === "soltar") {
    if (owner) {
      owner = false;
      audio.pause();
      ocultarAvisos();
    }
    return;
  }
  if (!owner) return;
  const st = player.state;
  switch (c.accion) {
    case "play": reproducirAqui(); break;
    case "pause": audio.pause(); break;
    case "toggle": if (audio.paused) reproducirAqui(); else audio.pause(); break;
    case "next": player.nextTrack(); break;
    case "prev": player.prevTrack(); break;
    case "seek": if (Number.isFinite(a.posicion)) audio.currentTime = a.posicion; break;
    case "volumen": if (Number.isFinite(a.valor)) player.setVolume(a.valor); break;
    case "saltar": if (Number.isInteger(a.indice) && a.indice < st.queue.length) player.jumpTo(a.indice); break;
    case "encolar":
    case "siguiente": {
      const ids = (a.ids || []).filter((id) => typeof id === "string");
      const canciones = (await Promise.all(ids.map((id) => sub.song(id).catch(() => null)))).filter(Boolean);
      if (c.accion === "encolar") player.addManyToQueue(canciones);
      else [...canciones].reverse().forEach((s) => player.addToQueue(s, true));
      break;
    }
    default: return;
  }
  latidoYa(150);
}

function reproducirAqui() {
  const p = audio.play();
  if (p && p.catch) p.catch(() => mostrarAutoplay());
}

async function aplicarTomar(est, r) {
  if (!est || !est.songId) return;
  salirMando(false, true);
  owner = true;
  habiaClaim = true;
  let ids = Array.isArray(est.cola) && est.cola.length ? est.cola : [est.songId];
  let idx = Number.isInteger(est.indice) ? est.indice : 0;
  if (ids[idx] !== est.songId) {
    idx = ids.indexOf(est.songId);
    if (idx < 0) { ids = [est.songId]; idx = 0; }
  }
  cache.set(est.songId, pistaDeEstado(est));
  const tracks = ids.map((id) => (id === est.songId ? cache.get(id) : marcador(id)));
  const extra = !est.pausado && r ? Math.max(0, (r.ahora || est.ts) - est.ts) : 0;
  const res = await player.adoptQueue(tracks, idx, {
    posicion: Number(est.posicion || 0) + extra,
    reproducir: !est.pausado,
    volumen: Number.isFinite(est.volumen) ? est.volumen : null,
  });
  needCola = true;
  document.body.classList.remove("mando");
  ocultarAvisos(true);
  if (res === "bloqueado") mostrarAutoplay();
  hidratar();
  bc?.postMessage({ tipo: "tomo", dev });
  pintarEtiqueta();
  rapido();
}

// Metadatos de las pistas que solo conocemos por id (cola remota o recibida)
async function hidratar() {
  if (hidratando) {
    hidratarOtra = true;
    return;
  }
  hidratando = true;
  try {
    do {
      hidratarOtra = false;
      const st = player.state;
      const n = st.queue.length;
      const orden = [];
      for (let k = 0; k < n; k++) orden.push(st.queue[(Math.max(0, st.index) + k) % n]);
      const faltan = orden.filter((t) => t && !completas.has(t.id) && incompleta(t)
                                    && (fallosHidratar.get(t.id) || 0) < 3);
      for (let i = 0; i < faltan.length; i += 6) {
        const lote = faltan.slice(i, i + 6);
        const res = await Promise.all(lote.map((t) => sub.song(t.id).catch(() => null)));
        lote.forEach((t, j) => {
          if (!res[j]) {            // red lenta o caída: no se da por hecha, se reintenta luego
            fallosHidratar.set(t.id, (fallosHidratar.get(t.id) || 0) + 1);
            return;
          }
          completas.add(t.id);
          const real = player.normalizeSong(res[j]);
          cache.set(t.id, real);
          for (const q of player.state.queue) if (q.id === t.id) Object.assign(q, real);
        });
        player.refresh();
        if (!mando) player.saveQueueState({ passive:true });   // que no vuelvan los «…» al recargar
        if (hidratarOtra) break;
      }
    } while (hidratarOtra);
  } finally {
    hidratando = false;
  }
  // alguna falló por red: otro intento en unos segundos (máximo 3 por pista)
  const pendiente = player.state.queue.some((t) => t && !completas.has(t.id) && incompleta(t)
                                             && (fallosHidratar.get(t.id) || 0) > 0
                                             && fallosHidratar.get(t.id) < 3);
  if (pendiente) {
    clearTimeout(hidratarTimer);
    hidratarTimer = setTimeout(hidratar, 4000);
  }
}

// ---------- avisos (reanudar, autoplay bloqueado) ----------
function ocultarAvisos(soloAutoplay = false) {
  $("sync-autoplay")?.classList.add("hidden");
  if (!soloAutoplay) $("sync-resume")?.classList.add("hidden");
}

function mostrarAutoplay() {
  $("sync-autoplay")?.classList.remove("hidden");
}

function evaluarResume(r) {
  const box = $("sync-resume");
  if (!box) return;
  const e = r.estado;
  let descartado = "";
  try { descartado = sessionStorage.getItem(RESUME_KEY) || ""; } catch { /* idem */ }
  const mostrar = !owner && !mando && !r.activo && e && e.songId
    && player.state.queue.length === 0 && descartado !== String(e.ts);
  if (!mostrar) {
    box.classList.add("hidden");
    return;
  }
  const donde = e.nombre ? ` · en ${e.nombre}` : "";
  const txt = `${e.titulo || "Tu última canción"}${donde}`;
  const sub = $("sync-resume-sub");
  if (sub.textContent !== txt) sub.textContent = txt;
  box.dataset.ts = String(e.ts);
  box.classList.remove("hidden");
}

// ---------- selector de dispositivo ----------
const ICONO = {
  web: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="4" width="20" height="13" rx="2"/><path d="M8 21h8M12 17v4"/></svg>',
  apk: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="6" y="2" width="12" height="20" rx="2.5"/><path d="M11 18h2"/></svg>',
};
const filas = new Map();   // dev -> botón

function filaPara(id, tipo) {
  let el = filas.get(id);
  if (el) return el;
  el = document.createElement("button");
  el.type = "button";
  el.className = "dev-row";
  el.dataset.dev = id;
  el.innerHTML = `<span class="dev-ico"></span><span class="dev-txt"><span class="dev-name truncate"></span><span class="dev-sub truncate"></span></span><span class="dev-eq" aria-hidden="true"><i></i><i></i><i></i></span>`;
  el.querySelector(".dev-ico").innerHTML = ICONO[tipo] || ICONO.web;
  el.addEventListener("click", () => transferirA(id));
  filas.set(id, el);
  return el;
}

function describir(d, e) {
  if (!d.activo) return "Disponible";
  if (e && e.songId) return e.pausado ? "En pausa" : "Reproduciendo";
  return "Disponible";
}

function pintarPicker() {
  const lista = $("devices-list");
  if (!lista) return;
  const r = last ? last.r : { dispositivos: [], estado: null, activo: null };
  const salida = mando ? mando.dev : owner ? dev : null;
  const orden = [{ dev, nombre, tipo: "web", yo: true }];
  for (const d of r.dispositivos || []) if (d.dev !== dev) orden.push(d);
  const vivos = new Set(orden.map((d) => d.dev));
  for (const [id, el] of filas) if (!vivos.has(id)) { el.remove(); filas.delete(id); }
  orden.forEach((d, i) => {
    const el = filaPara(d.dev, d.tipo);
    if (lista.children[i] !== el) lista.insertBefore(el, lista.children[i] || null);
    const activo = salida === d.dev;
    el.classList.toggle("active", activo);
    el.classList.toggle("playing", activo && ((d.yo && owner && !audio.paused) || (!d.yo && r.estado && !r.estado.pausado)));
    el.setAttribute("aria-pressed", activo ? "true" : "false");
    const nom = el.querySelector(".dev-name");
    const txt = d.yo ? "Este dispositivo" : d.nombre;
    if (nom.textContent !== txt) nom.textContent = txt;
    const subt = el.querySelector(".dev-sub");
    let st;
    if (d.yo) st = owner ? (audio.paused ? `${nombre} · en pausa` : `${nombre} · reproduciendo`) : nombre;
    else st = describir(d, r.estado);
    if (subt.textContent !== st) subt.textContent = st;
  });
  $("devices-empty")?.classList.toggle("hidden", orden.length > 1);
}

function abrirPicker() {
  const pop = $("devices-pop");
  if (!pop) return;
  pickerOpen = true;
  pop.classList.remove("hidden");
  $("devices-backdrop")?.classList.remove("hidden");
  document.querySelectorAll("[data-sync-devices]").forEach((b) => b.setAttribute("aria-expanded", "true"));
  pintarPicker();
  rapido();
  latidoYa();
  pop.focus({ preventScroll: true });
}

function cerrarPicker() {
  pickerOpen = false;
  $("devices-pop")?.classList.add("hidden");
  $("devices-backdrop")?.classList.add("hidden");
  document.querySelectorAll("[data-sync-devices]").forEach((b) => b.setAttribute("aria-expanded", "false"));
}

function pintarEtiqueta() {
  const box = $("p-remote");
  if (!box) return;
  const txt = mando ? `Sonando en ${mando.nombre}` : "";
  const t = $("p-remote-txt");
  if (t && t.textContent !== txt) t.textContent = txt;
  box.classList.toggle("hidden", !mando);
  pintarBoton();
}

function pintarBoton() {
  const fuera = Boolean(mando);
  document.querySelectorAll("[data-sync-devices]").forEach((b) => {
    b.classList.toggle("active", fuera);
    const t = fuera ? `Sonando en ${mando.nombre}` : "Conectar a un dispositivo";
    if (b.title !== t) b.title = t;
    b.setAttribute("aria-label", t);
  });
}

async function transferirA(destino) {
  cerrarPicker();
  if (destino === dev && owner) return;
  if (mando && destino === mando.dev) return;
  const st = player.state;
  if (destino !== dev && !owner && !mando && st.queue.length && audio.src) {
    owner = true;           // mi cola local pasa a ser el estado de la cuenta antes de enviarla
    needCola = true;
  }
  await latidoYa();         // registra este dispositivo y deja el estado al dia
  const res = await enviar("/api/sync/transferir", { hacia: destino });
  if (!res.ok) {
    toast(res.status === 409
      ? (destino === dev && !(last?.r?.estado?.songId) ? "No hay nada que transferir" : "Ese dispositivo ya no está disponible")
      : "No se pudo cambiar de dispositivo");
    latidoYa();
    return;
  }
  rapido();
  latidoYa();               // recoge al momento el `tomar` (o el `soltar`) pendiente
}

// ---------- arranque ----------
function firma() {
  const st = player.state;
  const t = st.queue[st.index];
  return `${t ? t.id : ""}|${st.index}|${st.queue.length}|${audio.paused}`;
}

export function initSync(opciones = {}) {
  toast = opciones.toast || toast;
  onTick = opciones.onTick || onTick;
  if (started) {
    programar();
    latidoYa();
    return;
  }
  started = true;
  // la cola guardada puede traer marcadores «…» de una sesión Connect anterior
  if (player.state.queue.some((t) => t && incompleta(t))) hidratar();

  player.onBeforeLocalPlay(() => {
    if (mando) salirMando(false, true);
  });
  player.subscribe(() => {
    if (mando) return;
    const f = firma();
    if (f === ultimaFirma) return;
    ultimaFirma = f;
    if (owner) latidoYa(250);
  });

  audio.addEventListener("play", () => {
    $("sync-autoplay")?.classList.add("hidden");
    if (mando) return;
    if (!owner) {
      owner = true;
      habiaClaim = true;
      needCola = true;
      bc?.postMessage({ tipo: "tomo", dev });
      $("sync-resume")?.classList.add("hidden");
    }
    latidoYa();
  });
  audio.addEventListener("pause", () => { if (owner && !mando) latidoYa(100); });
  audio.addEventListener("seeked", () => { if (owner && !mando) latidoYa(300); });

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) latidoYa();
    else programar();
  });
  window.addEventListener("online", () => latidoYa());

  try {
    bc = new BroadcastChannel("musiquita-sync");
    bc.onmessage = (ev) => {
      const m = ev.data || {};
      if (m.tipo === "tomo" && m.dev !== dev) {
        if (owner) {
          owner = false;
          audio.pause();
        }
        rapido();
        latidoYa();
      } else if (m.tipo === "hola" && m.dev === dev) {
        bc.postMessage({ tipo: "dup", dev });
      } else if (m.tipo === "dup" && m.dev === dev && !last) {
        dev = nuevoId();
        try { sessionStorage.setItem(DEV_KEY, dev); } catch { /* idem */ }
      }
    };
    bc.postMessage({ tipo: "hola", dev });
  } catch {
    bc = null;
  }

  // selector
  document.querySelectorAll("[data-sync-devices]").forEach((b) =>
    b.addEventListener("click", (ev) => {
      ev.stopPropagation();
      if (pickerOpen) cerrarPicker();
      else abrirPicker();
    })
  );
  $("devices-close")?.addEventListener("click", cerrarPicker);
  $("devices-backdrop")?.addEventListener("click", cerrarPicker);
  document.addEventListener("pointerdown", (ev) => {
    if (!pickerOpen) return;
    if (ev.target.closest("#devices-pop") || ev.target.closest("[data-sync-devices]")) return;
    cerrarPicker();
  });
  window.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && pickerOpen) {
      ev.stopPropagation();
      cerrarPicker();
    }
  }, true);

  $("sync-autoplay")?.addEventListener("click", () => {
    const p = audio.play();
    $("sync-autoplay").classList.add("hidden");
    if (p && p.catch) p.catch(() => mostrarAutoplay());
  });
  $("sync-resume-go")?.addEventListener("click", () => {
    $("sync-resume").classList.add("hidden");
    transferirA(dev);
  });
  $("sync-resume-x")?.addEventListener("click", () => {
    const box = $("sync-resume");
    try { sessionStorage.setItem(RESUME_KEY, box.dataset.ts || ""); } catch { /* idem */ }
    box.classList.add("hidden");
  });

  // lectura inicial (sin registrar) y luego latidos
  setTimeout(async () => {
    const r = await leerEstado();
    if (r) await procesar(r, false);
    latidoYa();
  }, 300);
}
