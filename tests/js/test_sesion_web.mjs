import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

test("las rutas personales de la web requieren sesión y envían la vista una sola vez", async t => {
  const source = readFileSync(new URL("../../static/api.js", import.meta.url));
  const { ytm, restoreAuth, clearAuth } = await import("data:text/javascript;base64," + source.toString("base64"));
  const origin = "https://musikita.example";
  const view = "vista-de-prueba";
  const calls = [];
  const env = {
    location: { origin },
    isSecureContext: true,
    fetch: async (path, opts) => {
      const url = new URL(path, origin);
      assert.equal(url.origin, origin);
      assert.equal(opts.credentials, "same-origin");
      assert.equal(opts.mode, "same-origin");
      assert.equal(opts.headers.get("X-MusiKita"), "web");
      calls.push(url);
      return { ok:true, status:200, json:async () => ({ user:"demo", view }) };
    },
  };
  for (const [name,value] of Object.entries(env)) {
    const previous = Object.getOwnPropertyDescriptor(globalThis, name);
    t.after(() => {
      if (previous) Object.defineProperty(globalThis, name, previous);
      else delete globalThis[name];
    });
    Object.defineProperty(globalThis, name, { value, configurable:true });
  }
  const routes = {
    descubrir: () => ytm.descubrir(), resumen: () => ytm.resumen(),
    descartar: () => ytm.descartar("k","Demo"), gustos: () => ytm.gustos(),
    gusto: () => ytm.gusto({}), mezcla: () => ytm.mezcla({ artista:"Demo" }),
    mixup: () => ytm.mixup(40, "Pop & rock"),
  };
  for (const request of Object.values(routes)) {
    await assert.rejects(async () => request(), /Inicia sesión/);
  }
  assert.equal(calls.length, 0);
  await restoreAuth();
  assert.equal(calls.pop().pathname, "/sesion");
  for (const [name,request] of Object.entries(routes)) {
    await request();
    assert.equal(calls.length, 1);
    const url = calls.pop();
    assert.equal(url.pathname, "/api/" + name);
    assert.deepEqual(url.searchParams.getAll("mk"), [view]);
    for (const key of ["u","s","t","p","apiKey"]) assert.equal(url.searchParams.has(key), false);
    if (name === "mixup") assert.equal(url.searchParams.get("familia"), "Pop & rock");
  }
  await clearAuth();
  assert.equal(calls.pop().pathname, "/sesion");
  await assert.rejects(async () => ytm.mixup(), /Inicia sesión/);
  assert.equal(calls.length, 0);
});

test("setAuth rechaza iniciar sesión fuera de contexto seguro", async t => {
  const source = readFileSync(new URL("../../static/api.js", import.meta.url));
  const { setAuth } = await import("data:text/javascript;base64," + source.toString("base64"));
  const previous = Object.getOwnPropertyDescriptor(globalThis, "isSecureContext");
  t.after(() => {
    if (previous) Object.defineProperty(globalThis, "isSecureContext", previous);
    else delete globalThis.isSecureContext;
  });
  Object.defineProperty(globalThis, "isSecureContext", { value: false, configurable: true });
  await assert.rejects(async () => setAuth("demo", "secret"), /HTTPS o localhost/);
});
