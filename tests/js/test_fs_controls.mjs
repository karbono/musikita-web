import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, writeFileSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const staticDir = join(here, "..", "..", "static");

function makeEl(tag = "div") {
  const listeners = new Map();
  const classes = new Set();
  const attrs = new Map();
  let html = "";
  let htmlWrites = 0;
  let text = "";
  const el = {
    tagName: tag.toUpperCase(),
    children: [],
    parentElement: null,
    nextSibling: null,
    value: "0",
    muted: false,
    volume: 1,
    paused: true,
    duration: 180,
    currentTime: 10,
    readyState: 4,
    src: "",
    style: { setProperty() {} },
    dataset: {},
    classList: {
      add: (...cs) => cs.forEach((c) => classes.add(c)),
      remove: (...cs) => cs.forEach((c) => classes.delete(c)),
      toggle: (c, force) => {
        const on = force === undefined ? !classes.has(c) : Boolean(force);
        if (on) classes.add(c); else classes.delete(c);
        return on;
      },
      contains: (c) => classes.has(c),
    },
    setAttribute: (k, v) => attrs.set(k, String(v)),
    getAttribute: (k) => (attrs.has(k) ? attrs.get(k) : null),
    removeAttribute: (k) => attrs.delete(k),
    addEventListener: (ev, fn) => {
      if (!listeners.has(ev)) listeners.set(ev, []);
      listeners.get(ev).push(fn);
    },
    dispatchEvent: (ev) => {
      const fns = listeners.get(ev.type) || [];
      for (const fn of fns) fn(ev);
    },
    emit: (type, extra = {}) => {
      const ev = { type, target: el, preventDefault() {}, stopPropagation() {}, ...extra };
      el.dispatchEvent(ev);
    },
    append: (...nodes) => {
      for (const n of nodes) {
        if (!n) continue;
        n.parentElement = el;
        el.children.push(n);
      }
    },
    insertBefore: (node, ref) => {
      if (!node) return;
      node.parentElement = el;
      const i = ref ? el.children.indexOf(ref) : -1;
      if (i >= 0) el.children.splice(i, 0, node);
      else el.children.push(node);
    },
    contains: (node) => node === el || el.children.some((c) => c.contains?.(node)),
    querySelector: () => null,
    querySelectorAll: () => [],
    closest: () => null,
    pause() { el.paused = true; },
    play() { el.paused = false; return Promise.resolve(); },
    canPlayType: () => "probably",
    load() {},
    blur() {},
    get innerHTML() { return html; },
    set innerHTML(v) { html = String(v); htmlWrites++; },
    get _htmlWrites() { return htmlWrites; },
    get textContent() { return text; },
    set textContent(v) { text = String(v); },
  };
  return el;
}

test("togglePlay real: si audio.play() rechaza, state.playing vuelve a false y notifica", async () => {
  const dir = mkdtempSync(join(tmpdir(), "mk-toggle-"));
  const audio = makeEl("audio");
  audio.paused = true;
  audio.play = () => Promise.reject(new Error("autoplay blocked"));
  const prevDoc = Object.getOwnPropertyDescriptor(globalThis, "document");
  const prevLS = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  globalThis.document = {
    getElementById: (id) => (id === "audio-main" ? audio : null),
  };
  globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
  try {
    writeFileSync(join(dir, "package.json"), '{"type":"module"}');
    writeFileSync(join(dir, "api.js"), "export const sub={};export const ytm={};export const streamUrl=()=>'';export const coverUrl=()=>'';");
    writeFileSync(join(dir, "player.mjs"), readFileSync(join(staticDir, "player.js"), "utf8"));
    const player = await import(pathToFileURL(join(dir, "player.mjs")).href);
    player.state.queue = [{ id: "s1", title: "Uno", artist: "A", duration: 180 }];
    player.state.index = 0;
    player.state.playing = false;

    const states = [];
    const off = player.subscribe((st) => states.push(st.playing));
    player.togglePlay();
    await new Promise((r) => setTimeout(r, 15));
    off();

    assert.equal(player.state.playing, false, "state.playing debe volver a false tras el rechazo de play()");
    assert.deepEqual(states, [true, false], "debe notificar primero true y luego revertir a false");
  } finally {
    if (prevDoc) Object.defineProperty(globalThis, "document", prevDoc); else delete globalThis.document;
    if (prevLS) Object.defineProperty(globalThis, "localStorage", prevLS); else delete globalThis.localStorage;
    rmSync(dir, { recursive: true, force: true });
  }
});

test("videoclip HUD real: no reescribe innerHTML en timeupdate ni focusin (evita perder el primer clic)", async () => {
  const dir = mkdtempSync(join(tmpdir(), "mk-fs-hud-"));
  const els = new Map();
  const get = (id, tag = "div") => {
    if (!els.has(id)) els.set(id, makeEl(tag));
    return els.get(id);
  };
  const audio = get("audio-main", "audio");
  const view = get("now-playing-view");
  const cover = get("np-cover", "img");
  const wrap = get("np-video-wrap");
  const video = get("np-video", "video");
  const finishBar = get("finish-bar");
  const body = makeEl("body");
  body.append(finishBar);

  const docListeners = new Map();
  const prevDoc = Object.getOwnPropertyDescriptor(globalThis, "document");
  const prevLS = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  const prevSetInterval = Object.getOwnPropertyDescriptor(globalThis, "setInterval");
  const prevClearInterval = Object.getOwnPropertyDescriptor(globalThis, "clearInterval");
  globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
  const prevNav = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  Object.defineProperty(globalThis, "navigator", {
    value: { userAgent: "Chrome/130", connection: null, mediaCapabilities: null },
    configurable: true,
  });
  globalThis.document = {
    hidden: false,
    activeElement: null,
    fullscreenElement: null,
    getElementById: (id) => (["audio-main", "now-playing-view", "np-cover", "np-video-wrap", "np-video", "finish-bar"].includes(id) ? get(id) : null),
    querySelectorAll: () => [],
    createElement: (tag) => makeEl(tag),
    addEventListener: (ev, fn) => {
      if (!docListeners.has(ev)) docListeners.set(ev, []);
      docListeners.get(ev).push(fn);
    },
    exitFullscreen: () => Promise.resolve(),
  };
  globalThis.setInterval = () => 1;
  globalThis.clearInterval = () => {};

  const subs = new Set();
  const fakePlayer = {
    state: { queue: [{ id: "t1", title: "Tema 1", artist: "Artista", duration: 180 }], index: 0, playing: true, settings: { volume: 0.8 } },
    formatTime: (s) => `0:${String(Math.floor(s)).padStart(2, "0")}`,
    syncSliderValue() {},
    previewSeekFraction() {},
    seekFraction() {},
    setVolume() {},
    toggleMute() {},
    toggleLikeCurrent() {},
    dislikeCurrent() {},
    prevTrack() {},
    nextTrack() {},
    togglePlay() { fakePlayer.state.playing = !fakePlayer.state.playing; subs.forEach((f) => f(fakePlayer.state)); },
    getTrackGusto: () => "nada",
    refresh() {},
    subscribe: (fn) => { subs.add(fn); return () => subs.delete(fn); },
  };
  globalThis.__fakePlayer = fakePlayer;

  try {
    writeFileSync(join(dir, "package.json"), '{"type":"module"}');
    writeFileSync(join(dir, "api.js"), "export const apiJson=async()=>({});export const conAuth=(p)=>p;export const coverUrl=()=>'/c.jpg';export const ytm={letra:async()=>({})};");
    writeFileSync(join(dir, "player.js"), "export const state=globalThis.__fakePlayer.state;export const formatTime=globalThis.__fakePlayer.formatTime;export const syncSliderValue=globalThis.__fakePlayer.syncSliderValue;export const previewSeekFraction=globalThis.__fakePlayer.previewSeekFraction;export const seekFraction=globalThis.__fakePlayer.seekFraction;export const setVolume=globalThis.__fakePlayer.setVolume;export const toggleMute=globalThis.__fakePlayer.toggleMute;export const toggleLikeCurrent=globalThis.__fakePlayer.toggleLikeCurrent;export const dislikeCurrent=globalThis.__fakePlayer.dislikeCurrent;export const prevTrack=globalThis.__fakePlayer.prevTrack;export const nextTrack=globalThis.__fakePlayer.nextTrack;export const togglePlay=globalThis.__fakePlayer.togglePlay;export const getTrackGusto=globalThis.__fakePlayer.getTrackGusto;export const refresh=globalThis.__fakePlayer.refresh;export const subscribe=globalThis.__fakePlayer.subscribe;");
    writeFileSync(join(dir, "videoclip.mjs"), readFileSync(join(staticDir, "videoclip.js"), "utf8"));
    const { initVideoclip } = await import(pathToFileURL(join(dir, "videoclip.mjs")).href);
    initVideoclip();

    // Entrar en pantalla completa
    globalThis.document.fullscreenElement = wrap;
    for (const fn of docListeners.get("fullscreenchange") || []) fn();

    // Localizar fsBar y fsPlayBtn
    const fsBar = wrap.children.find((c) => c.getAttribute("aria-label")?.includes("Controles de reproducción"));
    assert.ok(fsBar, "Debe crearse fsBar al entrar en pantalla completa");
    assert.equal(finishBar.parentElement, wrap, "finish-bar debe acoplarse dentro de wrap en pantalla completa");
    const descend = (el, acc = []) => {
      acc.push(el);
      for (const c of el.children || []) descend(c, acc);
      return acc;
    };
    const fsPlayBtn = descend(fsBar).find((el) => el.getAttribute("aria-label") === "Pausar");
    assert.ok(fsPlayBtn, "Debe existir el botón de pausa en la barra");

    const writesAfterOpen = fsPlayBtn._htmlWrites;
    // Simular focusin + 10 timeupdate sin cambio de estado
    fsBar.emit("focusin");
    for (let i = 0; i < 10; i++) audio.emit("timeupdate");
    assert.equal(fsPlayBtn._htmlWrites, writesAfterOpen, "fsPlayBtn.innerHTML NO debe reescribirse si playing no cambió");

    // Primer clic debe alternar play/pause y actualizar el SVG exactamente 1 vez
    fsPlayBtn.emit("click");
    assert.equal(fakePlayer.state.playing, false);
    assert.equal(fsPlayBtn._htmlWrites, writesAfterOpen + 1, "Debe actualizar SVG exactamente 1 vez al pausar");

    // Clic en el vídeo (no en la barra) alterna pausa y el HUD sigue el estado.
    const timers = [];
    const prevTO = globalThis.setTimeout;
    const prevCT = globalThis.clearTimeout;
    globalThis.setTimeout = (fn, ms) => { timers.push({ fn, ms }); return timers.length; };
    globalThis.clearTimeout = () => {};
    const videoTarget = { closest: () => null };
    const controlTarget = { closest: () => ({}) };
    try {
      // Con vídeo ya en pantalla el HUD sí se auto-oculta. En la carátula de espera, no.
      wrap.classList.remove("np-video-waiting");
      wrap.emit("click", { target: videoTarget, button: 0 });
      assert.equal(fakePlayer.state.playing, true, "un clic en el vídeo reanuda");
      assert.ok(wrap.classList.contains("np-fs-hud-open"), "al reanudar el HUD se muestra");
      const hide = timers.filter((t) => t.ms === 3000).at(-1);
      assert.ok(hide, "al reanudar se programa el auto-ocultado");
      hide.fn();
      assert.equal(wrap.classList.contains("np-fs-hud-open"), false, "el HUD se oculta solo si sigue sonando");

      wrap.emit("click", { target: controlTarget, button: 0 });
      assert.equal(fakePlayer.state.playing, true, "un clic en un control no alterna");
      wrap.emit("click", { target: videoTarget, button: 2 });
      assert.equal(fakePlayer.state.playing, true, "el botón secundario no alterna");

      const antes = timers.length;
      wrap.emit("click", { target: videoTarget, button: 0 });
      assert.equal(fakePlayer.state.playing, false, "otro clic en el vídeo pausa");
      assert.ok(wrap.classList.contains("np-fs-hud-open"), "al pausar el HUD se queda visible");
      assert.equal(timers.length, antes, "al pausar no se programa el auto-ocultado");

      wrap.emit("click", { target: videoTarget, button: 0 });
      assert.equal(fakePlayer.state.playing, true, "el clic de ratón reanuda para probar el toque");
      timers.filter((t) => t.ms === 3000).at(-1).fn();
      assert.equal(wrap.classList.contains("np-fs-hud-open"), false);
      wrap.emit("pointerdown", { pointerType: "touch", target: videoTarget });
      wrap.emit("click", { target: videoTarget, button: 0 });
      assert.equal(fakePlayer.state.playing, true, "el primer toque con el HUD oculto no pausa");
      assert.ok(wrap.classList.contains("np-fs-hud-open"), "ese toque abre el HUD");
      wrap.emit("pointerdown", { pointerType: "touch", target: videoTarget });
      wrap.emit("click", { target: videoTarget, button: 0 });
      assert.equal(fakePlayer.state.playing, false, "con el HUD visible el toque en el vídeo pausa");
    } finally {
      globalThis.setTimeout = prevTO;
      globalThis.clearTimeout = prevCT;
    }

    // Con el menú de ajustes abierto, un clic en el vídeo solo lo cierra.
    const opts = descend(wrap).find((el) => el.getAttribute("aria-label") === "Ajustes de vídeo");
    assert.ok(opts, "Debe existir el botón de ajustes");
    opts.emit("click");
    assert.equal(opts.getAttribute("aria-expanded"), "true");
    const sonaba = fakePlayer.state.playing;
    wrap.emit("click", { target: { closest: () => null }, button: 0 });
    assert.equal(opts.getAttribute("aria-expanded"), "false", "el clic cierra el menú");
    assert.equal(wrap.classList.contains("np-fs-opts-open"), false);
    assert.equal(fakePlayer.state.playing, sonaba, "y no pausa");
    wrap.emit("click", { target: { closest: () => null }, button: 0, detail: 2 });
    assert.equal(fakePlayer.state.playing, sonaba, "tampoco el segundo clic de un doble clic");

    // Salir de fullscreen restaura finish-bar a su padre original
    globalThis.document.fullscreenElement = null;
    for (const fn of docListeners.get("fullscreenchange") || []) fn();
    assert.equal(finishBar.parentElement, body, "finish-bar debe volver a body al salir de pantalla completa");
    const fuera = fakePlayer.state.playing;
    wrap.emit("click", { target: { closest: () => null }, button: 0 });
    assert.equal(fakePlayer.state.playing, fuera, "fuera de pantalla completa el clic no alterna");
  } finally {
    delete globalThis.__fakePlayer;
    if (prevNav) Object.defineProperty(globalThis, "navigator", prevNav); else delete globalThis.navigator;
    if (prevDoc) Object.defineProperty(globalThis, "document", prevDoc); else delete globalThis.document;
    if (prevLS) Object.defineProperty(globalThis, "localStorage", prevLS); else delete globalThis.localStorage;
    if (prevSetInterval) Object.defineProperty(globalThis, "setInterval", prevSetInterval); else delete globalThis.setInterval;
    if (prevClearInterval) Object.defineProperty(globalThis, "clearInterval", prevClearInterval); else delete globalThis.clearInterval;
    rmSync(dir, { recursive: true, force: true });
  }
});

test("view.css asegura pointer-events:none en SVG fullscreen y especificidad de finish-bar", () => {
  const css = readFileSync(join(staticDir, "view.css"), "utf8");
  assert.match(css, /\.np-fs-btn\s+svg\s*\{\s*pointer-events\s*:\s*none/);
  assert.match(css, /body\s+#np-video-wrap:fullscreen\s+\.finish-bar/);
});
