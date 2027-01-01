import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, writeFileSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const mem = new Map();
globalThis.localStorage = {
  getItem: (k) => mem.get(k) ?? null,
  setItem: (k, v) => mem.set(k, String(v)),
  removeItem: (k) => mem.delete(k),
};
const m = { enviados: [], fallos: [], quitadas: [], falloFavorita: [], puestas: [], pausa: null, user: "Ana" };
globalThis.__gustos = m;
const dir = mkdtempSync(join(tmpdir(), "gustos-"));
writeFileSync(join(dir, "api.js"), `
const m = globalThis.__gustos;
export const streamUrl = (id) => id;
export const coverUrl = (id) => id;
export const getAuth = () => ({ user: m.user });
export const sub = { scrobble: async () => {}, star: async (id) => { if (m.pausa) await m.pausa; const f = m.falloFavorita.shift(); if (f) throw f; m.puestas.push(id); }, unstar: async (id) => { const f = m.falloFavorita.shift(); if (f) throw f; m.quitadas.push(id); } };
export const ytm = {
  gustos: async () => ({}),
  gusto: async (p) => { m.enviados.push(p.gusto); const f = m.fallos.shift(); if (f) throw f; },
};
`);
writeFileSync(join(dir, "package.json"), '{"type":"module"}');
const src = readFileSync(join(here, "..", "..", "static", "player.js"), "utf8");
writeFileSync(join(dir, "player.js"), src);
for (const [, mod] of src.matchAll(/from "\.\/([\w-]+\.js)"/g)) {
  if (mod !== "api.js") writeFileSync(join(dir, mod), readFileSync(join(here, "..", "..", "static", mod)));
}
const player = await import(pathToFileURL(join(dir, "player.js")).href);
test.after(() => rmSync(dir, { recursive: true, force: true }));

const pendientes = () => JSON.parse(mem.get("musikita_gustos_pendientes") || "{}");
const marcar = async () => {
  player.state.queue = [{ id: "yt:1", yt: true, artist: "A", title: "T" }];
  player.state.index = 0;
  player.state.gustosMap = {};
  await player.toggleLikeCurrent();
};
const reset = () => { mem.clear(); m.enviados = []; m.fallos = []; m.quitadas = []; m.falloFavorita = []; m.puestas = []; m.pausa = null; m.user = "Ana"; };

test("un envío correcto no deja pendientes", async () => {
  reset(); await marcar();
  assert.deepEqual(m.enviados, ["like"]);
  assert.deepEqual(pendientes(), {});
});

test("sin red se guarda y se reintenta", async () => {
  reset(); m.fallos = [new TypeError("red")]; await marcar();
  assert.equal(Object.keys(pendientes()).length, 1);
  await player.reintentarGustos();
  assert.deepEqual(m.enviados, ["like", "like"]);
  assert.deepEqual(pendientes(), {});
});

test("un 404 se descarta", async () => {
  reset(); m.fallos = [Object.assign(new Error("no"), { status: 404 })]; await marcar();
  assert.deepEqual(pendientes(), {});
});

test("no se envía con otra cuenta", async () => {
  reset(); m.fallos = [new TypeError("red")]; await marcar();
  m.user = "Bea"; await player.reintentarGustos();
  assert.equal(m.enviados.length, 1);
});

test("el «no me gusta» nunca se convierte en «me gusta» si falla quitar la favorita", async () => {
  reset(); m.falloFavorita = [new TypeError("red")];
  player.state.queue = [{ id: "s1", artist: "A", title: "T", starred: true }];
  player.state.index = 0;
  await player.dislikeCurrent();
  await new Promise((r) => setTimeout(r, 0));
  assert.deepEqual(m.enviados, []);
  assert.equal(Object.values(pendientes())[0].gusto, "dislike");
  await player.reintentarGustos();
  assert.deepEqual(m.quitadas, ["s1"]);
  assert.deepEqual(m.enviados, ["dislike"]);
  assert.deepEqual(pendientes(), {});
});

test("una marca de hace más de 30 días se olvida", async () => {
  reset();
  mem.set("musikita_gustos_pendientes", JSON.stringify({ "ana|a|t": { usuario: "ana", artista: "A", titulo: "T", gusto: "like", n: 1 } }));
  await player.reintentarGustos();
  assert.deepEqual(m.enviados, []);
});

const noMeGusta = async () => {
  player.state.index = 0;
  await player.dislikeCurrent();
  await new Promise((r) => setTimeout(r, 0));
};
const favorita = () => { player.state.queue = [{ id: "s1", artist: "A", title: "T", starred: true }]; };

test("repetir el «no me gusta» sin red no olvida quitar la favorita", async () => {
  reset(); favorita(); m.falloFavorita = [new TypeError("red"), new TypeError("red")];
  await noMeGusta(); await noMeGusta();
  await player.reintentarGustos();
  assert.deepEqual(m.quitadas, ["s1"]);
  assert.deepEqual(pendientes(), {});
});

test("si no hay favorita que quitar, el «no me gusta» llega igual", async () => {
  reset(); favorita(); m.falloFavorita = [Object.assign(new Error("no"), { status: 404 })];
  await noMeGusta();
  assert.deepEqual(m.enviados, ["dislike"]);
});

test("sin sitio en localStorage el gusto se envía igual", async () => {
  reset();
  const guardar = localStorage.setItem;
  localStorage.setItem = () => { throw new Error("cuota"); };
  try { await marcar(); } finally { localStorage.setItem = guardar; }
  assert.deepEqual(m.enviados, ["like"]);
});

const biblioteca = () => { player.state.queue = [{ id: "s1", artist: "A", title: "T" }]; player.state.index = 0; player.state.gustosMap = {}; };

test("«no me gusta» mientras se envía un «me gusta»: gana lo último", async () => {
  reset(); biblioteca();
  let soltar; m.pausa = new Promise((r) => { soltar = r; });
  const primero = player.toggleLikeCurrent();
  await player.dislikeCurrent();
  soltar(); await primero; await new Promise((r) => setTimeout(r, 0));
  assert.deepEqual(m.enviados, ["dislike"]);
  assert.deepEqual(m.quitadas, ["s1"]);
  assert.equal(player.state.queue[0].starred, false);
  assert.deepEqual(pendientes(), {});
});

test("un «me gusta» sin red queda en cola y no se pierde", async () => {
  reset(); biblioteca(); m.falloFavorita = [new TypeError("red")];
  await player.toggleLikeCurrent();
  assert.equal(Object.values(pendientes())[0].gusto, "like");
  await player.reintentarGustos();
  assert.deepEqual(m.puestas, ["s1"]);
  assert.deepEqual(m.enviados, ["like"]);
  assert.deepEqual(pendientes(), {});
});

test("quitar el «me gusta» desde YouTube mientras se marca la favorita la quita", async () => {
  reset(); biblioteca();
  let soltar; m.pausa = new Promise((r) => { soltar = r; });
  const primero = player.toggleLikeCurrent();
  player.state.queue = [{ id: "yt:1", yt: true, artist: "A", title: "T" }];
  const segundo = player.toggleLikeCurrent();
  soltar(); await primero; await segundo;
  assert.deepEqual(m.enviados, ["nada"]);
  assert.deepEqual(m.quitadas, ["s1"]);
  assert.deepEqual(pendientes(), {});
});

test("si el servidor rechaza el alta no queda pintada como favorita", async () => {
  reset(); biblioteca(); m.falloFavorita = [Object.assign(new Error("no"), { status: 404 })];
  await player.toggleLikeCurrent();
  assert.equal(player.state.queue[0].starred, false);
  assert.deepEqual(m.enviados, ["like"]);
});
