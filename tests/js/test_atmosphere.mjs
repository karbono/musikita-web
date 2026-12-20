import test from "node:test";
import assert from "node:assert/strict";
import { copyFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const src = join(here, "..", "..", "static", "atmosphere.js");
const tmp = join(mkdtempSync(join(tmpdir(), "atm-")), "atmosphere.mjs");
copyFileSync(src, tmp);
const m = await import(pathToFileURL(tmp).href);

test("moodForGenre", () => {
  assert.equal(m.moodForGenre("Trap").key, "urban");
  assert.equal(m.moodForGenre(""), null);
  assert.equal(m.moodForGenre("Lo-Fi").key, "calm");
});

test("pickScene", () => {
  const urban = m.moodForGenre("Trap");
  assert.equal(m.pickScene({ setting: "auto", mood: urban, hasPhotos: true }), "artista");
  assert.equal(m.pickScene({ setting: "auto", mood: urban, hasPhotos: false }), "portada");
  assert.equal(m.pickScene({ setting: "auto", mood: null, hasPhotos: false }), "portada");
  assert.equal(m.pickScene({ setting: "espectro", mood: urban, hasPhotos: false }), "espectro");
  assert.equal(m.pickScene({ setting: "artista", mood: null, hasPhotos: false }), "portada");
  assert.equal(m.pickScene({ setting: "artista", mood: null, hasPhotos: true }), "artista");
});

test("presets", () => {
  const ids = m.THEME_PRESETS.map((p) => p.id);
  assert.equal(new Set(ids).size, ids.length);
  for (const id of ["neon", "forest", "graphite", "lavender"]) assert.ok(ids.includes(id));
  assert.ok(m.SCENES.some((s) => s.id === "auto"));
});

test("taste labels unchanged", () => {
  assert.equal(m.detectTasteProfile({ user: "alex" }).label, "Atardecer Cálido");
  assert.equal(m.detectTasteProfile({ user: "guest" }).label, "Océano Calma");
});

test("estilo por cuenta, compatible con preferencias anteriores", () => {
  const values = new Map();
  globalThis.localStorage = { getItem: k => values.get(k), setItem: (k,v) => values.set(k,v) };
  try {
    assert.equal(m.getAppearance("a").skin, "original");
    for (const skin of Object.keys(m.SKINS)) {
      m.saveAppearance("a", { skin, eco:true });
      m.saveAppearance("a", { preset:"cobalt" });
      assert.equal(m.getAppearance("a").skin, skin);
      assert.equal(m.getAppearance("a").eco, true);
      assert.equal(m.getAppearance("b").skin, "original");
    }
    for (const skin of ["constructor","invalid",null,["neon"]]) {
      m.saveAppearance("a", { skin });
      assert.equal(m.getAppearance("a").skin, "original");
    }
  } finally { delete globalThis.localStorage; }
});

test("estilo por horario local con y sin cambio de día",()=>{
  const app = {skin:"material",night:"amoled",start:21,end:8};
  assert.deepEqual([7,8,20,21,0].map(h=>m.scheduledSkin(app,h)),
    ["amoled","material","material","amoled","amoled"]);
  assert.equal(m.scheduledSkin({...app,start:1},2),"amoled");
  assert.equal(m.scheduledSkin({...app,night:""},22),"material");
});
