import assert from "node:assert/strict";
import { test } from "node:test";

// widgets.js escucha el documento al cargarse; aquí solo se prueban las cuentas.
globalThis.window ??= globalThis;
globalThis.MutationObserver ??= class { observe(){} };
globalThis.document ??= { addEventListener(){}, querySelectorAll:()=>[], getElementById:()=>null };
const { cleanLook, coverFor, reels, ringFraction } = await import("../../static/stage.js");

test("una preferencia dañada vuelve a la vista clásica con la forma del estilo", () => {
  for (const raw of [null, {}, [], { view:"toString", cover:"__proto__" }, { view:3 }]) {
    assert.deepEqual(cleanLook(raw), { view:"classic", cover:"skin" });
  }
  assert.deepEqual(cleanLook({ view:"car", cover:"cassette", otro:1 }), { view:"car", cover:"cassette" });
});
test("la forma elegida manda sobre el estilo y el anillo sobre ambas", () => {
  assert.equal(coverFor({ view:"classic", cover:"skin" }, "hifi"), "vinyl");
  assert.equal(coverFor({ view:"classic", cover:"skin" }, undefined), "skin");
  assert.equal(coverFor({ view:"classic", cover:"cassette" }, "hifi"), "cassette");
  assert.equal(coverFor({ view:"minimal", cover:"cassette" }, "hifi"), "ring");
});
test("la cinta cambia de carrete sin perder superficie", () => {
  assert.deepEqual(reels(0), [1, 0.4]);
  assert.deepEqual(reels(1), [0.4, 1]);
  const [a, b] = reels(0.5);
  assert.equal(a, b);
  for (const p of [0.1, 0.3, 0.8]) {
    const [x, y] = reels(p);
    assert.ok(Math.abs(x * x + y * y - 1.16) < 0.01);
  }
  assert.deepEqual(reels(NaN), [1, 0.4]);
});
test("tocar el anillo avanza desde las doce en el sentido del reloj", () => {
  const box = { left:10, top:20, width:100, height:100 };
  for (const [x, y, want] of [[60,20,0],[110,70,.25],[60,120,.5],[10,70,.75]]) {
    assert.ok(Math.abs(ringFraction(x, y, box) - want) < 1e-9);
  }
});
