import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, writeFileSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const defaultPlayerPath = join(here, "..", "..", "static", "player.js");
const playerPath = process.env.PLAYER_JS_PATH || defaultPlayerPath;

const memStore = new Map();
globalThis.localStorage = {
  getItem: (k) => (memStore.has(k) ? memStore.get(k) : null),
  setItem: (k, v) => memStore.set(k, String(v)),
  removeItem: (k) => memStore.delete(k),
};

const apiMock = {
  created: [], updated: [],
  createHandler: () => ({ playlist: { id: "pl1" } }),
  mezclaCalls: [],
  mezclaHandler: async () => ({ temas: [] }),
  searchHandler: async () => ({ song: [] }),
};
globalThis.__testApiMock = apiMock;

const tmpDir = mkdtempSync(join(tmpdir(), "radio-inf-"));
writeFileSync(
  join(tmpDir, "api.js"),
  `
const m = globalThis.__testApiMock;
export const streamUrl = (id) => "/stream/" + id;
export const coverUrl = (id) => "/cover/" + id;
export const sub = {
  scrobble: async () => {},
  search: (...a) => m.searchHandler(...a),
  song: async (id) => ({ id, title: id, artist: "Art" }),
  createPlaylist: async (...a) => { m.created.push(a); return m.createHandler(); },
  updatePlaylist: async (...a) => { m.updated.push(a); },
};
export const ytm = {
  mezcla: (p) => {
    m.mezclaCalls.push(p);
    return m.mezclaHandler(p);
  },
  gustos: async () => ({}),
  bajar: async () => {},
  cola: async () => [],
  oirUrl: (v) => "/api/oir/" + v,
};
`
);

const playerSrc = readFileSync(playerPath, "utf8");
const playerTmp = join(tmpDir, "player.mjs");
writeFileSync(playerTmp, playerSrc);
const p = await import(pathToFileURL(playerTmp).href);

test.after(() => {
  rmSync(tmpDir, { recursive: true, force: true });
});

test("deshacer varias retiradas mantiene el orden y el tema en curso aunque haya duplicados", () => {
  const undo = [];
  p.setToastHandler((_msg, action) => { if (action) undo.push(action); });
  try {
    for (const sequence of [[0, 1, 2], [2, 1, 0], [1, 0, 2]]) {
      undo.length = 0;
      p.playQueue(["A", "B", "A", "D"].map(id => ({ id })), 3);
      const before = [...p.state.queue];
      p.removeFromQueue(1);
      p.removeFromQueue(0);
      p.removeFromQueue(0);
      p.addToQueue({ id:"E" });
      for (const i of sequence) undo[i]();
      assert.deepEqual(p.state.queue.map(t => t.id), ["A", "B", "A", "D", "E"]);
      before.forEach((t, i) => assert.equal(p.state.queue[i], t));
      assert.equal(p.state.index, 3);
    }
    p.removeFromQueue(3);
    p.playQueue([{ id:"nueva" }]);
    undo.at(-1)();
    assert.deepEqual(p.state.queue.map(t => t.id), ["nueva"]);
  } finally {
    p.setToastHandler(() => {});
  }
});

test("retirar el último tema permite recuperarlo en el historial", () => {
  const saved = [];
  p.playQueue([{ id:"última" }]);
  p.listeningHooks((queue, i) => saved.push([queue.map(t => t.id), i]), null);
  try {
    p.removeFromQueue(0);
    assert.deepEqual(saved, [[["última"], 0]]);
    assert.equal(p.state.queue.length, 0);
  } finally {
    p.listeningHooks(null, null);
  }
});

test("baseTitle strips edition noise", () => {
  assert.equal(p.baseTitle("Mi Canción (Official Video)"), "mi cancion");
  assert.equal(p.baseTitle("Mi Canción [Remastered 2011]"), "mi cancion");
  assert.equal(p.baseTitle("Mi Canción (2020 Remaster)"), "mi cancion");
});

test("pickNextRadioSeed prioritizes seed artist and wraps cleanly", () => {
  const queue = [
    { id: "s0", title: "Seed", artist: "Alpha" },
    { id: "s1", title: "Other 1", artist: "Beta" },
    { id: "s2", title: "Same 2", artist: "Alpha" },
    { id: "s3", title: "Other 2", artist: "Gamma" },
  ];
  const used = new Set(["s0"]);
  const pick1 = p.pickNextRadioSeed(queue, queue[0], used, "s0");
  assert.equal(pick1.seed.id, "s2");
  assert.equal(pick1.resetUsed, false);

  used.add("s2");
  const pick2 = p.pickNextRadioSeed(queue, queue[0], used, "s2");
  assert.equal(pick2.seed.id, "s3");
  assert.equal(pick2.resetUsed, false);

  used.add("s1");
  used.add("s3");
  const pick3 = p.pickNextRadioSeed(queue, queue[0], used, "s3");
  assert.equal(pick3.resetUsed, true);
  assert.notEqual(pick3.seed.id, "s3");
});

test("progressive infinite radio: 50 initial, +10 at penultimate, repeats infinitely", async () => {
  memStore.clear();
  apiMock.mezclaCalls = [];

  const lib = new Map();
  const makeTrack = (i, artist = `Art ${i}`) => {
    const id = `nav_${i}`;
    lib.set(`Song ${i}`, { id, title: `Song ${i}`, artist });
    return { id: `yt_${i}`, titulo: `Song ${i}`, artista: artist, ya: true };
  };

  apiMock.searchHandler = async (q) => {
    const sorted = [...lib.entries()].sort((a, b) => b[0].length - a[0].length);
    for (const [title, song] of sorted) {
      if (q.startsWith(title + " ") || q === title) return { song: [song] };
    }
    return { song: [] };
  };

  let batch = 0;
  apiMock.mezclaHandler = async (params) => {
    batch++;
    if (batch === 1) {
      return {
        temas: [
          { id: "yt_0", titulo: "Seed Song", artista: "Seed Artist", ya: true },
          ...Array.from({ length: 49 }, (_, k) => makeTrack(k + 1, k % 10 === 0 ? "Seed Artist" : `Art ${k + 1}`)),
        ],
      };
    }
    if (batch === 2) {
      return {
        temas: Array.from({ length: 10 }, (_, k) => makeTrack(50 + k, `Art ${50 + k}`)),
      };
    }
    return {
      temas: Array.from({ length: 10 }, (_, k) => makeTrack(60 + k, `Art ${60 + k}`)),
    };
  };

  p.state.settings.autoRadio = true;
  p.playSingle({ id: "nav_0", title: "Seed Song", artist: "Seed Artist" });
  for (let i = 0; i < 20 && p.state.radioBusy; i++) await new Promise((r) => setTimeout(r, 15));

  assert.equal(apiMock.mezclaCalls[0].n, 50);
  assert.equal(apiMock.mezclaCalls[0].semilla_artista, "Seed Artist");
  assert.equal(p.state.queue.length, 50);
  assert.equal(apiMock.mezclaCalls.length, 1);

  // Still 3 songs ahead -> must NOT refill yet
  p.jumpTo(46);
  await new Promise((r) => setTimeout(r, 40));
  assert.equal(apiMock.mezclaCalls.length, 1);
  assert.equal(p.state.queue.length, 50);

  // Penultimate song (index 48 of 50 -> remaining = 1) -> must refill +10
  p.jumpTo(48);
  await new Promise((r) => setTimeout(r, 80));
  assert.equal(apiMock.mezclaCalls.length, 2);
  assert.equal(apiMock.mezclaCalls[1].n, 10);
  assert.equal(apiMock.mezclaCalls[1].incluir_semilla, 0);
  assert.equal(apiMock.mezclaCalls[1].semilla_artista, "Seed Artist");
  assert.ok(apiMock.mezclaCalls[1].excluir.includes("yt_0"));
  assert.equal(p.state.queue.length, 60);

  // Penultimate song again (index 58 of 60 -> remaining = 1) -> must refill +10 again
  p.jumpTo(58);
  await new Promise((r) => setTimeout(r, 80));
  assert.equal(apiMock.mezclaCalls.length, 3);
  assert.equal(apiMock.mezclaCalls[2].n, 10);
  assert.equal(p.state.queue.length, 70);
});

test("saveQueueState and restoreQueueState keep radio mode and >100 items", () => {
  memStore.clear();
  p.state.mode = "radio";
  p.state.radioSeed = { id: "nav_0", title: "Seed", artist: "Artist" };
  p.state.queue = Array.from({ length: 130 }, (_, i) => ({
    id: `nav_${i}`,
    title: `Song ${i}`,
    artist: `Artist ${i}`,
  }));
  p.state.index = 128;
  p.saveQueueState();

  p.state.queue = [];
  p.state.index = -1;
  p.state.mode = "normal";
  p.state.radioSeed = null;
  p.restoreQueueState();

  assert.equal(p.state.mode, "radio");
  assert.equal(p.state.radioSeed?.title, "Seed");
  assert.equal(p.state.queue.length, 130);
  assert.equal(p.state.queue[p.state.index].id, "nav_128");
  assert.ok(p.state.radioSeen.has("artist 129|song 129"));
});

test("una pestaña antigua no sobrescribe otra cola al cerrarse o pausarse", () => {
  const key = "musiquita_web_queue:demo";
  p.setQueueKey(key);
  const first = JSON.stringify({ queue:[{id:"A"}], index:0 });
  const second = JSON.stringify({ queue:[{id:"A"},{id:"B"}], index:0 });
  memStore.set(key, first);
  p.restoreQueueState();
  memStore.set(key, second);
  p.saveQueueState({ passive:true });
  assert.equal(memStore.get(key), second);
  p.restoreQueueState();
  p.state.index = 1;
  p.saveQueueState({ passive:true });
  assert.equal(JSON.parse(memStore.get(key)).index, 1);
  memStore.delete(key);
  p.saveQueueState({ passive:true });
  assert.ok(!memStore.has(key));
  p.saveQueueState();
  assert.equal(JSON.parse(memStore.get(key)).queue[1].id, "B");
  p.setQueueKey("musiquita_web_queue");
});

test("las dos barras comparten los tiempos, el arrastre y el control remoto", async t => {
  const elements = {};
  for (const id of ["p-cur","p-dur","np-cur","np-dur","seek-bar","np-seek-bar"]) {
    elements[id] = {
      style:{ getPropertyValue(k) { return this[k]; }, setProperty(k,v) { this[k] = v; } },
      matches:() => false, max:"1000",
      getAttribute(k) { return this[k]; }, setAttribute(k,v) { this[k] = v; },
    };
  }
  globalThis.document = { getElementById:id => elements[id] };
  t.after(() => { delete globalThis.document; });
  const player = await import(pathToFileURL(playerTmp).href + "?dom");
  const comprobar = (cur,end,value) => {
    for (const prefix of ["p","np"]) {
      const slider = elements[prefix === "p" ? "seek-bar" : "np-seek-bar"];
      assert.equal(elements[prefix+"-cur"].textContent, cur);
      assert.equal(elements[prefix+"-dur"].textContent, end);
      assert.equal(slider.value, value);
      assert.equal(slider.style["--control-value"], value);
      assert.equal(slider["aria-valuetext"], cur + " de " + end);
    }
  };
  elements["seek-bar"].value = "400";
  player.previewSeekFraction(0.4);
  assert.equal(elements["seek-bar"].value,"400");
  player.renderProgress(10,40);
  comprobar("0:10","0:40","250");
  player.setRemote({ posicion:() => 30, duracion:() => 120 });
  player.setDraggingSeek(true);
  player.previewSeekFraction(0.75);
  player.renderProgress();
  comprobar("1:30","2:00","750");
  player.setDraggingSeek(false);
  player.renderProgress();
  comprobar("0:30","2:00","250");
  player.renderProgress(1831,3662);
  comprobar("30:31","1:01:02","500");
  player.renderProgress(0,NaN);
  comprobar("0:00","0:00","0");
});

test("añadir radio conserva tema y cola, deduplica y descarta respuestas tardías", async () => {
  const song = id => ({ id, artist:"Norte", title:id });
  const result = { temas:["A","C","C"].map(id => ({ id, artista:"Norte", titulo:id, ya:true })) };
  apiMock.searchHandler = async () => ({ song:[song("C")] });
  apiMock.mezclaHandler = async () => result;
  p.playQueue([song("A"),song("B")],1);
  const current = p.state.queue[1];
  await p.continueWithRadio(current);
  assert.deepEqual(p.state.queue.map(t => t.id), ["A","B","C"]);
  assert.equal(p.state.queue[p.state.index],current);
  const n = apiMock.mezclaCalls.length;
  await p.continueWithRadio(current);
  assert.equal(apiMock.mezclaCalls.length,n);
  p.playQueue([song("D")]);
  let resolve;
  apiMock.mezclaHandler = () => new Promise(r => {resolve=r;});
  const pending = p.continueWithRadio(p.state.queue[0]);
  p.playQueue([song("E")]);
  resolve(result);
  await pending;
  assert.deepEqual(p.state.queue.map(t=>t.id),["E"]);
  apiMock.mezclaHandler = async () => { throw new Error("offline"); };
  await p.continueWithRadio(p.state.queue[0]);
  assert.deepEqual(p.state.queue.map(t=>t.id),["E"]);
  assert.equal(p.preparingRadio(),false);
});

function songs(n, from = 1) {
  return Array.from({ length: n }, (_, k) => ({ id:`yt${from+k}`, titulo:`Song ${from+k}`, artista:`Art ${from+k}`, ya:true }));
}
const settle = () => new Promise(r => setTimeout(r, 40));
function prepareRadio(total) {
  apiMock.created.length = apiMock.updated.length = apiMock.mezclaCalls.length = 0;
  apiMock.createHandler = () => ({ playlist: { id: "pl1" } });
  apiMock.searchHandler = async q => {
    const m = String(q).match(/^Song (\d+) (.*)$/);
    return { song: m ? [{ id:`nav${m[1]}`, title:`Song ${m[1]}`, artist:m[2] }] : [] };
  };
  apiMock.mezclaHandler = async () => ({ temas:[{ id:"yt0", titulo:"Seed", artista:"Seed Art", ya:true }, ...songs(total)] });
  p.startRadioFromSong({ id:"seed", title:"Seed", artist:"Seed Art" });
}

test("la radio para en el largo elegido y no pide más", async () => {
  p.setQueueOptions({ radioLength:25, radioSave:"manual" });
  prepareRadio(40);
  await settle();
  assert.equal(p.state.queue.length, 25);
  const calls = apiMock.mezclaCalls.length;
  p.state.index = 24;
  await p.maybeRefill();
  assert.equal(apiMock.mezclaCalls.length, calls);
  assert.equal(apiMock.created.length, 0);
  p.setQueueOptions({ radioLength:0 });
});

test("guardar todas crea una sola lista desde la segunda canción y la amplía", async () => {
  p.setQueueOptions({ radioSave:"auto" });
  prepareRadio(3);
  await settle();
  assert.equal(apiMock.created.length, 0);
  p.nextTrack();
  await settle();
  assert.equal(apiMock.created.length, 1);
  assert.match(apiMock.created[0][0], /^Radio: Seed · \d+\/\d+$/);
  assert.deepEqual(apiMock.created[0][1], ["seed","nav1","nav2","nav3"]);
  assert.equal(p.state.radioSaved, true);
  apiMock.mezclaHandler = async () => ({ temas:songs(1, 30) });
  p.nextTrack();
  await settle();
  assert.equal(apiMock.created.length, 1);
  assert.deepEqual(apiMock.updated[0], ["pl1", { songIdToAdd:["nav30"] }]);
  p.setQueueOptions({ radioSave:"manual" });
});

test("si el servidor rechaza la lista no insiste en cada canción", async () => {
  p.setQueueOptions({ radioSave:"auto" });
  prepareRadio(6);
  apiMock.createHandler = () => { throw new Error("no"); };
  await settle();
  p.nextTrack(); await settle();
  p.nextTrack(); await settle();
  assert.equal(apiMock.created.length, 1);
  p.setQueueOptions({ radioSave:"manual" });
});

function endOfList(atEnd, total = 3) {
  prepareRadio(total);
  p.setQueueOptions({ atEnd, radioLength:0, radioSave:"manual" });
  p.playQueue([{ id:"a", title:"A", artist:"X" }, { id:"b", title:"B", artist:"Y" }], 0);
  apiMock.mezclaCalls.length = 0;
  p.nextTrack({ passive:true });
}

test("al acabar la lista pregunta y «Seguir» añade música y la pone", async () => {
  endOfList("ask");
  assert.equal(p.state.finish, null);
  p.nextTrack({ passive:true });
  assert.equal(p.state.finish.phase, "ask");
  assert.equal(p.state.playing, false);
  assert.equal(apiMock.mezclaCalls.length, 0);
  const run = p.continueList();
  assert.equal(p.state.finish.phase, "loading");
  await run; await settle();
  assert.equal(p.state.finish, null);
  assert.equal(p.state.index, 2);
  assert.equal(p.state.playing, true);
  assert.equal(p.state.mode, "radio");
});

test("cerrar el aviso o poner otra cosa lo quita sin pedir música", async () => {
  endOfList("ask");
  p.nextTrack({ passive:true });
  p.dismissFinish();
  assert.equal(p.state.finish, null);
  p.jumpTo(1);
  p.nextTrack({ passive:true });
  assert.equal(p.state.finish.phase, "ask");
  p.playQueue([{ id:"z", title:"Z", artist:"Z" }]);
  assert.equal(p.state.finish, null);
  assert.equal(apiMock.mezclaCalls.length, 0);
});

test("«Seguir sola» prepara la música en la última canción y no corta", async () => {
  endOfList("go");
  await settle();
  assert.ok(p.state.queue.length > 2);
  assert.equal(p.state.index, 1);
  p.nextTrack({ passive:true });
  assert.equal(p.state.index, 2);
  assert.equal(p.state.finish, null);
});

test("«Parar» no avisa y sin música nueva vuelve a preguntar, sin bucles", async () => {
  endOfList("stop");
  p.nextTrack({ passive:true });
  assert.equal(p.state.finish, null);
  assert.equal(p.state.playing, false);
  endOfList("go");
  apiMock.mezclaHandler = async () => { throw new Error("sin mezcla"); };
  p.playQueue([{ id:"a", title:"A" }, { id:"b", title:"B" }], 1);
  await settle();
  const calls = apiMock.mezclaCalls.length;
  p.nextTrack({ passive:true });
  await settle();
  assert.equal(p.state.finish.phase, "ask");
  assert.equal(apiMock.mezclaCalls.length, calls + 1);
  p.setQueueOptions({ atEnd:"ask" });
});

test("la lista automática de una radio que continúa una cola empieza en la radio", async () => {
  endOfList("ask");
  p.setQueueOptions({ radioSave:"auto" });
  p.nextTrack({ passive:true });
  await p.continueList(); await settle();
  assert.equal(apiMock.created.length, 1);
  assert.equal(apiMock.created[0][1][0], "b");
  assert.ok(!apiMock.created[0][1].includes("a"));
  p.setQueueOptions({ radioSave:"manual" });
});

test("el play de Descubrir sustituye la cola y la radio deja la semilla la primera", async () => {
  const auto = p.state.settings.autoRadio;
  p.setAutoRadio(false);
  apiMock.mezclaCalls.length = 0;
  apiMock.searchHandler = async (q) => {
    if (String(q).includes("Conocida")) {
      return { song: [{ id: "nav-1", title: "Conocida", artist: "SFDK", duration: 200, year: 2018 }] };
    }
    return { song: [] };
  };
  apiMock.mezclaHandler = async () => ({
    temas: [
      { id: "yt-new-0", titulo: "Inedita Semilla", artista: "ToteKing", ya: false },
      { id: "yt-ya-1", titulo: "Conocida", artista: "SFDK", ya: true },
      { id: "yt-new-2", titulo: "Otra Nueva", artista: "Shotta", ya: false },
    ],
  });
  try {
    await p.playPreview("yt-new-0", "Inedita Semilla", "ToteKing", { year: 2024, cover: "https://img/t.jpg" });
    assert.equal(p.state.preview, null);
    assert.equal(p.state.queue.length, 1);
    assert.equal(p.state.queue[0]?.id, "yt:yt-new-0");
    assert.equal(p.state.queue[0]?.yt, "yt-new-0");
    assert.equal(p.state.queue[0]?.year, 2024);
    assert.equal(p.state.mode, "normal");

    await p.startRadioFromPreview();
    await settle();
    assert.equal(p.state.mode, "radio");
    assert.equal(p.state.preview, null);
    assert.equal(p.state.queue[0]?.yt, "yt-new-0");
    assert.equal(p.state.queue[0]?.id, "yt:yt-new-0");
    assert.ok(p.state.queue.some((t) => t.id === "nav-1"));
    assert.equal(p.state.playing, true);
    assert.equal(apiMock.mezclaCalls.at(-1).video, "yt-new-0");
    assert.ok(p.state.radioSeenIds.includes("yt-new-0"));
    assert.ok(p.state.radioSeenIds.includes("yt-new-2"));
  } finally {
    p.setAutoRadio(auto);
  }
});

test("dos plays seguidos se quedan con el último", async () => {
  const auto = p.state.settings.autoRadio;
  p.setAutoRadio(false);
  let soltar;
  const espera = new Promise((r) => { soltar = r; });
  apiMock.searchHandler = async (q) => {
    if (String(q).includes("Primera")) {
      await espera;
      return { song: [{ id: "nav-a", title: "Primera", artist: "A" }] };
    }
    return { song: [] };
  };
  try {
    const primero = p.playPreview("aaaaaaaaaaa", "Primera", "A");
    await settle();
    await p.playPreview("bbbbbbbbbbb", "Segunda", "B");
    soltar();
    await primero;
    await settle();
    assert.equal(p.state.queue.length, 1);
    assert.equal(p.state.queue[0]?.yt, "bbbbbbbbbbb");
    assert.equal(p.state.queue[0]?.title, "Segunda");
  } finally {
    p.setAutoRadio(auto);
  }
});

test("un id de YouTube sin prefijo sirve de semilla", async () => {
  const auto = p.state.settings.autoRadio;
  p.setAutoRadio(false);
  apiMock.searchHandler = async () => ({ song: [] });
  apiMock.mezclaCalls.length = 0;
  apiMock.mezclaHandler = async () => ({ temas: [] });
  try {
    await p.startRadioFromPreview({ id: "dQw4w9WgXcQ", title: "Video", artist: "Art" });
    await settle();
    assert.equal(p.state.queue[0]?.yt, "dQw4w9WgXcQ");
    assert.equal(p.state.mode, "radio");
    assert.equal(apiMock.mezclaCalls.at(-1)?.video, "dQw4w9WgXcQ");
  } finally {
    p.setAutoRadio(auto);
  }
});
