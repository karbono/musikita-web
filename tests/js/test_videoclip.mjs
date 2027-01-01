import test from "node:test";
import assert from "node:assert/strict";
import { copyFileSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

// videoclip.js importa api.js y player.js: se copian juntos (sin DOM no hacen nada al importar)
const here = dirname(fileURLToPath(import.meta.url));
const dir = mkdtempSync(join(tmpdir(), "vc-"));
writeFileSync(join(dir, "package.json"), '{"type":"module"}');
for (const f of ["videoclip.js", "api.js", "player.js"]) copyFileSync(join(here, "..", "..", "static", f), join(dir, f));
const { seguir, encarar, pierdeFotogramas, codecsPreferidos, altoParaPantalla, ordenarPorHardware, esMovil, _relojDePrueba, consultaVideoclip } = await import(pathToFileURL(join(dir, "videoclip.js")).href);

function media({ t = 0, paused = false, rate = 1, duration = 300 } = {}) {
  return {
    currentTime: t, paused, playbackRate: rate, duration,
    play() { this.paused = false; return Promise.resolve(); },
    pause() { this.paused = true; },
  };
}

test("salto grande: el vídeo se coloca en audio + desfase", () => {
  const a = media({ t: 10 }), v = media({ t: 0, paused: true });
  assert.equal(seguir(a, v, 27.5), "ok");
  assert.equal(v.currentTime, 37.5);
  assert.equal(v.paused, false);
  assert.equal(v.playbackRate, 1);
});

test("deriva pequeña: corrige con la velocidad, sin saltar", () => {
  const a = media({ t: 10 }), v = media({ t: 37.8 });
  seguir(a, v, 27.5);
  assert.equal(v.currentTime, 37.8);
  assert.ok(v.playbackRate < 1);
  const v2 = media({ t: 37.2 });
  seguir(a, v2, 27.5);
  assert.ok(v2.playbackRate > 1);
  const lejos = media({ t: 37.0 });
  seguir(a, lejos, 27.5);
  assert.ok(Math.abs(lejos.playbackRate - 1.1) < 1e-9);  // tope +10 %
  const v3 = media({ t: 37.52 });
  seguir(a, v3, 27.5);
  assert.equal(v3.playbackRate, 1);
});

test("pausa: el vídeo se para y se coloca", () => {
  const a = media({ t: 50, paused: true }), v = media({ t: 10 });
  assert.equal(seguir(a, v, 5), "ok");
  assert.equal(v.paused, true);
  assert.equal(v.currentTime, 55);
});

test("fuera del vídeo (antes del inicio o pasado el final)", () => {
  const v = media({ t: 0, duration: 200 });
  assert.equal(seguir(media({ t: 0.1 }), v, -0.5), "fuera");
  assert.equal(v.paused, true);
  assert.equal(seguir(media({ t: 199 }), media({ duration: 200 }), 5), "fuera");
});

test("respeta la velocidad del audio", () => {
  const a = media({ t: 10, rate: 1.5 }), v = media({ t: 15 });
  seguir(a, v, 5);
  assert.equal(v.playbackRate, 1.5);
});

test("códecs: AV1/VP9 primero si hay AV1, VP9, y H.264 en Safari", () => {
  const todo = () => "probably";
  assert.deepEqual(codecsPreferidos(todo, false), ["av1vp9", "vp9", "avc1"]);
  assert.deepEqual(codecsPreferidos(todo, true), ["avc1", "vp9"]);
  const sinAv1 = (t) => (t.includes("av01") ? "" : "probably");
  assert.deepEqual(codecsPreferidos(sinAv1, false), ["vp9", "avc1"]);
  const sinH264 = (t) => (t.includes("avc1") ? "" : "probably");
  assert.deepEqual(codecsPreferidos(sinH264, false), ["av1vp9", "vp9"]);
  const quiza = (t) => (t.includes("avc1") ? "maybe" : "probably");
  assert.deepEqual(codecsPreferidos(quiza, true), ["vp9", "avc1"]);
  assert.deepEqual(codecsPreferidos(() => "", false), ["avc1"]);
});

test("no salta mientras el vídeo está buscando", () => {
  const a = media({ t: 10 }), v = media({ t: 2 });
  v.seeking = true;
  seguir(a, v, 0);
  assert.equal(v.currentTime, 2);
});

test("calidad: 720 en ventana normal, 1080 a pantalla completa o en alta densidad", () => {
  assert.equal(altoParaPantalla({ pantallaCompleta: false, anchoVentana: 1366, anchoPantalla: 1366, dpr: 1 }), 720);
  assert.equal(altoParaPantalla({ pantallaCompleta: false, anchoVentana: 1440, anchoPantalla: 1440, dpr: 2 }), 1080);
  assert.equal(altoParaPantalla({ pantallaCompleta: true, anchoVentana: 1366, anchoPantalla: 1920, dpr: 1 }), 1080);
  assert.equal(altoParaPantalla({ pantallaCompleta: true, anchoVentana: 1280, anchoPantalla: 1280, dpr: 1 }), 720);
  assert.equal(altoParaPantalla({ pantallaCompleta: true, anchoVentana: 1366, anchoPantalla: 1920, dpr: 1, fluido1080: false }), 720);
});

test("red lenta: no salta sin parar; el segundo salto va adelantado", () => {
  let t = 0;
  _relojDePrueba(() => t);
  const a = media({ t: 10 }), v = media({ t: 0 });
  seguir(a, v, 0);
  assert.equal(v.currentTime, 10);           // primer salto, exacto
  v.currentTime = 10; a.currentTime = 12; v.readyState = 1;   // el vídeo no avanzó (cargando)
  t = 1000;
  seguir(a, v, 0);
  assert.equal(v.currentTime, 10);           // dentro de la espera: no vuelve a saltar
  t = 3500;
  seguir(a, v, 0);
  assert.equal(v.currentTime, 13);           // tras la espera: salta con 1 s de adelanto
  _relojDePrueba(() => performance.now());
});

test("móvil: primero el códec con decodificación por hardware", async () => {
  const info = async ({ video }) => ({ supported: true, powerEfficient: video.contentType.includes("avc1") });
  assert.deepEqual(await ordenarPorHardware(["av1vp9", "vp9", "avc1"], info), ["avc1", "av1vp9", "vp9"]);
  const todo = async () => ({ supported: true, powerEfficient: true });
  assert.deepEqual(await ordenarPorHardware(["av1vp9", "vp9", "avc1"], todo), ["av1vp9", "vp9", "avc1"]);
  const roto = async () => { throw new Error("x"); };
  assert.deepEqual(await ordenarPorHardware(["av1vp9", "avc1"], roto), ["av1vp9", "avc1"]);
  assert.ok(esMovil("Mozilla/5.0 (Android 17; Mobile; rv:162.0) Gecko/162.0 Firefox/162.0"));
  assert.ok(!esMovil("Mozilla/5.0 (X11; Linux x86_64) Firefox/162.0"));
});

test("con datos cargados o tras mover la barra, salta sin esperar", async () => {
  const { olvidarSaltos } = await import(pathToFileURL(join(dir, "videoclip.js")).href);
  let t = 0;
  _relojDePrueba(() => t);
  const a = media({ t: 10 }), v = media({ t: 0 });
  seguir(a, v, 0);
  a.currentTime = 50; t = 500;               // salto del usuario, vídeo con datos
  seguir(a, v, 0);
  assert.equal(v.currentTime, 50);
  v.readyState = 1; a.currentTime = 90; t = 800;
  olvidarSaltos(v);
  seguir(a, v, 0);
  assert.equal(v.currentTime, 90);           // sin espera ni adelanto
  _relojDePrueba(() => performance.now());
});

test("red móvil, ahorro de datos y vuelta a primer plano", async () => {
  const { readFileSync } = await import("node:fs");
  const { runInNewContext } = await import("node:vm");
  const source = readFileSync(join(dir, "videoclip.js"), "utf8")
    .replace(/^import .*$/gm, "").replace(/^export /gm, "");
  for (const [connection, alto, total] of [
    [undefined, 720, 2], [{ saveData: true }, 360, 1],
    [{ effectiveType: "2g" }, 360, 1], [{ effectiveType: "3g" }, 480, 1],
    [{ effectiveType: "4g" }, 720, 2],
  ]) {
    const calls = [];
    let tick, sub;
    const el = { ...media(), classList: { toggle() {}, contains: () => false },
      addEventListener() {}, removeAttribute() {}, load() {}, canPlayType: () => "probably", readyState: 0 };
    const document = { hidden: true, getElementById: () => el, querySelectorAll: () => [], addEventListener() {} };
    const state = { queue: [{ id: "a" }, { id: "b" }], index: 0 };
    runInNewContext(source + "\ninitVideoclip();", {
      document, performance, navigator: { userAgent: "Android", connection },
      player: { state, subscribe(fn) { sub = fn; }, refresh() { sub(state); } },
      localStorage: { getItem: () => "video" }, clearTimeout,
      setInterval(fn) { tick = fn; }, conAuth: x => x,
      async apiJson(url) { calls.push(url); return { estado: "ok", video: "abc" }; },
    });
    assert.equal(calls.length, 0);
    document.hidden = false;
    tick();
    tick();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(calls.length, total);
    assert.ok(calls.every(url => url.endsWith("alto=" + alto)));
    assert.ok(el.src.endsWith("alto=" + alto));
  }
});

test("deriva imperceptible: no toca la velocidad, pero termina la corrección empezada", () => {
  const a = media({ t: 10 }), v = media({ t: 10.05 });
  seguir(a, v, 0);
  assert.equal(v.playbackRate, 1);
  v.currentTime = 10.3;
  seguir(a, v, 0);
  assert.ok(v.playbackRate < 1);
  v.currentTime = 10.04;
  seguir(a, v, 0);
  assert.ok(v.playbackRate < 1);
  v.currentTime = 10.01;
  seguir(a, v, 0);
  assert.equal(v.playbackRate, 1);
});

test("encarar: solo da paso con datos, en su sitio y cuando llega el audio", () => {
  let t = 0;
  _relojDePrueba(() => t);
  const a = media({ t: 10 }), v = media({ t: 0, paused: true });
  v.readyState = 0;
  assert.equal(encarar(a, v, 5), false);
  assert.equal(v.currentTime, 0);
  v.readyState = 1;
  assert.equal(encarar(a, v, 5), false);
  assert.equal(v.currentTime, 16);                // 1 s por delante
  v.readyState = 4;
  assert.equal(encarar(a, v, 5), false);          // espera al audio
  a.currentTime = 10.9;
  assert.equal(encarar(a, v, 5), true);
  a.currentTime = 14; v.readyState = 1; t = 1000;
  assert.equal(encarar(a, v, 5), false);
  assert.equal(v.currentTime, 16);                // no encadena saltos mientras carga
  a.paused = true; v.readyState = 2;
  assert.equal(encarar(a, v, 5), false);
  assert.equal(v.currentTime, 19);
  assert.equal(encarar(a, v, 5), true);           // en pausa basta un fotograma
  assert.equal(encarar(media({ t: 0 }), v, -3), true);
  _relojDePrueba(() => performance.now());
});

test("arranque en pausa con deriva pequeña: no dobla la velocidad antes de empezar", () => {
  const a = media({ t: 10 }), v = media({ t: 10.14, paused: true, rate: 0.93 });
  assert.equal(seguir(a, v, 0), "ok");
  assert.equal(v.paused, false);
  assert.equal(v.playbackRate, 1);
});

test("un adelanto de YouTube pide el videoclip por yt; un id de prueba, no", () => {
  assert.deepEqual(consultaVideoclip({ id: "yt:dQw4w9WgXcQ", yt: "dQw4w9WgXcQ", title: "x" }), { clave: "yt:dQw4w9WgXcQ" });
  assert.equal(consultaVideoclip({ id: "yt:yt-new-0", yt: "yt-new-0" }), null);
  assert.deepEqual(consultaVideoclip({ id: "nav-1", title: "Conocida" }), { clave: "nav-1" });
  assert.equal(consultaVideoclip(null), null);
});

test("fotogramas perdidos: hacen falta dos medidas malas seguidas", () => {
  const q = (totalVideoFrames, droppedVideoFrames) => ({ totalVideoFrames, droppedVideoFrames });
  const m = {};
  assert.equal(pierdeFotogramas(m, undefined, 0), false);
  assert.equal(pierdeFotogramas(m, q(0, 0), 0), false);
  assert.equal(pierdeFotogramas(m, q(50, 40), 1000), false);
  assert.equal(pierdeFotogramas(m, q(100, 40), 4000), false);
  assert.equal(pierdeFotogramas(m, q(200, 41), 8000), false);     // se recupera
  assert.equal(pierdeFotogramas(m, q(300, 81), 12000), false);
  assert.equal(pierdeFotogramas(m, q(400, 121), 16000), true);
});
