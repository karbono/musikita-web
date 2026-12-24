import assert from "node:assert/strict";
import { test } from "node:test";

globalThis.window ??= globalThis;
globalThis.MutationObserver ??= class { observe(){} };
globalThis.document ??= { addEventListener(){}, querySelectorAll:()=>[], getElementById:()=>null };
const values = new Map();
globalThis.localStorage = { getItem: k => values.get(k) ?? null, setItem: (k,v) => values.set(k,String(v)), removeItem: k => values.delete(k) };
const { plan, settle } = await import("../../static/shared-settings.js");

test("al estrenarse solo ofrece lo que no es de fábrica", () => {
  assert.deepEqual(plan({ estilo:"neon", colas:12 }, {}), { cambios:{}, iniciales:{ estilo:"neon" } });
  assert.deepEqual(plan({ estilo:"neon" }, {}, false), { cambios:{}, iniciales:{} });
});
test("solo envía lo que ha cambiado este aparato", () => {
  assert.deepEqual(plan({ estilo:"neon", modo:"dark" }, { estilo:"hifi", modo:"dark" }), { cambios:{ estilo:"neon" }, iniciales:{} });
});
test("aplica lo de la cuenta y respeta lo tocado durante la petición", () => {
  const sent = { estilo:"original", modo:"dark", colas:12 };
  const { apply, known } = settle({ estilo:"neon", modo:"light" }, sent, { estilo:"hifi", modo:"dark", colas:12 });
  assert.deepEqual(apply, { modo:"light" });
  assert.deepEqual(known, { estilo:"neon", modo:"light", colas:12 });
  assert.deepEqual(plan({ estilo:"hifi", modo:"light", colas:12 }, known).cambios, { estilo:"hifi" });
});
