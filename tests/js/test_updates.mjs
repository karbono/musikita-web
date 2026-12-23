import assert from "node:assert/strict";
import { test } from "node:test";
globalThis.window ??= globalThis;
globalThis.MutationObserver ??= class { observe(){} };
globalThis.document ??= { addEventListener(){}, querySelectorAll:()=>[], getElementById:()=>null };
const { pending, describe } = await import("../../static/updates.js");

test("solo hay aviso cuando la cuenta puede verlo y falta algo", () => {
  assert.equal(pending(null), false);
  assert.equal(pending({ visible:false, estado:"nueva" }), false);
  assert.equal(pending({ visible:true, estado:"al_dia" }), false);
  assert.equal(pending({ visible:true, estado:"nueva" }), true);
  assert.equal(pending({ visible:true, estado:"distinta" }), false);
});
test("instalar y fallar mandan sobre el estado guardado", () => {
  const base = { estado:"nueva", cambios:[{}] };
  assert.match(describe({ ...base, instalando:true })[0], /Actualizando/);
  assert.deepEqual(describe({ ...base, error:"sin espacio" }), ["No se pudo actualizar", "sin espacio"]);
  assert.equal(describe(base)[1], "1 cambio desde la tuya.");
  assert.ok(describe({ estado:"loquesea", cambios:[] })[0]);
});
