// Videoclips en «Ahora suena»: carátula o vídeo oficial, en silencio y sincronizado con el
// audio de Navidrome. El servidor (/api/videoclip) busca el vídeo y calcula el desfase de la
// intro comparando el audio; solo devuelve "ok" si cuadra en varios puntos del tema. Si es el
// mismo tema con cortes ("no_coincide"), se ofrece verlo aparte con su propio sonido.
import { apiJson, conAuth, coverUrl, ytm } from "./api.js";
import * as player from "./player.js";

const PREF = "musikita_np_media";          // "cover" | "video"
const PREF_FS_LYRICS = "musikita_fs_lyrics";
const PREF_CALIDAD = "musikita_video_calidad";   // "auto" | 360 | 480 | 720 | 1080
const PREF_DESFASES = "musikita_video_desfases";  // { temaId: segundos a mano }
const PREF_VELOCIDAD = "musikita_velocidad";
const CALIDADES = [360, 480, 720, 1080];
const VELOCIDADES = [0.75, 1, 1.25, 1.5];
const PASO_DESFASE = 0.1;
const SONDEO_MS = 1000;                     // el servidor calcula en segundo plano
const SONDEO_MAX = 90;
const TEXTOS = {
  pendiente: "Buscando el videoclip…",
  sin_video: "Este tema no tiene videoclip",
  no_coincide: "El videoclip no coincide con esta versión",
  error: "No se pudo preparar el videoclip; se reintentará más tarde",
  remoto: "El vídeo solo se ve cuando suena en este dispositivo",
  fallo: "No se pudo cargar el vídeo",
  cargando: "Cargando vídeo…",
};
const CARGA_MAX_MS = 20000;                 // el servidor puede tardar ~10 s en preparar la URL
const SIN_DATOS_MS = 2500;

/** Tema de biblioteca (`id`) o adelanto de YouTube (`yt`), que el servidor ya sabe resolver. */
export function consultaVideoclip(track) {
  if (!track) return null;
  const yt = track.yt || (String(track.id || "").startsWith("yt:") ? String(track.id).slice(3) : "");
  if (yt && /^[A-Za-z0-9_-]{11}$/.test(yt)) return { clave: "yt:" + yt };
  if (track.id && !String(track.id).startsWith("yt:")) return { clave: String(track.id) };
  return null;
}

const SALTO_ESPERA_MS = 3000;
const SALTO_ADELANTO_MAX = 3;               // segundos
const saltos = new WeakMap();               // elemento de vídeo -> último salto
let reloj = () => performance.now();
export function _relojDePrueba(fn) { reloj = fn; }
// el usuario movió la barra: el siguiente salto del vídeo va sin espera ni adelanto
export function olvidarSaltos(el) { saltos.delete(el); }

// esclavo.currentTime debe ir a maestro.currentTime + desfase. Corrige saltos grandes de
// golpe y derivas pequeñas ajustando la velocidad, para que no se note.
export function seguir(maestro, esclavo, desfase) {
  const objetivo = maestro.currentTime + desfase;
  const dur = esclavo.duration;
  if (objetivo < 0 || (Number.isFinite(dur) && dur > 0 && objetivo > dur - 0.05)) {
    if (!esclavo.paused) esclavo.pause();
    return "fuera";
  }
  const rate = maestro.playbackRate || 1;
  if (maestro.paused) {
    if (!esclavo.paused) esclavo.pause();
    if (Math.abs(esclavo.currentTime - objetivo) > 0.25) esclavo.currentTime = objetivo;
    return "ok";
  }
  const d = esclavo.currentTime - objetivo;
  if (Math.abs(d) > 0.75 && !esclavo.seeking) {
    // Con red lenta cada salto pide otro trozo y el vídeo se queda en fotogramas sueltos
    // si se salta sin parar: entre saltos se deja cargar 3 s, y si el anterior no bastó, se
    // apunta un poco por delante para que el audio llegue cuando el vídeo ya está listo.
    // (solo mientras el vídeo está cargando: con datos de sobra se salta al momento)
    const ahora = reloj();
    const prev = saltos.get(esclavo);
    const cargando = (esclavo.readyState ?? 4) < 3;
    if (prev && cargando && ahora - prev.at < SALTO_ESPERA_MS) return "ok";
    if (prev && cargando && d > 0) return "ok";   // va por delante cargando: que llegue el audio
    const seguido = cargando && prev && ahora - prev.at < SALTO_ESPERA_MS * 3;
    const adelanto = seguido ? Math.min(SALTO_ADELANTO_MAX, (prev.adelanto || 0) + 1) : 0;
    saltos.set(esclavo, { at: ahora, adelanto });
    esclavo.currentTime = objetivo + adelanto * rate;
    esclavo.playbackRate = rate;
    if (esclavo.paused) esclavo.play().catch(() => {});
  } else if (esclavo.paused) {
    // Arranca limpio a la velocidad del audio: doblar playbackRate antes del primer fotograma
    // enfría aún más el decodificador inicial; la deriva se corrige ya en marcha.
    if (Math.abs(esclavo.playbackRate - rate) > 0.001) esclavo.playbackRate = rate;
    esclavo.play().catch(() => {});
  } else {
    // proporcional: un retraso de 0,2 s se recupera en ~3 s (velocidad ±10 % como mucho).
    // Se empieza a corregir a partir de 0,07 s y se para en 0,02: tocar la velocidad cuatro
    // veces por segundo por diferencias que no se ven también da tirones.
    const corrigiendo = Math.abs(esclavo.playbackRate - rate) > 0.001;
    const nueva = Math.abs(d) > (corrigiendo ? 0.02 : 0.07)
      ? rate * (1 - Math.round(Math.max(-0.1, Math.min(0.1, d * 0.5)) * 100) / 100) : rate;
    if (Math.abs(esclavo.playbackRate - nueva) > 0.001) esclavo.playbackRate = nueva;
  }
  return "ok";
}

// Antes de enseñar el vídeo: lo lleva un poco por delante del audio, en pausa, y espera a que
// tenga datos y el audio llegue. Así aparece ya en su sitio, sin fotogramas negros ni saltos.
export function encarar(maestro, esclavo, desfase) {
  if (esclavo.readyState < 1 || esclavo.seeking) return false;
  const objetivo = maestro.currentTime + desfase;
  const dur = esclavo.duration;
  if (objetivo < 0 || (Number.isFinite(dur) && dur > 0 && objetivo > dur - 0.05)) return true;  // seguir() decide
  if (!esclavo.paused) esclavo.pause();
  const d = esclavo.currentTime - objetivo;
  if (maestro.paused) {
    if (Math.abs(d) > 0.25) { esclavo.currentTime = objetivo; return false; }
    return esclavo.readyState >= 2;
  }
  const cargado = esclavo.readyState >= 3;
  if (d < -0.15 || d > SALTO_ADELANTO_MAX + 0.5) {
    const prev = saltos.get(esclavo);
    const ahora = reloj();
    if (prev && !cargado && ahora - prev.at < SALTO_ESPERA_MS) return false;
    const adelanto = cargado ? 0.5 : Math.min(SALTO_ADELANTO_MAX, (prev?.adelanto || 0) + 1);
    saltos.set(esclavo, { at: ahora, adelanto });
    esclavo.currentTime = objetivo + adelanto * (maestro.playbackRate || 1);
    return false;
  }
  return cargado && d <= 0.15;
}

// Dos medidas seguidas perdiendo más del 15 % de los fotogramas: el equipo no puede con esa
// calidad. `m` guarda el estado entre llamadas ({} al empezar cada vídeo).
export function pierdeFotogramas(m, calidad, ahora) {
  if (!calidad) return false;
  const total = calidad.totalVideoFrames, perdidos = calidad.droppedVideoFrames;
  if (m.at == null || total < m.total) { Object.assign(m, { at: ahora, total, perdidos, malas: 0 }); return false; }
  if (ahora - m.at < 4000) return false;
  const n = total - m.total;
  const mala = n >= 48 && (perdidos - m.perdidos) / n > 0.15;
  Object.assign(m, { at: ahora, total, perdidos, malas: mala ? m.malas + 1 : 0 });
  return m.malas >= 2;
}

// Códecs a probar, en orden. "av1vp9" deja que el servidor elija AV1 o VP9 (el de más
// resolución; YouTube suele dar 720p/1080p solo en AV1 y pesa menos que H.264). Chromium libre
// (Linux) no trae H.264; Safari no siempre VP9 ni AV1.
export function codecsPreferidos(probar, esSafari) {
  const vp9 = probar('video/webm; codecs="vp9"');
  const av1 = probar('video/mp4; codecs="av01.0.08M.08"');
  const avc = probar('video/mp4; codecs="avc1.4d401e"');
  const libre = vp9 === "probably" && av1 === "probably" ? "probably" : "";
  const orden = esSafari
    ? [["avc1", avc], ["vp9", vp9]]
    : [["av1vp9", libre], ["vp9", vp9], ["avc1", avc]];
  const si = orden.filter(([, r]) => r === "probably").map(([c]) => c);
  const quiza = orden.filter(([, r]) => r === "maybe").map(([c]) => c);
  const lista = [...si, ...quiza];
  return lista.length ? lista : ["avc1"];
}

export const esMovil = (ua = navigator.userAgent) => /Android|iPhone|iPad|Mobile/i.test(ua);

const TIPO_720 = {
  av1vp9: ['video/mp4; codecs="av01.0.05M.08"', 'video/webm; codecs="vp9"'],
  vp9: ['video/webm; codecs="vp9"'],
  avc1: ['video/mp4; codecs="avc1.4d401f"'],
};

// En el móvil, AV1/VP9 suele ir por software (tirones y batería): primero los códecs que el
// teléfono decodifica por hardware (powerEfficient). El orden relativo se mantiene.
export async function ordenarPorHardware(codecs, info) {
  const marca = await Promise.all(codecs.map(async (c) => {
    try {
      const rs = await Promise.all((TIPO_720[c] || []).map((contentType) => info({
        type: "file",
        video: { contentType, width: 1280, height: 720, bitrate: 1_500_000, framerate: 30 },
      })));
      // av1vp9: el servidor puede dar cualquiera de los dos, así que tienen que valer ambos
      return rs.length > 0 && rs.every((r) => r.supported && r.powerEfficient);
    } catch {
      return false;
    }
  }));
  const hw = codecs.filter((_, i) => marca[i]);
  return [...hw, ...codecs.filter((_, i) => !marca[i])];
}

function urlVer(video, codec, alto = 720) {
  return conAuth(`/api/ver/${encodeURIComponent(video)}?codec=${codec}&alto=${alto}`);
}

// 1080p solo cuando se nota: a pantalla completa o si el recuadro (unos 720 px como mucho)
// ocupa más de ~1300 píxeles físicos (pantallas de alta densidad).
// `fluido1080` = el navegador dice que decodifica 1080p con fluidez (mediaCapabilities).
export function altoParaPantalla({ pantallaCompleta, anchoVentana, anchoPantalla, dpr, fluido1080 = true }) {
  const px = (pantallaCompleta ? anchoPantalla : Math.min(720, anchoVentana * 0.55)) * (dpr || 1);
  return px > 1300 && fluido1080 ? 1080 : 720;
}

// Se decide al cargar cada vídeo. No cambiar el src de un clip que ya tiene búfer.
export function limiteRed(red) {
  if (red?.saveData || ["slow-2g", "2g"].includes(red?.effectiveType)) return 360;
  if (red?.effectiveType === "3g") return 480;
  return 1080;
}

// Pregunta al navegador si puede con 1080p de ese códec sin tirones (portátiles viejos con AV1).
async function puedeCon1080(codec) {
  const tipos = {
    av1vp9: 'video/mp4; codecs="av01.0.08M.08"',
    vp9: 'video/webm; codecs="vp9"',
    avc1: 'video/mp4; codecs="avc1.640028"',
  };
  try {
    const r = await navigator.mediaCapabilities.decodingInfo({
      type: "file",
      video: { contentType: tipos[codec], width: 1920, height: 1080, bitrate: 2_000_000, framerate: 30 },
    });
    return Boolean(r.supported && r.smooth);
  } catch {
    return true;   // sin la API (navegadores viejos): se decide solo por tamaño
  }
}

function limpiar(el) {
  if (!el) return;
  el.pause();
  el.removeAttribute("src");
  el.load();
}

let iniciado = false;

export function initVideoclip({ toast = () => {} } = {}) {
  if (iniciado) return;   // boot() se repite tras volver a iniciar sesión
  iniciado = true;
  const audio = document.getElementById("audio-main");
  const view = document.getElementById("now-playing-view");
  const cover = document.getElementById("np-cover");
  const wrap = document.getElementById("np-video-wrap");
  const video = document.getElementById("np-video");
  const estadoEl = document.getElementById("np-video-status");
  const btnPropio = document.getElementById("np-video-own");
  const btnCompleta = document.getElementById("np-video-full");
  const botones = [...document.querySelectorAll("[data-np-media]")];
  const dlg = document.getElementById("videoclip-dialog");
  const dlgVideo = document.getElementById("videoclip-video");
  const dlgAudio = document.getElementById("videoclip-audio");
  if (!audio || !view || !video || !wrap || !cover) return;

  let modo = localStorage.getItem(PREF) === "video" ? "video" : "cover";
  let temaId = null;          // tema de Navidrome que suena
  let info = null;            // respuesta del servidor para temaId
  let sondeos = 0;
  let sondeoTimer = null;
  let remoto = false;
  let fallo = false;
  let srcPuesto = null;
  let listo = false;           // el vídeo ya tiene imagen (no se oculta al buscar)
  let intentos = 0;            // cargas repetidas con el mismo códec
  let esperaHasta = 0;         // pausa antes de volver a cargar
  let cargaDesde = 0;          // cuándo se empezó a cargar
  let sinDatosDesde = 0;       // en marcha pero sin datos para seguir
  let altoMax = 1080;          // baja si el equipo pierde fotogramas
  let altoPuesto = 0;
  let fluidez = {};
  let calidad = Number(localStorage.getItem(PREF_CALIDAD)) || "auto";
  if (calidad !== "auto" && !CALIDADES.includes(calidad)) calidad = "auto";
  let desfases = {};
  try { desfases = JSON.parse(localStorage.getItem(PREF_DESFASES)) || {}; } catch { /* dato roto */ }
  const ajuste = () => Number(desfases[temaId]) || 0;
  const desfase = () => (Number(info?.desfase) || 0) + ajuste();
  const esSafari = /Safari/.test(navigator.userAgent) && !/Chrome|Chromium|Edg|Firefox/.test(navigator.userAgent);
  let codecs = codecsPreferidos((t) => video.canPlayType(t), esSafari);
  let codecIdx = 0;
  const movil = esMovil();
  // hasta saber qué decodifica por hardware no se pide vídeo (tarda milisegundos)
  let codecsListos = !movil || !navigator.mediaCapabilities;
  if (!codecsListos) {
    ordenarPorHardware(codecs, (cfg) => navigator.mediaCapabilities.decodingInfo(cfg))
      .then((orden) => { if (!srcPuesto) codecs = orden; })
      .finally(() => { codecsListos = true; tick(); });
  }
  const enCompleta = () => document.fullscreenElement === wrap;
  const fluido = {};             // códec -> puede con 1080p
  for (const c of codecs) puedeCon1080(c).then((ok) => { fluido[c] = ok; });
  const altoActual = () => calidad !== "auto" ? calidad : Math.min(altoMax, limiteRed(navigator.connection), movil ? 720 : altoParaPantalla({
    pantallaCompleta: enCompleta() || (screen.width * devicePixelRatio >= 1920 && !navigator.connection?.saveData),
    anchoVentana: innerWidth,
    anchoPantalla: screen.width, dpr: devicePixelRatio,
    fluido1080: fluido[codecs[codecIdx]] !== false,
  }));

  const visible = () => !view.classList.contains("hidden") && !document.hidden;

  function pintarBotones() {
    for (const b of botones) {
      const on = b.dataset.npMedia === modo;
      b.classList.toggle("active", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
    }
  }

  let fsFallback = null;
  let fsBg = null;
  let fsCover = null;
  let fsTitle = null;
  let fsArtist = null;
  let fsStatus = null;
  let ultimoTexto = "";

  function asegurarFallback() {
    if (fsFallback) return;
    fsFallback = document.createElement("div");
    fsFallback.className = "np-video-fs-fallback";
    fsFallback.setAttribute("aria-live", "polite");
    fsBg = document.createElement("img");
    fsBg.className = "np-vfs-bg";
    fsBg.alt = "";
    fsBg.setAttribute("aria-hidden", "true");
    const card = document.createElement("div");
    card.className = "np-vfs-card";
    fsCover = document.createElement("img");
    fsCover.className = "np-vfs-cover";
    fsCover.alt = "";
    fsTitle = document.createElement("div");
    fsTitle.className = "np-vfs-title";
    fsArtist = document.createElement("div");
    fsArtist.className = "np-vfs-artist";
    fsStatus = document.createElement("div");
    fsStatus.className = "np-vfs-status";
    card.append(fsCover, fsTitle, fsArtist, fsStatus);
    fsFallback.append(fsBg, card);
    fsFallback.addEventListener("dblclick", () => btnCompleta?.click());
    wrap.append(fsFallback);
  }

  function actualizarFallback() {
    asegurarFallback();
    const t = player.state.queue?.[player.state.index];
    const src = t ? coverUrl(t.coverArt || t.albumId || t.id, 600) : "/static/icon.svg";
    if (fsCover.getAttribute("src") !== src) {
      fsCover.src = src;
      fsBg.src = src;
    }
    fsTitle.textContent = t?.title || "";
    fsArtist.textContent = t?.artist || "";
    fsStatus.textContent = ultimoTexto || "";
  }

  function texto(t) {
    ultimoTexto = t || "";
    if (estadoEl && estadoEl.textContent !== ultimoTexto) estadoEl.textContent = ultimoTexto;
    if (fsStatus && wrap.classList.contains("np-video-waiting") && fsStatus.textContent !== ultimoTexto) {
      fsStatus.textContent = ultimoTexto;
    }
  }

  // Nunca salir de pantalla completa al cambiar de canción o esperar búfer:
  // si el vídeo no está listo en fullscreen, se mantiene wrap visible con la carátula.
  function mostrarVideo(si) {
    const esperando = !si && enCompleta();
    const saliendoDeEspera = si && wrap.classList.contains("np-video-waiting");
    wrap.classList.toggle("np-video-waiting", esperando);
    if (esperando) {
      actualizarFallback();
      btnCompleta?.classList.remove("hidden");
      wrap.classList.remove("hidden");
      cover.classList.add("hidden");
      view.classList.add("np-video-mode");
      mostrarControlesFs();
      return;
    }
    btnCompleta?.classList.toggle("hidden", !si);
    wrap.classList.toggle("hidden", !si);
    cover.classList.toggle("hidden", si);
    view.classList.toggle("np-video-mode", si);
    if (si && enCompleta() && (saliendoDeEspera || (wrap.classList.contains("np-fs-hud-open") && !fsHudTimer))) {
      programarOcultarFs();
    }
  }

  // --- Controles básicos en pantalla completa (auto-ocultables mientras reproduce) ---
  const SVG_PREV = '<svg width="22" height="22" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M6 5h2v14H6zm3.5 7 10.5 7V5z"/></svg>';
  const SVG_NEXT = '<svg width="22" height="22" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M16 5h2v14h-2zM4 19l10.5-7L4 5z"/></svg>';
  const SVG_PLAY = '<svg width="24" height="24" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8 5v14l11-7z"/></svg>';
  const SVG_PAUSE = '<svg width="24" height="24" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M6 5h4v14H6zm8 0h4v14h-4z"/></svg>';
  const SVG_EXIT_FS = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 3v3a2 2 0 0 1-2 2H3m18 0h-3a2 2 0 0 1-2-2V3m0 18v-3a2 2 0 0 1 2-2h3M3 16h3a2 2 0 0 1 2 2v3"/></svg>';
  const SVG_VOL = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/></svg>';
  const SVG_MUTED = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><line x1="22" y1="9" x2="16" y2="15"/><line x1="16" y1="9" x2="22" y2="15"/></svg>';
  const SVG_LIKE = '<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"/></svg>';
  const SVG_LIKE_FILL = '<svg width="19" height="19" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"/></svg>';
  const SVG_DISLIKE = '<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17 14V2"/><path d="M9 18.12 10 14H4.17a2 2 0 0 1-1.92-2.56l2.33-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.76a2 2 0 0 0-1.79 1.11L12 22a3.13 3.13 0 0 1-3-3.88Z"/></svg>';
  const SVG_LYRICS = '<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><path d="M8 9h8"/><path d="M8 13h5"/></svg>';
  const SVG_OPTS = '<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/></svg>';

  let fsBar = null;
  let fsBarTitle = null;
  let fsBarArtist = null;
  let fsCount = null;
  let fsCur = null;
  let fsDur = null;
  let fsSeek = null;
  let fsPlayBtn = null;
  let fsMuteBtn = null;
  let fsVol = null;
  let fsLikeBtn = null;
  let lastFsPlaying = null;
  let lastFsMuted = null;
  let lastFsLiked = null;
  let fsLyricsBtn = null;
  let fsLyricsBox = null;
  let fsLyricsCur = null;
  let fsLyricsNext = null;
  let fsLyricsOn = localStorage.getItem(PREF_FS_LYRICS) === "1";
  let fsOpts = null;
  let fsOptsBtn = null;
  let fsOptsOpen = false;
  let fsLyricsTrackId = null;
  let fsLyricsLines = [];
  let fsLyricsOffset = 0;
  let fsLyricsReq = 0;
  let fsHudTimer = null;
  let fsDragging = false;
  let fsWasPlaying = false;
  const finishBar = document.getElementById("finish-bar");
  let finishHomeParent = null;
  let finishHomeNext = null;

  function acoplarFinishBar(enFs) {
    if (!finishBar) return;
    if (enFs) {
      if (finishBar.parentElement !== wrap) {
        finishHomeParent = finishBar.parentElement;
        finishHomeNext = finishBar.nextSibling;
        wrap.append(finishBar);
      }
    } else if (finishHomeParent && finishBar.parentElement === wrap) {
      finishHomeParent.insertBefore(finishBar, finishHomeNext);
      finishHomeParent = null;
      finishHomeNext = null;
    }
  }

  const limpiarTextoLinea = (raw) =>
    String(raw || "").replace(/<\d+:\d+(?:\.\d+)?>/g, "").replace(/\s+/g, " ").trim();

  async function cargarLetraFs(t) {
    if (!fsLyricsOn || !enCompleta() || !t?.id) return;
    if (fsLyricsTrackId === t.id) return;
    fsLyricsTrackId = t.id;
    fsLyricsLines = [];
    fsLyricsOffset = 0;
    pintarLetraFs();
    const req = ++fsLyricsReq;
    try {
      const params = player.paramsLetra(t);
      if (!params) return;
      const data = await ytm.letra(params);
      if (req !== fsLyricsReq || fsLyricsTrackId !== t.id) return;
      if (data?.sincronizada && Array.isArray(data.lineas)) {
        fsLyricsOffset = Number(data.ajuste_ms) || 0;
        fsLyricsLines = data.lineas
          .map((l) => ({ t: Number(l.t) || 0, texto: limpiarTextoLinea(l.texto) }))
          .filter((l) => l.texto);
      }
      pintarLetraFs();
    } catch {
      if (req === fsLyricsReq) {
        fsLyricsLines = [];
        pintarLetraFs();
      }
    }
  }

  function pintarLetraFs() {
    if (!fsLyricsBox) return;
    if (!fsLyricsOn || !enCompleta() || !fsLyricsLines.length) {
      fsLyricsBox.classList.add("hidden");
      fsLyricsCur.textContent = "";
      fsLyricsNext.textContent = "";
      return;
    }
    const ms = Math.max(0, (Number(audio.currentTime) || 0) * 1000) + fsLyricsOffset;
    let idx = -1;
    for (let i = 0; i < fsLyricsLines.length; i++) {
      if (fsLyricsLines[i].t <= ms + 120) idx = i;
      else break;
    }
    const curTxt = idx >= 0 ? fsLyricsLines[idx].texto : "";
    const nextTxt = fsLyricsLines[idx + 1]?.texto || "";
    if (!curTxt && !nextTxt) {
      fsLyricsBox.classList.add("hidden");
      return;
    }
    fsLyricsBox.classList.remove("hidden");
    if (fsLyricsCur.textContent !== curTxt) fsLyricsCur.textContent = curTxt;
    if (fsLyricsNext.textContent !== nextTxt) fsLyricsNext.textContent = nextTxt;
  }

  function asegurarControlesFs() {
    if (fsBar) return;
    fsBar = document.createElement("div");
    fsBar.className = "np-fs-controls";
    fsBar.setAttribute("role", "group");
    fsBar.setAttribute("aria-label", "Controles de reproducción en pantalla completa");

    const meta = document.createElement("div");
    meta.className = "np-fs-meta";
    fsBarTitle = document.createElement("div");
    fsBarTitle.className = "np-fs-title truncate";
    const subRow = document.createElement("div");
    subRow.className = "np-fs-sub";
    fsBarArtist = document.createElement("span");
    fsBarArtist.className = "np-fs-artist truncate";
    fsCount = document.createElement("span");
    fsCount.className = "np-fs-count";
    subRow.append(fsBarArtist, fsCount);
    meta.append(fsBarTitle, subRow);

    const prog = document.createElement("div");
    prog.className = "np-fs-progress";
    fsCur = document.createElement("span");
    fsCur.className = "time";
    fsCur.textContent = "0:00";
    fsSeek = document.createElement("input");
    fsSeek.type = "range";
    fsSeek.min = "0";
    fsSeek.max = "1000";
    fsSeek.step = "1";
    fsSeek.value = "0";
    fsSeek.setAttribute("aria-label", "Progreso en pantalla completa");
    fsDur = document.createElement("span");
    fsDur.className = "time";
    fsDur.textContent = "0:00";
    prog.append(fsCur, fsSeek, fsDur);

    const row = document.createElement("div");
    row.className = "np-fs-row";
    const volWrap = document.createElement("div");
    volWrap.className = "np-fs-vol";
    fsMuteBtn = document.createElement("button");
    fsMuteBtn.type = "button";
    fsMuteBtn.className = "np-fs-btn";
    fsMuteBtn.setAttribute("aria-label", "Silenciar o activar sonido");
    fsMuteBtn.title = "Silenciar (M)";
    fsMuteBtn.innerHTML = SVG_VOL;
    fsMuteBtn.addEventListener("click", () => { player.toggleMute(); mostrarControlesFs(); });

    fsVol = document.createElement("input");
    fsVol.type = "range";
    fsVol.className = "vol-range";
    fsVol.min = "0";
    fsVol.max = "1";
    fsVol.step = "0.02";
    fsVol.value = String(player.state.settings?.volume ?? 1);
    fsVol.setAttribute("aria-label", "Volumen en pantalla completa");
    fsVol.addEventListener("input", () => {
      player.setVolume(fsVol.value);
      player.syncSliderValue(fsVol);
      mostrarControlesFs();
    });
    volWrap.append(fsMuteBtn, fsVol);

    const center = document.createElement("div");
    center.className = "np-fs-buttons";
    const prevBtn = document.createElement("button");
    prevBtn.type = "button";
    prevBtn.className = "np-fs-btn";
    prevBtn.setAttribute("aria-label", "Anterior");
    prevBtn.title = "Anterior";
    prevBtn.innerHTML = SVG_PREV;
    prevBtn.addEventListener("click", () => { player.prevTrack(); mostrarControlesFs(); });

    fsPlayBtn = document.createElement("button");
    fsPlayBtn.type = "button";
    fsPlayBtn.className = "np-fs-btn np-fs-play";
    fsPlayBtn.setAttribute("aria-label", "Reproducir o pausar");
    fsPlayBtn.title = "Reproducir / Pausar";
    fsPlayBtn.innerHTML = SVG_PLAY;
    fsPlayBtn.addEventListener("click", () => { player.togglePlay(); mostrarControlesFs(); });

    const nextBtn = document.createElement("button");
    nextBtn.type = "button";
    nextBtn.className = "np-fs-btn";
    nextBtn.setAttribute("aria-label", "Siguiente");
    nextBtn.title = "Siguiente";
    nextBtn.innerHTML = SVG_NEXT;
    nextBtn.addEventListener("click", () => { player.nextTrack(); mostrarControlesFs(); });
    center.append(prevBtn, fsPlayBtn, nextBtn);

    const rightGroup = document.createElement("div");
    rightGroup.className = "np-fs-right";

    fsLikeBtn = document.createElement("button");
    fsLikeBtn.type = "button";
    fsLikeBtn.className = "np-fs-btn";
    fsLikeBtn.setAttribute("aria-label", "Me gusta");
    fsLikeBtn.title = "Me gusta (L)";
    fsLikeBtn.innerHTML = SVG_LIKE;
    fsLikeBtn.addEventListener("click", () => { player.toggleLikeCurrent(); mostrarControlesFs(); });

    const dislikeBtn = document.createElement("button");
    dislikeBtn.type = "button";
    dislikeBtn.className = "np-fs-btn";
    dislikeBtn.setAttribute("aria-label", "No me gusta");
    dislikeBtn.title = "No me gusta y saltar";
    dislikeBtn.innerHTML = SVG_DISLIKE;
    dislikeBtn.addEventListener("click", () => { player.dislikeCurrent(); mostrarControlesFs(); });

    fsLyricsBtn = document.createElement("button");
    fsLyricsBtn.type = "button";
    fsLyricsBtn.className = "np-fs-btn";
    fsLyricsBtn.setAttribute("aria-label", "Mostrar u ocultar letra");
    fsLyricsBtn.setAttribute("aria-pressed", String(fsLyricsOn));
    fsLyricsBtn.title = "Letra compacta";
    fsLyricsBtn.innerHTML = SVG_LYRICS;
    fsLyricsBtn.addEventListener("click", () => {
      fsLyricsOn = !fsLyricsOn;
      localStorage.setItem(PREF_FS_LYRICS, fsLyricsOn ? "1" : "0");
      fsLyricsBtn.classList.toggle("active", fsLyricsOn);
      fsLyricsBtn.setAttribute("aria-pressed", String(fsLyricsOn));
      if (fsLyricsOn) {
        fsLyricsTrackId = null;
        void cargarLetraFs(player.state.queue?.[player.state.index]);
      } else {
        pintarLetraFs();
      }
      mostrarControlesFs();
    });

    const exitBtn = document.createElement("button");
    exitBtn.type = "button";
    exitBtn.className = "np-fs-btn np-fs-exit";
    exitBtn.setAttribute("aria-label", "Salir de pantalla completa");
    exitBtn.title = "Salir de pantalla completa (Esc)";
    exitBtn.innerHTML = SVG_EXIT_FS;
    exitBtn.addEventListener("click", () => {
      if (enCompleta()) document.exitFullscreen().catch(() => {});
    });
    fsOptsBtn = document.createElement("button");
    fsOptsBtn.type = "button";
    fsOptsBtn.className = "np-fs-btn";
    fsOptsBtn.setAttribute("aria-label", "Ajustes de vídeo");
    fsOptsBtn.setAttribute("aria-expanded", "false");
    fsOptsBtn.title = "Velocidad, calidad y sincronía";
    fsOptsBtn.innerHTML = SVG_OPTS;
    fsOptsBtn.addEventListener("click", () => {
      fsOptsOpen = !fsOptsOpen;
      fsOpts?.classList.toggle("open", fsOptsOpen);
      wrap.classList.toggle("np-fs-opts-open", fsOptsOpen);
      fsOptsBtn.classList.toggle("active", fsOptsOpen);
      fsOptsBtn.setAttribute("aria-expanded", String(fsOptsOpen));
      if (fsOptsOpen) pintarOpciones();
      mostrarControlesFs();
    });
    rightGroup.append(fsOptsBtn, fsLikeBtn, dislikeBtn, fsLyricsBtn, exitBtn);
    row.append(volWrap, center, rightGroup);

    fsSeek.addEventListener("pointerdown", () => { fsDragging = true; clearTimeout(fsHudTimer); });
    fsSeek.addEventListener("touchstart", () => { fsDragging = true; clearTimeout(fsHudTimer); }, { passive: true });
    for (const ev of ["pointerup", "pointercancel", "touchend", "touchcancel", "lostpointercapture", "blur"]) {
      fsSeek.addEventListener(ev, () => {
        fsDragging = false;
        programarOcultarFs();
      });
    }
    fsSeek.addEventListener("input", () => {
      const frac = Number(fsSeek.value) / 1000;
      const dur = Number.isFinite(audio.duration) ? audio.duration : (Number(player.state.queue?.[player.state.index]?.duration) || 0);
      fsCur.textContent = player.formatTime(dur * frac);
      player.syncSliderValue(fsSeek);
      player.previewSeekFraction(frac);
    });
    fsSeek.addEventListener("change", () => {
      player.seekFraction(Number(fsSeek.value) / 1000);
      mostrarControlesFs();
    });

    for (const ev of ["click", "dblclick", "pointerdown"]) {
      fsBar.addEventListener(ev, (e) => e.stopPropagation());
    }
    fsBar.addEventListener("focusin", () => {
      if (enCompleta()) mostrarControlesFs();
    });
    fsOpts = document.createElement("div");
    fsOpts.className = "np-fs-opts";
    fsOpts.setAttribute("role", "group");
    fsOpts.setAttribute("aria-label", "Ajustes de reproducción y vídeo");
    fsOpts.addEventListener("click", onOpcionClick);
    fsBar.append(fsOpts, meta, prog, row);
    fsLyricsBox = document.createElement("div");
    fsLyricsBox.className = "np-fs-lyrics hidden";
    fsLyricsBox.setAttribute("aria-live", "polite");
    fsLyricsCur = document.createElement("div");
    fsLyricsCur.className = "np-fs-lyric-cur";
    fsLyricsNext = document.createElement("div");
    fsLyricsNext.className = "np-fs-lyric-next";
    fsLyricsBox.append(fsLyricsCur, fsLyricsNext);
    wrap.append(fsLyricsBox, fsBar);
  }

  function syncControlesFs() {
    if (!fsBar || !enCompleta()) return;
    const st = player.state;
    const t = st.queue?.[st.index];
    const titleTxt = t?.title || "Sin reproducción";
    if (fsBarTitle.textContent !== titleTxt) fsBarTitle.textContent = titleTxt;
    const artistTxt = [t?.artist, t?.year].filter(Boolean).join(" · ");
    if (fsBarArtist.textContent !== artistTxt) fsBarArtist.textContent = artistTxt;
    const total = st.queue?.length || 0;
    const countTxt = total > 1 && st.index >= 0 ? `· ${st.index + 1} / ${total}` : "";
    if (fsCount.textContent !== countTxt) fsCount.textContent = countTxt;
    const liked = Boolean(t && (t.starred || player.getTrackGusto?.(t) === "like"));
    if (fsLikeBtn && lastFsLiked !== liked) {
      lastFsLiked = liked;
      fsLikeBtn.innerHTML = liked ? SVG_LIKE_FILL : SVG_LIKE;
      fsLikeBtn.classList.toggle("active", liked);
      fsLikeBtn.setAttribute("aria-pressed", String(liked));
    }
    if (fsLyricsBtn) {
      fsLyricsBtn.classList.toggle("active", fsLyricsOn);
      fsLyricsBtn.setAttribute("aria-pressed", String(fsLyricsOn));
    }
    if (fsLyricsOn && t?.id && fsLyricsTrackId !== t.id) void cargarLetraFs(t);
    else pintarLetraFs();
    const isPlaying = Boolean(st.playing);
    if (lastFsPlaying !== isPlaying) {
      lastFsPlaying = isPlaying;
      fsPlayBtn.innerHTML = isPlaying ? SVG_PAUSE : SVG_PLAY;
      fsPlayBtn.setAttribute("aria-label", isPlaying ? "Pausar" : "Reproducir");
    }
    if (fsVol && fsMuteBtn) {
      const vol = Number(st.settings?.volume ?? audio.volume ?? 1);
      const muted = Boolean(audio.muted || vol === 0);
      fsVol.value = String(muted ? 0 : vol);
      fsVol.setAttribute("aria-valuetext", `${Math.round((muted ? 0 : vol) * 100)}%`);
      player.syncSliderValue(fsVol);
      if (lastFsMuted !== muted) {
        lastFsMuted = muted;
        fsMuteBtn.innerHTML = muted ? SVG_MUTED : SVG_VOL;
        fsMuteBtn.setAttribute("aria-label", muted ? "Activar sonido" : "Silenciar");
      }
    }
    if (!fsDragging) {
      const dur = Number.isFinite(audio.duration) && audio.duration > 0
        ? audio.duration
        : (Number(t?.duration) || 0);
      const cur = Number.isFinite(audio.currentTime) ? Math.max(0, audio.currentTime) : 0;
      const frac = dur > 0 ? Math.min(1, cur / dur) : 0;
      fsSeek.value = String(Math.round(frac * 1000));
      player.syncSliderValue(fsSeek);
      fsCur.textContent = player.formatTime(cur);
      fsDur.textContent = player.formatTime(dur);
    }
  }

  function programarOcultarFs() {
    clearTimeout(fsHudTimer);
    fsHudTimer = null;
    if (!enCompleta() || !player.state.playing || fsDragging || wrap.classList.contains("np-video-waiting")) return;
    fsHudTimer = setTimeout(() => {
      fsHudTimer = null;
      if (enCompleta() && player.state.playing && !fsDragging && !wrap.classList.contains("np-video-waiting")) {
        wrap.classList.remove("np-fs-hud-open");
        if (fsBar?.contains(document.activeElement)) document.activeElement.blur?.();
      }
    }, 3000);
  }

  function mostrarControlesFs() {
    if (!enCompleta()) return;
    asegurarControlesFs();
    syncControlesFs();
    wrap.classList.add("np-fs-hud-open");
    programarOcultarFs();
  }

  function recargar(espera = 0) {
    limpiar(video);
    srcPuesto = null;
    listo = false;
    sinDatosDesde = 0;
    esperaHasta = performance.now() + espera;
  }

  // Un fallo suelto (red, YouTube, reinicio del servidor) no agota los códecs: se repite dos
  // veces con pausa. Si el navegador no sabe decodificarlo, se pasa al siguiente sin esperar.
  function trasFallo(decodificacion = false) {
    if (!decodificacion && intentos < 2) {
      intentos++;
      recargar(intentos === 1 ? 1000 : 3000);
    } else if (codecIdx + 1 < codecs.length) {
      codecIdx++;
      intentos = 0;
      recargar();
    } else {
      fallo = true;
    }
    tick();
  }

  // Decide qué se ve y sincroniza. Se llama cada 250 ms y en los eventos del audio.
  function tick() {
    const quiere = modo === "video" && visible();
    if (!document.hidden && diferido && temaId && !remoto) void pedir();
    btnPropio?.classList.toggle("hidden", !(modo === "video" && info?.estado === "no_coincide" && info.video));
    if (!quiere) {
      mostrarVideo(false);
      if (!video.paused) video.pause();
      fluidez = {};
      sinDatosDesde = 0;
      cargaDesde = performance.now();     // oculto no cuenta como carga lenta
      if (modo !== "video") texto("");
      return;
    }
    if (remoto) { mostrarVideo(false); if (!video.paused) video.pause(); texto(TEXTOS.remoto); return; }
    if (!temaId) { mostrarVideo(false); texto(""); return; }
    if (!info || info.estado !== "ok") {
      mostrarVideo(false);
      texto(info ? TEXTOS[info.estado] || "" : TEXTOS.pendiente);
      return;
    }
    if (fallo) { mostrarVideo(false); texto(TEXTOS.fallo); return; }
    if (!codecsListos) { mostrarVideo(false); texto(TEXTOS.pendiente); return; }
    // Redimensionar el mismo elemento conserva el búfer y la posición. Cambiar src al
    // entrar o salir de pantalla completa obligaba a Firefox a cargar y buscar de nuevo.
    const clave = `${info.video}|${codecs[codecIdx]}`;
    const ahora = performance.now();
    if (srcPuesto !== clave) {
      if (ahora < esperaHasta) { mostrarVideo(false); texto(TEXTOS.cargando); return; }
      srcPuesto = clave;
      listo = false;
      cargaDesde = ahora;
      fluidez = {};
      altoPuesto = altoActual();
      olvidarSaltos(video);
      video.src = urlVer(info.video, codecs[codecIdx], altoPuesto);
    }
    if (!listo) {
      if (!encarar(audio, video, desfase())) {
        mostrarVideo(false);
        texto(TEXTOS.cargando);
        if (ahora - cargaDesde > CARGA_MAX_MS) trasFallo();
        return;
      }
      listo = true;
      olvidarSaltos(video);
      intentos = 0;
      sinDatosDesde = 0;
    }
    texto("");
    // final distinto en el vídeo (outro cambiada): a partir de `hasta` vuelve la carátula
    const hasta = Number(info.hasta) || 0;
    const r = hasta && audio.currentTime >= hasta
      ? (video.paused || video.pause(), "fuera")
      : seguir(audio, video, desfase());
    // Sin datos un rato, se vuelve a la carátula en vez de dejar la imagen congelada o en negro.
    if (r === "ok" && !audio.paused && video.readyState < 3) {
      sinDatosDesde ||= ahora;
      if (ahora - sinDatosDesde > SIN_DATOS_MS) {
        listo = false;
        cargaDesde = ahora;
        fluidez = {};
        mostrarVideo(false);
        texto(TEXTOS.cargando);
        return;
      }
    } else {
      sinDatosDesde = 0;
    }
    mostrarVideo(r === "ok");
    if (r === "ok" && calidad === "auto" && !audio.paused && altoPuesto > 480
        && pierdeFotogramas(fluidez, video.getVideoPlaybackQuality?.(), ahora)) {
      altoMax = altoPuesto > 720 ? 720 : 480;
      recargar();
    }
  }

  const urlInfo = (clave) => {
    const qs = String(clave).startsWith("yt:")
      ? `yt=${encodeURIComponent(String(clave).slice(3))}`
      : `id=${encodeURIComponent(clave)}`;
    return `/api/videoclip?${qs}&codec=${codecs[codecIdx]}&alto=${altoActual()}`;
  };

  // El servidor calcula el videoclip del tema siguiente mientras suena este: al llegar, ya está.
  const precargados = new Set();
  function precargarSiguiente() {
    const st = player.state;
    if (remoto || modo !== "video" || document.hidden || limiteRed(navigator.connection) < 720) return;
    const t = st.queue?.[st.index + 1];
    const id = consultaVideoclip(t)?.clave || null;
    const clave = `${id}|${codecs[codecIdx]}|${altoActual()}`;   // otro formato: se vuelve a precargar
    if (!id || precargados.has(clave)) return;
    precargados.add(clave);
    if (precargados.size > 200) precargados.clear();
    apiJson(urlInfo(id)).catch(() => precargados.delete(clave));
  }

  let diferido = false;
  async function pedir() {
    clearTimeout(sondeoTimer);
    const id = temaId;
    if (!id || modo !== "video" || remoto) return;
    // Prepara con la vista cerrada; espera si toda la pestaña está en segundo plano.
    diferido = document.hidden;
    if (diferido) return;
    try {
      const r = await apiJson(urlInfo(id));
      if (id !== temaId) return;            // cambió de tema mientras tanto
      info = r;
      if (r.estado !== "pendiente") precargarSiguiente();
      if (r.estado === "pendiente" && sondeos++ < SONDEO_MAX) {
        sondeoTimer = setTimeout(pedir, SONDEO_MS);
      } else if (r.estado === "pendiente") {
        info = { estado: "error" };
      }
    } catch {
      if (id === temaId) info = { estado: "error" };
    }
    tick();
  }

  function cambiarTema(id) {
    if (id === temaId) return;
    temaId = id;
    diferido = false;
    info = null;
    sondeos = 0;
    fallo = false;
    srcPuesto = null;
    listo = false;
    codecIdx = 0;
    intentos = 0;
    esperaHasta = 0;
    sinDatosDesde = 0;
    clearTimeout(sondeoTimer);
    limpiar(video);
    mostrarVideo(false);
    if (modo === "video") pedir();
    tick();
  }

  const onPlayerChange = (st) => {
    const eraRemoto = remoto;
    remoto = Boolean(st.remote);
    const t = st.queue?.[st.index];
    const id = consultaVideoclip(t)?.clave || null;
    // de mando a local con el mismo tema: en remoto no se pidió nada, hay que pedirlo ahora
    if (eraRemoto && !remoto && id === temaId && !info && modo === "video") pedir();
    cambiarTema(id);
  };
  player.subscribe(onPlayerChange);
  onPlayerChange(player.state);

  for (const b of botones) {
    b.addEventListener("click", () => {
      modo = b.dataset.npMedia === "video" ? "video" : "cover";
      localStorage.setItem(PREF, modo);
      pintarBotones();
      if (modo === "video" && (!info || info.estado === "pendiente" || info.estado === "error" || fallo)) {
        // reintento manual: se reinicia el estado de error y se vuelve a preguntar
        sondeos = 0; fallo = false; codecIdx = 0; intentos = 0; esperaHasta = 0; srcPuesto = null; listo = false;
        pedir();
      }
      tick();
    });
  }

  video.addEventListener("error", () => {
    if (!video.getAttribute("src")) return;
    trasFallo(video.error?.code === 3);   // MEDIA_ERR_DECODE
  });
  video.addEventListener("canplay", tick);
  video.addEventListener("playing", tick);
  document.addEventListener("visibilitychange", tick);
  audio.addEventListener("seeking", () => olvidarSaltos(video));
  btnCompleta?.addEventListener("click", () => {
    if (enCompleta()) document.exitFullscreen().catch(() => {});
    else wrap.requestFullscreen?.().catch(() => toast("No se pudo poner a pantalla completa"));
  });
  video.addEventListener("dblclick", () => btnCompleta?.click());
  // Clic de ratón en el vídeo alterna pausa, como YouTube en el escritorio. En táctil,
  // el primer toque con el HUD oculto solo lo muestra: si no, mirar los controles pararía
  // la música. El segundo toque, ya con el HUD visible y fuera de los controles, sí pausa.
  // El doble clic dispara dos clics y luego entra o sale de pantalla completa, así que
  // con ratón la reproducción queda igual. Los controles paran el evento.
  const cerrarOpcionesFs = () => {
    fsOptsOpen = false;
    fsOpts?.classList.remove("open");
    wrap.classList.remove("np-fs-opts-open");
    fsOptsBtn?.classList.remove("active");
    fsOptsBtn?.setAttribute("aria-expanded", "false");
  };
  const esControlFs = (target) => Boolean(target?.closest?.(
    ".np-fs-controls, .np-fs-opts, .finish-bar, button, a, input, label, select, textarea"));
  let tactilSoloMuestra = false;
  let clicCerroMenu = false;
  wrap.addEventListener("pointerdown", (e) => {
    tactilSoloMuestra = Boolean(enCompleta() && e.pointerType === "touch" && !esControlFs(e.target)
      && !wrap.classList.contains("np-fs-hud-open"));
  }, true);
  wrap.addEventListener("pointercancel", () => { tactilSoloMuestra = false; });
  wrap.addEventListener("click", (e) => {
    if (!enCompleta()) return;
    if (e.button != null && e.button !== 0) return;
    if (esControlFs(e.target)) return;
    // el segundo clic de un doble clic que empezó cerrando el menú tampoco pausa
    if (clicCerroMenu && e.detail > 1) return;
    clicCerroMenu = fsOptsOpen;
    // como YouTube: un toque fuera del menú de ajustes solo lo cierra
    if (fsOptsOpen) {
      tactilSoloMuestra = false;
      cerrarOpcionesFs();
      mostrarControlesFs();
      return;
    }
    if (tactilSoloMuestra) {
      tactilSoloMuestra = false;
      mostrarControlesFs();
      return;
    }
    tactilSoloMuestra = false;
    player.togglePlay();
    mostrarControlesFs();
  });
  document.addEventListener("fullscreenchange", () => {
    const fs = enCompleta();
    acoplarFinishBar(fs);
    if (fs) {
      fsWasPlaying = Boolean(player.state.playing);
      mostrarControlesFs();
    } else {
      clearTimeout(fsHudTimer);
      fsHudTimer = null;
      wrap.classList.remove("np-fs-hud-open");
      cerrarOpcionesFs();
      if (wrap.classList.contains("np-video-waiting")) mostrarVideo(false);
    }
    tick();
  });
  for (const ev of ["pointermove", "pointerdown"]) {
    wrap.addEventListener(ev, () => {
      if (enCompleta()) mostrarControlesFs();
    });
  }
  document.addEventListener("keydown", (e) => {
    if (!enCompleta()) return;
    if (e.target.closest?.("input,textarea,select,[contenteditable]")) return;
    if (e.key === "ArrowLeft") {
      e.preventDefault();
      if (e.shiftKey) player.prevTrack();
      else {
        const dur = Number.isFinite(audio.duration) ? audio.duration : 0;
        if (dur > 0) player.seekFraction(Math.max(0, (audio.currentTime - 10) / dur));
      }
      mostrarControlesFs();
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      if (e.shiftKey) player.nextTrack();
      else {
        const dur = Number.isFinite(audio.duration) ? audio.duration : 0;
        if (dur > 0) player.seekFraction(Math.min(1, (audio.currentTime + 10) / dur));
      }
      mostrarControlesFs();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      const cur = Number(player.state.settings?.volume ?? audio.volume ?? 1);
      player.setVolume(Math.min(1, Math.round((cur + 0.05) * 100) / 100));
      mostrarControlesFs();
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      const cur = Number(player.state.settings?.volume ?? audio.volume ?? 1);
      player.setVolume(Math.max(0, Math.round((cur - 0.05) * 100) / 100));
      mostrarControlesFs();
    }
  });
  audio.addEventListener("timeupdate", syncControlesFs);
  audio.addEventListener("durationchange", syncControlesFs);
  audio.addEventListener("loadedmetadata", syncControlesFs);
  player.subscribe(() => {
    if (!enCompleta()) { fsWasPlaying = Boolean(player.state.playing); return; }
    syncControlesFs();
    const playing = Boolean(player.state.playing);
    if (!playing) {
      clearTimeout(fsHudTimer);
      fsHudTimer = null;
      wrap.classList.add("np-fs-hud-open");
    } else if (!fsWasPlaying) {
      programarOcultarFs();
    }
    fsWasPlaying = playing;
  });
  for (const ev of ["play", "pause", "seeked", "ratechange"]) audio.addEventListener(ev, tick);
  setInterval(tick, 250);

  // --- Ver el videoclip aparte, con su propio sonido (pausa la música) ---
  let dlgTimer = null;
  let dlgVideoId = null;        // el tema puede cambiar con el diálogo abierto
  function cerrarPropio() {
    dlgVideoId = null;
    clearInterval(dlgTimer);
    limpiar(dlgVideo);
    limpiar(dlgAudio);
    if (dlg?.open) dlg.close();
  }
  btnPropio?.addEventListener("click", () => {
    if (!dlg || !info?.video) return;
    if (!audio.paused) audio.pause();
    dlgCodec = codecIdx;
    dlgVideoId = info.video;
    dlgAudio.volume = audio.volume;
    dlgAudio.muted = audio.muted;
    dlgVideo.src = urlVer(dlgVideoId, codecs[dlgCodec], Math.min(720, limiteRed(navigator.connection)));
    dlgAudio.src = conAuth(`/api/oir/${encodeURIComponent(dlgVideoId)}`);
    dlg.showModal();
    dlgVideo.play().catch(() => {});
    // el vídeo manda (tiene los controles); el audio le sigue
    clearInterval(dlgTimer);
    dlgTimer = setInterval(() => seguir(dlgVideo, dlgAudio, 0), 250);
  });
  for (const ev of ["play", "pause", "seeked"]) {
    dlgVideo?.addEventListener(ev, () => { if (dlgVideo.getAttribute("src")) seguir(dlgVideo, dlgAudio, 0); });
  }
  let dlgCodec = 0;
  dlgVideo?.addEventListener("error", () => {
    if (!dlgVideo.getAttribute("src") || !dlgVideoId) return;
    if (dlgCodec + 1 < codecs.length) {
      dlgCodec++;
      dlgVideo.src = urlVer(dlgVideoId, codecs[dlgCodec], Math.min(720, limiteRed(navigator.connection)));
      dlgVideo.play().catch(() => {});
    } else {
      toast("No se pudo cargar el videoclip");
      cerrarPropio();
    }
  });
  dlgAudio?.addEventListener("error", () => {
    if (dlgAudio.getAttribute("src")) toast("No se pudo cargar el sonido del videoclip");
  });
  document.getElementById("videoclip-close")?.addEventListener("click", cerrarPropio);
  dlg?.addEventListener("close", cerrarPropio);

  // --- Ajustes: velocidad, calidad del vídeo y sincronía a mano ---
  const opciones = document.getElementById("np-video-opts");
  const velocidadGuardada = Number(localStorage.getItem(PREF_VELOCIDAD));
  function ponerVelocidad(v) {
    audio.defaultPlaybackRate = v;    // se mantiene al cambiar de tema
    audio.playbackRate = v;
    localStorage.setItem(PREF_VELOCIDAD, String(v));
  }
  if (VELOCIDADES.includes(velocidadGuardada)) ponerVelocidad(velocidadGuardada);
  function htmlOpciones() {
    const boton = (dato, valor, texto, activo, nombre) =>
      `<button type="button" data-${dato}="${valor}"${activo === null ? "" : ` aria-pressed="${activo}"`}${nombre ? ` aria-label="${nombre}"` : ""}>${texto}</button>`;
    const grupo = (titulo, contenido, clase = "np-seg", nota = "") =>
      `<section><h3>${titulo}</h3><div class="${clase}" role="group" aria-label="${titulo}">${contenido}</div>${nota}</section>`;
    const s = ajuste();
    const segundos = `${s > 0 ? "+" : ""}${s.toFixed(1).replace(".", ",")} s`;
    return grupo("Velocidad", VELOCIDADES.map((v) => boton("velocidad", v, `${String(v).replace(".", ",")}×`, audio.defaultPlaybackRate === v)).join("")) +
      grupo("Calidad del vídeo", ["auto", ...CALIDADES].map((c) => boton("calidad", c, c === "auto" ? "Auto" : `${c}p`, calidad === c)).join("")) +
      (info?.estado === "ok" ? grupo("Sincronía de este vídeo",
        boton("desfase", -PASO_DESFASE, "−0,1 s", null, "Retrasar el vídeo 0,1 segundos") +
        `<output>${segundos}</output>` +
        boton("desfase", PASO_DESFASE, "+0,1 s", null, "Adelantar el vídeo 0,1 segundos"),
        "np-seg np-sync", `<p>Si la imagen va por detrás del sonido, pulsa +.</p>`) : "");
  }
  function pintarOpciones() {
    const html = htmlOpciones();
    if (opciones) opciones.innerHTML = html;
    if (fsOpts) fsOpts.innerHTML = html;
  }
  function onOpcionClick(e) {
    const d = e.target.closest("button")?.dataset;
    if (!d) return;
    if (d.velocidad) ponerVelocidad(Number(d.velocidad));
    if (d.calidad) {
      calidad = d.calidad === "auto" ? "auto" : Number(d.calidad);
      localStorage.setItem(PREF_CALIDAD, String(calidad));
      altoMax = 1080;
      fallo = false;
      recargar();
    }
    if (d.desfase && temaId) {
      const v = Math.round((ajuste() + Number(d.desfase)) * 10) / 10;
      if (v) desfases[temaId] = v; else delete desfases[temaId];
      localStorage.setItem(PREF_DESFASES, JSON.stringify(desfases));
    }
    pintarOpciones();
    tick();
  }
  opciones?.addEventListener("toggle", pintarOpciones);
  opciones?.addEventListener("click", onOpcionClick);

  pintarBotones();
  player.refresh();             // toma el tema que ya suena (cola restaurada antes de iniciar)
  tick();
}
