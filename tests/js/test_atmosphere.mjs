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

test("modo claro: preferencia, sistema y acento legible", () => {
  assert.equal(m.isLight({ mode:"light" }, false), true);
  assert.equal(m.isLight({ mode:"dark" }, true), false);
  assert.deepEqual([true,false].map(v => m.isLight({ mode:"system" }, v)), [true,false]);
  const values = new Map();
  globalThis.localStorage = { getItem: k => values.get(k), setItem: (k,v) => values.set(k,v) };
  try {
    assert.equal(m.getAppearance("a").mode, "dark");
    m.saveAppearance("a", { mode:"system" });
    assert.equal(m.getAppearance("a").mode, "system");
    m.saveAppearance("a", { mode:"otro" });
    assert.equal(m.getAppearance("a").mode, "dark");
    values.set("musiquita_mode", "light");
    assert.equal(m.getAppearance("guest").mode, "light");
    assert.equal(m.getAppearance("a").mode, "dark");
  } finally { delete globalThis.localStorage; }
  const lum = ({ h, s, l }) => {
    const c = n => { const k=(n+h/30)%12, v=l/100-s/100*Math.min(l/100,1-l/100)*Math.max(-1,Math.min(k-3,9-k,1));
      return v<=.04045 ? v/12.92 : ((v+.055)/1.055)**2.4; };
    return .2126*c(0)+.7152*c(8)+.0722*c(4);
  };
  for (let h=0; h<360; h+=15) {
    const contrast = 1.05/(lum(m.calibrateAccent(h, 75, 60, true))+.05);
    assert.ok(contrast >= 5.4, `${h}: ${contrast}`);
  }
});
