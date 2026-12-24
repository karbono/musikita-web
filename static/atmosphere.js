// Motor de atmósfera visual adaptativa por cuenta, gustos, portada y audio.

export const THEME_PRESETS = [
  {
    id: "auto",
    label: "Automático",
    hint: "Tus gustos + portada",
    h1: 217, s1: 86, l1: 52,
    h2: 199, s2: 88, l2: 48,
    h3: 172, s3: 64, l3: 44,
    accentH: 213, accentS: 90, accentL: 66,
    waveSpeed: 1,
  },
  {
    id: "cobalt",
    label: "Cobalto",
    hint: "Pizarra y azul acero",
    h1: 217, s1: 86, l1: 52,
    h2: 199, s2: 88, l2: 48,
    h3: 172, s3: 64, l3: 44,
    accentH: 213, accentS: 92, accentL: 68,
    waveSpeed: 0.95,
  },
  {
    id: "emerald",
    label: "Esmeralda Nocturna",
    hint: "Fresco y profundo",
    h1: 158, s1: 72, l1: 42,
    h2: 205, s2: 74, l2: 46,
    h3: 268, s3: 62, l3: 46,
    accentH: 158, accentS: 68, accentL: 56,
    waveSpeed: 1,
  },
  {
    id: "sunset",
    label: "Atardecer Cálido",
    hint: "Ámbar y coral",
    h1: 16, s1: 82, l1: 48,
    h2: 342, s2: 74, l2: 46,
    h3: 42, s3: 78, l3: 50,
    accentH: 24, accentS: 86, accentL: 62,
    waveSpeed: 1.08,
  },
  {
    id: "aurora",
    label: "Aurora Índigo",
    hint: "Eléctrico y espacial",
    h1: 245, s1: 72, l1: 52,
    h2: 192, s2: 78, l2: 46,
    h3: 295, s3: 66, l3: 48,
    accentH: 238, accentS: 82, accentL: 68,
    waveSpeed: 1.15,
  },
  {
    id: "ember",
    label: "Rubí y Brasa",
    hint: "Intenso y nocturno",
    h1: 350, s1: 76, l1: 46,
    h2: 24, s2: 78, l2: 48,
    h3: 278, s3: 60, l3: 42,
    accentH: 350, accentS: 82, accentL: 64,
    waveSpeed: 1.12,
  },
  {
    id: "ocean",
    label: "Océano Calma",
    hint: "Sereno y fluido",
    h1: 196, s1: 76, l1: 44,
    h2: 168, s2: 70, l2: 42,
    h3: 228, s3: 66, l3: 46,
    accentH: 196, accentS: 82, accentL: 60,
    waveSpeed: 0.85,
  },
  {
    id: "neon",
    label: "Neón Synthwave",
    hint: "Magenta y cian",
    h1: 300, s1: 78, l1: 48,
    h2: 190, s2: 80, l2: 46,
    h3: 330, s3: 74, l3: 50,
    accentH: 310, accentS: 84, accentL: 66,
    waveSpeed: 1.2,
  },
  {
    id: "forest",
    label: "Bosque Musgo",
    hint: "Verdes profundos",
    h1: 100, s1: 52, l1: 38,
    h2: 145, s2: 58, l2: 38,
    h3: 60, s3: 50, l3: 40,
    accentH: 110, accentS: 60, accentL: 60,
    waveSpeed: 0.9,
  },
  {
    id: "graphite",
    label: "Grafito",
    hint: "Sobrio y neutro",
    h1: 215, s1: 14, l1: 36,
    h2: 200, s2: 12, l2: 32,
    h3: 230, s3: 18, l3: 38,
    accentH: 210, accentS: 62, accentL: 66,
    waveSpeed: 0.8,
  },
  {
    id: "lavender",
    label: "Lavanda Niebla",
    hint: "Suave y violeta",
    h1: 270, s1: 58, l1: 48,
    h2: 320, s2: 54, l2: 48,
    h3: 220, s3: 56, l3: 48,
    accentH: 272, accentS: 70, accentL: 70,
    waveSpeed: 0.9,
  },
];

export const SCENES = [
  { id: "auto", label: "Automática" },
  { id: "artista", label: "Artista" },
  { id: "portada", label: "Portada" },
  { id: "orbes", label: "Orbes" },
  { id: "particulas", label: "Partículas" },
  { id: "espectro", label: "Espectro" },
];
const SCENE_IDS = SCENES.map((x) => x.id);

const GENRE_MOODS = [
  {
    key: "urban",
    label: "Urbano y Ritmo",
    match: /(rap|trap|hip[- ]?hop|urbano|reggaeton|latin|drill|r&b|grime)/i,
    preset: "sunset",
    scene: "artista",
    speed: 1.1,
  },
  {
    key: "flamenco",
    label: "Raíz y Calidez",
    match: /(flamenco|rumba|pop|indie|folk|cantautor|ac[uú]stic|soul|funk)/i,
    preset: "ember",
    scene: "portada",
    speed: 0.95,
  },
  {
    key: "rock",
    label: "Guitarras y Energía",
    match: /(rock|metal|punk|grunge|alternat|hardcore|ska)/i,
    preset: "ember",
    scene: "espectro",
    speed: 1.15,
  },
  {
    key: "electronic",
    label: "Electrónica y Pulso",
    match: /(electr|techno|house|trance|edm|synth|dance|drum|dubstep)/i,
    preset: "aurora",
    scene: "particulas",
    speed: 1.2,
  },
  {
    key: "calm",
    label: "Atmósfera Serena",
    match: /(cl[aá]sic|classical|jazz|ambient|chill|lo[- ]?fi|piano|instrumental|soundtrack|bsO)/i,
    preset: "ocean",
    scene: "portada",
    speed: 0.75,
  },
];

const USER_PRESET_KEYS = ["emerald", "sunset", "aurora", "ember", "ocean"];

export function moodForGenre(genre) {
  const g = String(genre || "");
  if (!g) return null;
  return GENRE_MOODS.find((m) => m.match.test(g)) || null;
}

export function pickScene({ setting = "auto", mood = null, hasPhotos = false } = {}) {
  let scene = SCENE_IDS.includes(setting) ? setting : "auto";
  if (scene === "auto") scene = mood?.scene || "artista";
  if (scene === "artista" && !hasPhotos) scene = "portada";
  return scene;
}

export function hashUserSeed(username) {
  const s = String(username || "guest").trim().toLowerCase();
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

export function calibrateAccent(h, s, l, light = false) {
  const hue = ((Math.round(Number(h) || 0) % 360) + 360) % 360;
  const sat = Math.max(62, Math.min(82, Math.round(Number(s) || 70)));
  let lig = light ? 48 : Math.max(58, Math.min(68, Math.round(Number(l) || 62)));
  // El mismo valor de L en HSL puede dar un azul muy oscuro y un amarillo claro.
  // Elevar solo lo necesario para que se lean los enlaces sobre los paneles oscuros.
  function linear(n) {
    const k = (n + hue/30) % 12;
    const channel = lig/100 - sat/100 * (1 - lig/100) * Math.max(-1, Math.min(k-3, 9-k, 1));
    return channel <= .04045 ? channel/12.92 : ((channel+.055)/1.055)**2.4;
  }
  const luminance = () => .2126*linear(0) + .7152*linear(8) + .0722*linear(4);
  if (light) while (lig > 18 && luminance() > .14) lig--;
  else while (lig < 85 && luminance() < .42) lig++;
  return { h: hue, s: sat, l: lig };
}

function presetById(id) {
  return THEME_PRESETS.find((p) => p.id === id) || THEME_PRESETS[0];
}

export function detectTasteProfile({ user = "guest", albums = [], starredSongs = [] } = {}) {
  const counts = new Map();
  const seenCovers = [];
  const pushCover = (c) => {
    if (!c || seenCovers.includes(c) || seenCovers.length >= 4) return;
    seenCovers.push(c);
  };

  for (const a of albums || []) {
    if (a?.coverArt || a?.id) pushCover(a.coverArt || a.id);
    const g = String(a?.genre || "");
    if (!g) continue;
    for (const m of GENRE_MOODS) {
      if (m.match.test(g)) counts.set(m.key, (counts.get(m.key) || 0) + 2);
    }
  }
  for (const s of starredSongs || []) {
    if (s?.coverArt || s?.albumId) pushCover(s.coverArt || s.albumId);
    const g = String(s?.genre || "");
    if (!g) continue;
    for (const m of GENRE_MOODS) {
      if (m.match.test(g)) counts.set(m.key, (counts.get(m.key) || 0) + 1);
    }
  }

  let bestMood = null;
  let bestScore = 0;
  for (const m of GENRE_MOODS) {
    const sc = counts.get(m.key) || 0;
    if (sc > bestScore) {
      bestScore = sc;
      bestMood = m;
    }
  }

  if (bestMood) {
    const base = presetById(bestMood.preset);
    return {
      label: bestMood.label,
      palette: { ...base },
      covers: seenCovers,
      fromTaste: true,
      mood: bestMood,
    };
  }

  const seed = hashUserSeed(user);
  const fallbackKey = USER_PRESET_KEYS[seed % USER_PRESET_KEYS.length];
  const base = presetById(fallbackKey);
  return {
    label: base.label,
    palette: { ...base },
    covers: seenCovers,
    fromTaste: false,
  };
}

function rgbToHsl(r, g, b) {
  r /= 255;
  g /= 255;
  b /= 255;
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  let h = 0;
  let s = 0;
  const l = (max + min) / 2;
  if (max !== min) {
    const d = max - min;
    s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    switch (max) {
      case r:
        h = (g - b) / d + (g < b ? 6 : 0);
        break;
      case g:
        h = (b - r) / d + 2;
        break;
      default:
        h = (r - g) / d + 4;
        break;
    }
    h /= 6;
  }
  return [h * 360, s * 100, l * 100];
}

export async function extractColorsFromCover(url) {
  if (!url || typeof document === "undefined") return null;
  try {
    const img = new Image();
    img.decoding = "async";
    if (url.startsWith("http") && !url.startsWith(location.origin)) {
      img.crossOrigin = "anonymous";
    }
    await new Promise((resolve, reject) => {
      img.onload = resolve;
      img.onerror = reject;
      img.src = url;
    });
    const canvas = document.createElement("canvas");
    canvas.width = 24;
    canvas.height = 24;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    if (!ctx) return null;
    ctx.drawImage(img, 0, 0, 24, 24);
    const data = ctx.getImageData(0, 0, 24, 24).data;

    const buckets = Array.from({ length: 12 }, () => ({ count: 0, hSum: 0, sSum: 0, lSum: 0 }));
    for (let i = 0; i < data.length; i += 4) {
      if (data[i + 3] < 128) continue;
      const [h, s, l] = rgbToHsl(data[i], data[i + 1], data[i + 2]);
      if (l < 16 || l > 88 || s < 18) continue;
      const idx = Math.floor(h / 30) % 12;
      const b = buckets[idx];
      b.count += 1;
      b.hSum += h;
      b.sSum += s;
      b.lSum += l;
    }

    const sorted = buckets
      .map((b, idx) => ({ ...b, idx }))
      .filter((b) => b.count > 0)
      .sort((a, b) => b.count - a.count);

    if (!sorted.length) return null;
    const primary = sorted[0];
    const h1 = Math.round(primary.hSum / primary.count);
    const s1 = Math.round(primary.sSum / primary.count);
    const l1 = Math.round(primary.lSum / primary.count);

    const secondary = sorted.find((b) => Math.abs(b.idx - primary.idx) >= 2) || primary;
    const h2 = secondary === primary ? (h1 + 48) % 360 : Math.round(secondary.hSum / secondary.count);
    const h3 = (h1 + 210) % 360;
    const acc = calibrateAccent(h1, s1, l1);

    return {
      h1, s1: Math.max(55, Math.min(82, s1)), l1: Math.max(36, Math.min(54, l1)),
      h2, s2: 68, l2: 44,
      h3, s3: 60, l3: 40,
      accentH: acc.h, accentS: acc.s, accentL: acc.l,
      waveSpeed: 1.05,
    };
  } catch {
    return null;
  }
}

export const SKINS = {
  original: "Original", material: "Material 3", crystal: "Crystal", amoled: "AMOLED",
  nordic: "Nordic", hifi: "Retro Hi-Fi", neon: "Neon", minimal: "Minimal",
};

const validSkin = id => typeof id === "string" && Object.prototype.hasOwnProperty.call(SKINS,id);

export function scheduledSkin(app, hour = new Date().getHours()) {
  const { night, start, end } = app;
  const active = start > end ? hour >= start || hour < end : hour >= start && hour < end;
  return active && validSkin(night) ? night : app.skin;
}

const MODES = ["dark", "light", "system"];
const wantsLight = globalThis.matchMedia?.("(prefers-color-scheme: light)");

/** «system» sigue al aparato; el resto manda sobre él. */
export function isLight(app, system = Boolean(wantsLight?.matches)) {
  return app.mode === "light" || (app.mode === "system" && system);
}

function applyMode(app) {
  const root = document.documentElement;
  if (isLight(app)) root.dataset.mode = "light";
  else delete root.dataset.mode;
  // mode.js lo lee antes de pintar, cuando aún no se sabe de quién es la sesión.
  try { localStorage.setItem("musiquita_mode", app.mode); } catch { /* sin almacenamiento */ }
}

function applySkin(skin) {
  const root = document.documentElement;
  if (skin === "original") delete root.dataset.skin;
  else root.dataset.skin = skin;
  document.querySelector('meta[name="theme-color"]')?.setAttribute(
    "content", getComputedStyle(root).getPropertyValue("--bg").trim() || "#0f172a"
  );
}

export function getAppearance(user) {
  const key = `musiquita_appearance_${user || "guest"}`;
  try {
    const raw = JSON.parse(localStorage.getItem(key) || "{}");
    // Antes de entrar se respeta el último modo usado en este navegador.
    if (!raw.mode && key.endsWith("_guest")) raw.mode = localStorage.getItem("musiquita_mode");
    return {
      skin: validSkin(raw.skin) ? raw.skin : "original",
      mode: MODES.includes(raw.mode) ? raw.mode : "dark",
      night: validSkin(raw.night) ? raw.night : "",
      start: Number.isInteger(raw.start) && raw.start>=0 && raw.start<24 ? raw.start : 21,
      end: Number.isInteger(raw.end) && raw.end>=0 && raw.end<24 ? raw.end : 8,
      eco: Boolean(raw.eco),
      preset: raw.preset || "auto",
      bgMode: raw.bgMode || "interactive",
      audioReactive: raw.audioReactive !== false,
      scene: SCENE_IDS.includes(raw.scene) ? raw.scene : "auto",
    };
  } catch {
    return { skin: "original", mode: "dark", night:"", start:21, end:8, preset: "auto", bgMode: "interactive", audioReactive: true, scene: "auto" };
  }
}

export function saveAppearance(user, patch) {
  const key = `musiquita_appearance_${user || "guest"}`;
  const next = { ...getAppearance(user), ...patch };
  try {
    localStorage.setItem(key, JSON.stringify(next));
  } catch { /* ignore storage quota */ }
  return next;
}

function applyPalette(pal) {
  if (!pal || typeof document === "undefined") return;
  const root = document.documentElement;
  const color = [pal.accentH ?? pal.h1, pal.accentS ?? pal.s1, pal.accentL ?? pal.l1];
  const acc = calibrateAccent(...color, isLight(ctrl.appearance));
  const dark = calibrateAccent(...color);
  root.style.setProperty("--accent-dark", `hsl(${dark.h}, ${dark.s}%, ${dark.l}%)`);
  root.style.setProperty("--accent", `hsl(${acc.h}, ${acc.s}%, ${acc.l}%)`);
  // Sobre blanco, el velo del acento oscuro queda sucio: se usa el tono vivo.
  const [dim, glow] = isLight(ctrl.appearance) ? [0.3, 0.5] : [0.16, 0.34];
  root.style.setProperty("--accent-dim", `hsla(${dark.h}, ${dark.s}%, ${dark.l}%, ${dim})`);
  root.style.setProperty("--accent-glow", `hsla(${dark.h}, ${dark.s}%, ${dark.l}%, ${glow})`);
  root.style.setProperty("--orb-1", `hsl(${pal.h1}, ${pal.s1}%, ${pal.l1}%)`);
  root.style.setProperty("--orb-2", `hsl(${pal.h2}, ${pal.s2}%, ${pal.l2}%)`);
  root.style.setProperty("--orb-3", `hsl(${pal.h3}, ${pal.s3}%, ${pal.l3}%)`);

}

// Controlador singleton del fondo interactivo y reactivo al audio
const ctrl = {
  canvas: null,
  ctx: null,
  audioEl: null,
  audioCtx: null,
  analyser: null,
  freqData: null,
  user: "guest",
  appearance: getAppearance("guest"),
  taste: detectTasteProfile({ user: "guest" }),
  trackPalette: null,
  currentPal: { ...THEME_PRESETS[0] },
  targetPal: { ...THEME_PRESETS[0] },
  lastTrackKey: "",
  playing: false,
  rafId: 0,
  width: 0,
  height: 0,
  dpr: 1,
  pointerX: 0.5,
  pointerY: 0.45,
  smoothX: 0.5,
  smoothY: 0.45,
  bass: 0,
  mids: 0,
  reducedMotion: false,
  boundEvents: false,
  imgWrap: null,
  imgLayers: [],
  imgActive: 0,
  imgToken: 0,
  shownUrl: "",
  scene: "orbes",
  trackMood: null,
  coverBig: "",
  lastArtist: "",
  photos: [],
  photoIdx: 0,
  photoTimer: 0,
  particles: [],
};

const visualCache = new Map();

function lerp(a, b, t) {
  return a + (b - a) * t;
}

function lerpHue(a, b, t) {
  const diff = ((((b - a) % 360) + 540) % 360) - 180;
  return ((a + diff * t) % 360 + 360) % 360;
}

function resolveTargetPalette() {
  if (ctrl.appearance.preset !== "auto") {
    return { ...presetById(ctrl.appearance.preset) };
  }
  const pal = ctrl.trackPalette
    ? { ...ctrl.trackPalette }
    : { ...(ctrl.taste?.palette || THEME_PRESETS[0]) };
  const mood = ctrl.trackMood || ctrl.taste?.mood;
  if (mood?.speed) pal.waveSpeed = mood.speed;
  return pal;
}

function currentMood() {
  return ctrl.trackMood || ctrl.taste?.mood || null;
}

function setPhotos(data) {
  const out = [];
  const small = typeof window !== "undefined" && window.innerWidth < 800;
  for (const u of [...(data?.fotos || []), ...(data?.portadas || [])]) {
    const url = small ? String(u).replace("=w1920-h800", "=w1080-h450") : String(u);
    if (url && !out.includes(url)) out.push(url);
    if (out.length >= 10) break;
  }
  ctrl.photos = out;
  ctrl.photoIdx = 0;
}

// app.js inyecta conAuth de api.js: /api/visual exige auth de sesión.
let withAuth = (path) => path;
export function setApiAuth(fn) {
  if (typeof fn === "function") withAuth = fn;
}

export function plainSkin(skin) {
  return skin === "amoled" || skin === "minimal";
}

function backgroundOff() {
  const { eco, bgMode } = ctrl.appearance;
  return eco || bgMode === "off" || plainSkin(ctrl.activeSkin);
}

function loadArtistPhotos(artist) {
  if (backgroundOff()) return;
  const setting = ctrl.appearance.scene;
  if (!artist || (setting !== "auto" && setting !== "artista")) return;
  const key = artist.toLowerCase();
  const cached = visualCache.get(key);
  if (cached) {
    setPhotos(cached);
    applyScene();
    return;
  }
  fetch(withAuth("/api/visual?artista=" + encodeURIComponent(artist)), { headers: { "X-MusiKita": "web" } })
    .then((r) => (r.ok ? r.json() : null))
    .then((data) => {
      if (!data) return;
      visualCache.set(key, data);
      if (visualCache.size > 100) visualCache.delete(visualCache.keys().next().value);
      if (ctrl.lastArtist !== artist) return;
      setPhotos(data);
      applyScene();
    })
    .catch(() => {});
}

function showImage(url) {
  if (!url || !ctrl.imgLayers.length || url === ctrl.shownUrl) return;
  const token = ++ctrl.imgToken;
  const img = new Image();
  img.src = url;
  const done = () => {
    if (token !== ctrl.imgToken) return;
    const next = 1 - ctrl.imgActive;
    const layerNext = ctrl.imgLayers[next];
    const layerOld = ctrl.imgLayers[ctrl.imgActive];
    layerNext.style.backgroundImage = "url(" + JSON.stringify(url) + ")";
    layerNext.classList.remove("kb-a", "kb-b");
    layerNext.classList.add(next === 0 ? "kb-a" : "kb-b", "show");
    layerOld?.classList.remove("show");
    ctrl.imgActive = next;
    ctrl.shownUrl = url;
    window.dispatchEvent(
      new CustomEvent("musiquita:ambient-image", { detail: { url, scene: ctrl.scene } })
    );
  };
  (img.decode ? img.decode() : Promise.resolve()).then(done).catch(() => {});
}

function stopSlideshow() {
  if (ctrl.photoTimer) {
    clearInterval(ctrl.photoTimer);
    ctrl.photoTimer = 0;
  }
}

function startSlideshow() {
  stopSlideshow();
  const every = ctrl.appearance.bgMode === "soft" ? 22000 : 14000;
  ctrl.photoTimer = setInterval(() => {
    if (!ctrl.playing || document.hidden || ctrl.scene !== "artista" || ctrl.photos.length < 2) return;
    ctrl.photoIdx = (ctrl.photoIdx + 1) % ctrl.photos.length;
    showImage(ctrl.photos[ctrl.photoIdx]);
  }, every);
}

let skinTimer;
function updateSkin() {
  clearTimeout(skinTimer);
  const app = ctrl.appearance;
  ctrl.activeSkin = scheduledSkin(app);
  applyMode(app);
  applySkin(ctrl.activeSkin);
  if (!app.night) return;
  const next = new Date();
  next.setHours(next.getHours()+1,0,0,0);
  skinTimer = setTimeout(refreshSchedule, Math.max(1000,next.getTime()-Date.now()+100));
}
function refreshSchedule() {
  const before = ctrl.activeSkin;
  updateSkin();
  if (before === ctrl.activeSkin) return;
  stopLoop();
  if (!ctrl.photos.length && ctrl.lastArtist) loadArtistPhotos(ctrl.lastArtist);
  applyScene();
  startLoop();
}

function applyScene() {
  const scene = pickScene({
    setting: ctrl.appearance.scene,
    mood: currentMood(),
    hasPhotos: ctrl.photos.length > 0,
  });
  ctrl.scene = scene;
  const wrap = ctrl.imgWrap;
  const off = backgroundOff();
  if (wrap) {
    wrap.classList.remove("scene-artista", "scene-portada", "is-soft");
    if (!off && scene === "artista") wrap.classList.add("scene-artista");
    if (!off && scene === "portada") wrap.classList.add("scene-portada");
    if (ctrl.appearance.bgMode === "soft") wrap.classList.add("is-soft");
  }
  if (!off && scene === "artista") {
    startSlideshow();
    showImage(ctrl.photos[ctrl.photoIdx] || ctrl.photos[0]);
  } else {
    stopSlideshow();
    if (!off && scene === "portada") showImage(ctrl.coverBig);
    else ctrl.imgToken++;
  }
  if (scene === "particulas") initParticles();
  drawFrame(performance.now() * 0.001, true);
}

function initParticles() {
  const n = ctrl.width < 700 ? 30 : 60;
  ctrl.particles = Array.from({ length: n }, () => ({
    x: Math.random() * (ctrl.width || 1),
    y: Math.random() * (ctrl.height || 1),
    r: 1.5 + Math.random() * 3.5,
    vy: 0.15 + Math.random() * 0.35,
    ph: Math.random() * 6.28,
    c: Math.floor(Math.random() * 3),
  }));
}

function drawParticles(ctx, p, tt, staticOnly, w, h) {
  if (!ctrl.particles.length) initParticles();
  const hues = [p.h1, p.h2, p.h3];
  for (const q of ctrl.particles) {
    if (!staticOnly) {
      q.y -= q.vy * (1 + ctrl.bass * 3);
      if (q.y < -10) {
        q.y = h + 10;
        q.x = Math.random() * w;
      }
    }
    const x = q.x + Math.sin(tt * 0.8 + q.ph) * 12;
    const r = q.r * (1 + ctrl.bass * 1.2);
    ctx.beginPath();
    ctx.arc(x, q.y, r, 0, Math.PI * 2);
    ctx.fillStyle = `hsla(${hues[q.c].toFixed(1)}, 72%, 68%, ${(0.16 + Math.min(0.19, ctrl.bass * 0.3)).toFixed(3)})`;
    ctx.fill();
  }
}

function drawSpectrum(ctx, p, tt, w, h) {
  const bars = 48;
  const bw = w / bars;
  const live = ctrl.playing && ctrl.analyser && ctrl.freqData && ctrl.appearance.audioReactive;
  for (let i = 0; i < bars; i++) {
    const d = Math.abs(i - (bars - 1) / 2) / ((bars - 1) / 2);
    let v;
    if (live) {
      v = ctrl.freqData[Math.min(ctrl.freqData.length - 1, Math.floor(d * ctrl.freqData.length * 0.6))] / 255;
    } else {
      v = 0.3 + 0.25 * Math.sin(tt * 3 + i * 0.5) * (1 - d * 0.5);
    }
    const bh = Math.max(2, v * h * 0.22);
    const hue = d < 0.5 ? p.h1 : p.h2;
    ctx.fillStyle = `hsla(${hue.toFixed(1)}, 72%, 62%, ${(0.1 + v * 0.12).toFixed(3)})`;
    ctx.fillRect(i * bw + 1, h - bh, Math.max(1, bw - 2), bh);
  }
}

function refreshTargetPalette() {
  ctrl.targetPal = resolveTargetPalette();
  applyPalette(ctrl.targetPal);
  if (ctrl.appearance.bgMode !== "interactive" || ctrl.reducedMotion) {
    ctrl.currentPal = { ...ctrl.targetPal };
    drawFrame(performance.now() * 0.001, true);
  }
}

function ensureAudioAnalyser() {
  if (backgroundOff() || !ctrl.audioEl || !ctrl.appearance.audioReactive) return;
  const src = ctrl.audioEl.currentSrc || ctrl.audioEl.src || "";
  try {
    if (src && new URL(src, location.origin).origin !== location.origin) return;
    if (!ctrl.audioCtx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      ctrl.audioCtx = new AC();
      const source = ctrl.audioCtx.createMediaElementSource(ctrl.audioEl);
      ctrl.analyser = ctrl.audioCtx.createAnalyser();
      ctrl.analyser.fftSize = 128;
      ctrl.analyser.smoothingTimeConstant = 0.82;
      source.connect(ctrl.analyser);
      ctrl.analyser.connect(ctrl.audioCtx.destination);
      ctrl.freqData = new Uint8Array(ctrl.analyser.frequencyBinCount);
    }
    if (ctrl.audioCtx.state === "suspended") {
      ctrl.audioCtx.resume().catch(() => {});
    }
  } catch { /* fallback sin analizador */ }
}

function sampleAudioEnergy() {
  if (!ctrl.playing || !ctrl.analyser || !ctrl.freqData || !ctrl.appearance.audioReactive) {
    ctrl.bass = lerp(ctrl.bass, 0, 0.08);
    ctrl.mids = lerp(ctrl.mids, 0, 0.08);
    return;
  }
  ctrl.analyser.getByteFrequencyData(ctrl.freqData);
  let bSum = 0;
  for (let i = 0; i < 6; i++) bSum += ctrl.freqData[i];
  let mSum = 0;
  for (let i = 6; i < 22; i++) mSum += ctrl.freqData[i];
  const rawBass = bSum / (6 * 255);
  const rawMids = mSum / (16 * 255);
  ctrl.bass = lerp(ctrl.bass, rawBass, 0.22);
  ctrl.mids = lerp(ctrl.mids, rawMids, 0.22);
}

function drawFrame(t, staticOnly = false) {
  const ctx = ctrl.ctx;
  if (!ctx || !ctrl.width || !ctrl.height) return;
  const w = ctrl.width;
  const h = ctrl.height;

  ctx.clearRect(0, 0, w, h);
  if (backgroundOff()) return;

  if (!staticOnly) {
    ctrl.smoothX = lerp(ctrl.smoothX, ctrl.pointerX, 0.05);
    ctrl.smoothY = lerp(ctrl.smoothY, ctrl.pointerY, 0.05);
    const p = ctrl.currentPal;
    const tg = ctrl.targetPal;
    p.h1 = lerpHue(p.h1, tg.h1, 0.04);
    p.h2 = lerpHue(p.h2, tg.h2, 0.04);
    p.h3 = lerpHue(p.h3, tg.h3, 0.04);
    p.s1 = lerp(p.s1, tg.s1, 0.04);
    p.l1 = lerp(p.l1, tg.l1, 0.04);
    p.s2 = lerp(p.s2, tg.s2, 0.04);
    p.l2 = lerp(p.l2, tg.l2, 0.04);
    p.s3 = lerp(p.s3, tg.s3, 0.04);
    p.l3 = lerp(p.l3, tg.l3, 0.04);
    p.waveSpeed = lerp(p.waveSpeed || 1, tg.waveSpeed || 1, 0.04);
    sampleAudioEnergy();
  }

  const p = ctrl.currentPal;
  const speed = p.waveSpeed || 1;
  const tt = staticOnly ? 1.2 : t * 0.25 * speed;
  const px = (ctrl.smoothX - 0.5) * 90;
  const py = (ctrl.smoothY - 0.5) * 70;
  const pulse = 1 + ctrl.bass * 0.24;
  const sceneMul =
    ctrl.scene === "artista" || ctrl.scene === "portada"
      ? 0.45
      : ctrl.scene === "particulas" || ctrl.scene === "espectro"
        ? 0.7
        : 1;
  const softMul = (ctrl.appearance.bgMode === "soft" ? 0.65 : 1) * sceneMul;

  const orbs = [
    {
      x: w * 0.22 + Math.sin(tt * 0.9) * w * 0.07 + px * 0.7,
      y: h * 0.25 + Math.cos(tt * 0.7) * h * 0.08 + py * 0.7,
      r: Math.max(w, h) * 0.44 * pulse,
      color: `hsla(${p.h1.toFixed(1)}, ${p.s1.toFixed(0)}%, ${p.l1.toFixed(0)}%, ${(0.22 * softMul).toFixed(3)})`,
    },
    {
      x: w * 0.78 + Math.cos(tt * 0.65) * w * 0.08 - px * 0.5,
      y: h * 0.34 + Math.sin(tt * 0.85) * h * 0.08 - py * 0.4,
      r: Math.max(w, h) * 0.4 * (1 + ctrl.mids * 0.18),
      color: `hsla(${p.h2.toFixed(1)}, ${p.s2.toFixed(0)}%, ${p.l2.toFixed(0)}%, ${(0.18 * softMul).toFixed(3)})`,
    },
    {
      x: w * 0.52 + Math.sin(tt * 0.5 + 1.4) * w * 0.1 + px * 0.35,
      y: h * 0.82 + Math.cos(tt * 0.6 + 0.8) * h * 0.07 + py * 0.35,
      r: Math.max(w, h) * 0.42,
      color: `hsla(${p.h3.toFixed(1)}, ${p.s3.toFixed(0)}%, ${p.l3.toFixed(0)}%, ${(0.15 * softMul).toFixed(3)})`,
    },
  ];

  const light = isLight(ctrl.appearance);
  for (const orb of orbs) {
    const grad = ctx.createRadialGradient(orb.x, orb.y, 0, orb.x, orb.y, orb.r);
    grad.addColorStop(0, orb.color);
    grad.addColorStop(1, light ? orb.color.replace(/[\d.]+\)$/, "0)") : "rgba(8, 10, 16, 0)");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, w, h);
  }

  if (ctrl.scene === "particulas") drawParticles(ctx, p, tt, staticOnly, w, h);
  if (ctrl.scene === "espectro") drawSpectrum(ctx, p, tt, w, h);

  if (ctrl.appearance.bgMode === "interactive") {
    const waveCount = 3;
    for (let wi = 0; wi < waveCount; wi++) {
      const baseY = h * (0.64 + wi * 0.08);
      const amp = (14 + wi * 6) * (1 + ctrl.bass * 1.4 + ctrl.mids * 0.7);
      const hue = wi === 0 ? p.h1 : wi === 1 ? p.h2 : p.h3;
      ctx.beginPath();
      const step = Math.max(24, Math.floor(w / 28));
      for (let x = 0; x <= w + step; x += step) {
        const nx = x / Math.max(1, w);
        const y =
          baseY +
          Math.sin(nx * 4.5 + tt * (1.4 + wi * 0.35) + wi * 1.7) * amp +
          Math.cos(nx * 8.2 - tt * 0.9 + (ctrl.smoothX - 0.5) * 2) * (amp * 0.35);
        if (x === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.strokeStyle = `hsla(${hue.toFixed(1)}, 74%, 64%, ${(0.085 - wi * 0.015).toFixed(3)})`;
      ctx.lineWidth = 1.6;
      ctx.stroke();
    }
  }
}

// Rendimiento (2026-12-16): el fondo solo se anima mientras suena música, a 30 fps como
// mucho y con el canvas a media resolución (son degradados difusos). Antes iba a 60 fps
// incluso en pausa y se comía ~40 % de CPU; Firefox además recalculaba los backdrop-filter.
const FPS_MAX = 30;
const ESCALA_CANVAS = 0.5;

function debeAnimar() {
  return !backgroundOff() && !ctrl.reducedMotion && ctrl.appearance.bgMode === "interactive" && !document.hidden && ctrl.playing;
}

function startLoop() {
  if (ctrl.rafId || !ctrl.canvas) return;
  if (!debeAnimar()) {
    document.body?.classList.remove("bg-animado");
    drawFrame(performance.now() * 0.001, true);
    return;
  }
  document.body?.classList.add("bg-animado");
  let ultimo = 0;
  const tick = (now) => {
    ctrl.rafId = 0;
    if (!debeAnimar()) {
      document.body?.classList.remove("bg-animado");
      return;
    }
    if (now - ultimo >= 1000 / FPS_MAX - 2) {
      ultimo = now;
      drawFrame(now * 0.001, false);
    }
    ctrl.rafId = requestAnimationFrame(tick);
  };
  ctrl.rafId = requestAnimationFrame(tick);
}

function stopLoop() {
  if (ctrl.rafId) {
    cancelAnimationFrame(ctrl.rafId);
    ctrl.rafId = 0;
  }
  document.body?.classList.remove("bg-animado");
}

function resizeCanvas() {
  if (!ctrl.canvas) return;
  ctrl.dpr = Math.min(window.devicePixelRatio || 1, 1.5) * ESCALA_CANVAS;
  ctrl.width = window.innerWidth;
  ctrl.height = window.innerHeight;
  ctrl.canvas.width = Math.floor(ctrl.width * ctrl.dpr);
  ctrl.canvas.height = Math.floor(ctrl.height * ctrl.dpr);
  if (ctrl.ctx) ctrl.ctx.setTransform(ctrl.dpr, 0, 0, ctrl.dpr, 0, 0);
  if (ctrl.scene === "particulas") initParticles();
  drawFrame(performance.now() * 0.001, true);
}

export const atmosphere = {
  init(canvasEl, audioEl) {
    ctrl.canvas = canvasEl;
    ctrl.ctx = canvasEl ? canvasEl.getContext("2d") : null;
    ctrl.audioEl = audioEl;
    ctrl.imgWrap = document.getElementById("ambient-images");
    ctrl.imgLayers = ctrl.imgWrap ? Array.from(ctrl.imgWrap.querySelectorAll(".amb-layer")) : [];
    const mq = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    ctrl.reducedMotion = Boolean(mq?.matches);
    mq?.addEventListener?.("change", (e) => {
      ctrl.reducedMotion = e.matches;
      stopLoop();
      startLoop();
    });

    if (!ctrl.boundEvents) {
      ctrl.boundEvents = true;
      wantsLight?.addEventListener?.("change", () => {
        if (ctrl.appearance.mode !== "system") return;
        updateSkin();
        refreshTargetPalette();
      });
      window.addEventListener("resize", resizeCanvas, { passive: true });
      window.addEventListener(
        "pointermove",
        (e) => {
          if (!ctrl.width || !ctrl.height) return;
          ctrl.pointerX = e.clientX / ctrl.width;
          ctrl.pointerY = e.clientY / ctrl.height;
        },
        { passive: true }
      );
      document.addEventListener("visibilitychange", () => {
        if (document.hidden) stopLoop();
        else { refreshSchedule(); startLoop(); }
      });
      audioEl?.addEventListener("play", ensureAudioAnalyser, { passive: true });
    }

    resizeCanvas();
    refreshTargetPalette();
    applyScene();
    startLoop();
  },

  setUser(user) {
    ctrl.user = user || "guest";
    ctrl.appearance = getAppearance(ctrl.user);
    updateSkin();
    ctrl.trackPalette = null;
    ctrl.lastTrackKey = "";
    ctrl.taste = detectTasteProfile({ user: ctrl.user });
    ctrl.trackMood = null;
    ctrl.photos = [];
    ctrl.lastArtist = "";
    refreshTargetPalette();
    applyScene();
    stopLoop();
    startLoop();
  },

  applyUserTaste({ albums = [], starredSongs = [] } = {}) {
    ctrl.taste = detectTasteProfile({ user: ctrl.user, albums, starredSongs });
    refreshTargetPalette();
    applyScene();
    return ctrl.taste;
  },

  async onTrackChange(track, coverSrc = "", bigCoverSrc = "") {
    const key = track?.id || "";
    if (!key) {
      ctrl.lastTrackKey = "";
      ctrl.trackPalette = null;
      ctrl.trackMood = null;
      ctrl.coverBig = "";
      refreshTargetPalette();
      applyScene();
      return;
    }
    if (key === ctrl.lastTrackKey) return;
    ctrl.lastTrackKey = key;
    ctrl.trackMood = moodForGenre(track.genre);
    ctrl.coverBig = bigCoverSrc || coverSrc || "";
    const artist = String(track.artist || "").trim();
    if (artist !== ctrl.lastArtist) {
      ctrl.lastArtist = artist;
      ctrl.photos = [];
      ctrl.photoIdx = 0;
      loadArtistPhotos(artist);
    }
    refreshTargetPalette();
    applyScene();
    if (ctrl.appearance.eco || !coverSrc || ctrl.appearance.preset !== "auto") return;
    const pal = await extractColorsFromCover(coverSrc);
    if (ctrl.lastTrackKey !== key) return;
    ctrl.trackPalette = pal;
    refreshTargetPalette();
  },

  setPlaying(isPlaying) {
    const antes = ctrl.playing;
    ctrl.playing = Boolean(isPlaying);
    if (ctrl.playing) ensureAudioAnalyser();
    if (antes !== ctrl.playing) {
      stopLoop();
      startLoop();
    }
  },

  setAppearance(patch) {
    ctrl.appearance = saveAppearance(ctrl.user, patch);
    updateSkin();
    refreshTargetPalette();
    if (!ctrl.photos.length && ctrl.lastArtist) loadArtistPhotos(ctrl.lastArtist);
    applyScene();
    stopLoop();
    startLoop();
    return ctrl.appearance;
  },

  getScene() {
    return ctrl.scene;
  },

  getAppearance() {
    return { ...ctrl.appearance };
  },

  getTasteSummary() {
    return ctrl.taste;
  },
};
