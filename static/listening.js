import * as player from "./player.js";
import { apiJson, coverUrl, streamUrl, userKey } from "./api.js";
import { esc, icon } from "./widgets.js";

const audio = document.getElementById("audio-main");
let dbPromise;
function database() {
  if (!dbPromise) dbPromise = new Promise((resolve,reject) => {
    const req = indexedDB.open("musikita-queues",1);
    req.onupgradeneeded = () => req.result.createObjectStore("history",{ autoIncrement:true })
      .createIndex("user","user");
    let blocked = false;
    req.onblocked = () => {
      blocked = true;
      reject(new Error("Otra pestaña está usando el historial"));
    };
    req.onsuccess = () => {
      const db = req.result;
      if (blocked) { db.close(); return; }
      db.onversionchange = () => { db.close(); dbPromise = null; };
      db.onclose = () => { dbPromise = null; };
      resolve(db);
    };
    req.onerror = () => reject(req.error);
  }).catch(error => {
    dbPromise = null;
    throw error;
  });
  return dbPromise;
}

async function archive(queue,index,seconds) {
  const keep = player.state.settings.keptQueues ?? 12;
  if (!keep) return;
  const user = userKey("queues");
  const entry = { user, time:Date.now(), index, seconds, tracks:queue.map(player.normalizeSong) };
  const db = await database();
  return new Promise((resolve,reject) => {
    const tx = db.transaction("history","readwrite");
    const store = tx.objectStore("history");
    const keys = store.index("user").getAllKeys(user);
    keys.onsuccess = () => {
      const last = keys.result.at(-1);
      const save = () => {
        store.add(entry);
        for (const id of keys.result.slice(0, Math.max(0, keys.result.length + 1 - keep))) store.delete(id);
      };
      if (last === undefined) return save();
      const previous = store.get(last);
      // La misma cola otra vez ocupa el sitio de su copia anterior.
      previous.onsuccess = () => {
        const same = previous.result?.tracks.length === entry.tracks.length &&
          previous.result.tracks.every((t,i) => t.id === entry.tracks[i].id);
        if (same) { store.delete(last); keys.result.pop(); }
        save();
      };
    };
    tx.oncomplete = resolve;
    tx.onabort = () => reject(tx.error);
  });
}

async function importPreviousQueue() {
  const key = userKey("musiquita_web_queue") + ":v33";
  const raw = localStorage.getItem(key);
  if (!raw) return;
  const saved = JSON.parse(raw);
  if (Array.isArray(saved?.queue) && saved.queue.length) {
    const index = saved.queue[saved.index] ? saved.index : 0;
    await archive(saved.queue, index, Number(saved.time) || 0);
  }
  if (localStorage.getItem(key) === raw) localStorage.removeItem(key);
}

export function saveHistoryEntry(ui, entry, trigger) {
  const {box,modal} = ui;
  const ids = entry.tracks.map(track=>track.id);
  if (ids.some(id=>!id)) return ui.toast("Hay canciones sin identificador en esta cola");
  box.innerHTML = `<form class="stack">
    <h3>Guardar lista</h3>
    <label>Nombre de la playlist
      <input class="input" required maxlength="120" autocomplete="off">
    </label>
    <p class="muted small">${ids.length} temas en el orden de esta cola. La reproducción actual continuará.</p>
    <div role="alert" class="error-text"></div>
    <div class="row end gap-sm wrap">
      <button type="button" class="btn-sm">Cancelar</button>
      <button type="submit" class="btn-primary">Guardar lista</button>
    </div>
  </form>`;
  const form = box.querySelector("form");
  const input = form.querySelector("input");
  input.value = (entry.name || entry.tracks[entry.index]?.title || "Cola").slice(0,120);
  const cancel = form.querySelector("[type=button]");
  const submit = form.querySelector("[type=submit]");
  const error = form.querySelector("[role=alert]");
  cancel.onclick = ()=>modal.close();
  form.onsubmit = async event=>{
    event.preventDefault();
    if (trigger.disabled || submit.hidden) return;
    const name = input.value.trim();
    if (!name) {
      error.textContent = "Escribe un nombre para la playlist";
      return input.focus();
    }
    error.textContent = "";
    trigger.disabled = input.disabled = cancel.disabled = submit.disabled = true;
    try {
      await apiJson("/api/web/playlist/guardar", {method:"POST",body:JSON.stringify({name,ids})});
      if (form.isConnected && modal.open) modal.close();
      ui.toast("Playlist guardada: " + name);
      ui.refreshPlaylists();
    } catch (err) {
      error.textContent = err.message || "No se pudo guardar la playlist";
      if (!modal.open || !form.isConnected) ui.toast(error.textContent);
      else if (err.message?.includes("Comprueba tus playlists")) {
        const check = document.createElement("button");
        check.type = "button";
        check.className = "btn-sm";
        check.textContent = "He comprobado que no se guardó";
        submit.hidden = true;
        check.onclick = ()=>{ submit.hidden=false; check.remove(); };
        error.append(document.createElement("br"),check);
        ui.refreshPlaylists();
      }
    } finally {
      trigger.disabled = input.disabled = cancel.disabled = submit.disabled = false;
    }
  };
  modal.showModal();
  input.select();
}

export async function historyView(ui) {
  const keep = player.state.settings.keptQueues ?? 12;
  ui.main.innerHTML = `<div class="section intro">
    <button class="hero-back" data-back>${icon("back",15)} Volver</button><h1>Historial de colas</h1>
    <p class="muted">${keep ? `Las ${keep} últimas colas que has sustituido o vaciado en este navegador.` :
      "Las colas nuevas no se guardan. Las que ya están aquí siguen hasta que las borres."}
      <button class="link-btn" id="history-settings">Cambiar</button></p></div>
    <div class="stack" id="history-rows"></div>
    <button class="btn-sm" id="history-clear" hidden>Vaciar historial</button>`;
  document.getElementById("history-settings").onclick = () => ui.settings({ tab:"reproduccion" });
  const root = document.getElementById("history-rows");
  try {
    const db = await database();
    const req = db.transaction("history").objectStore("history").index("user").getAll(userKey("queues"));
    const entries = await new Promise((resolve,reject) => {
      req.onsuccess = () => resolve(req.result.reverse());
      req.onerror = () => reject(req.error);
    });
    if (!root.isConnected) return;
    if (!entries.length) root.innerHTML = '<p class="empty-state">Todavía no hay colas anteriores.</p>';
    const clear = document.getElementById("history-clear");
    clear.hidden = !entries.length;
    clear.onclick = () => {
      if (!confirm("¿Vaciar el historial? Las listas guardadas se quedan.")) return;
      const tx = db.transaction("history","readwrite");
      const store = tx.objectStore("history");
      const keys = store.index("user").getAllKeys(userKey("queues"));
      keys.onsuccess = () => keys.result.forEach(id => store.delete(id));
      tx.oncomplete = () => { ui.toast("Historial vacío"); if (root.isConnected) historyView(ui); };
      tx.onabort = () => ui.toast("No se pudo vaciar el historial");
    };
    for (const entry of entries) {
      const song = entry.tracks[entry.index];
      if (!song) continue;
      const row = document.createElement("section");
      row.className = "panel";
      row.innerHTML = `<div class="history-entry">
        <img width="58" height="58" loading="lazy" src="${esc(coverUrl(song.coverArt,120))}" alt="">
        <div><small class="muted">${new Date(entry.time).toLocaleString("es-ES",{dateStyle:"short",timeStyle:"short"})}</small>
          <h3 class="truncate">${esc(song.title)}</h3><span class="muted small">${entry.tracks.length} temas · ${player.formatTime(entry.seconds)}</span></div>
        <div class="history-actions">
          <button class="btn-sm" data-save>${icon("playlist",16)} Guardar lista</button>
          <button class="btn-primary" data-resume>${icon("play",14)} Retomar</button>
        </div>
        </div><details><summary>Ver canciones</summary><div class="list"></div></details>`;
      const save = row.querySelector("[data-save]");
      save.onclick = () => saveHistoryEntry(ui,entry,save);
      row.querySelector("[data-resume]").onclick = async () => {
        if (player.state.remote) return ui.toast("Vuelve a este dispositivo para retomar la cola");
        const result = await player.adoptQueue(entry.tracks,entry.index,{posicion:entry.seconds});
        ui.toast(result === "ok" ? "Cola recuperada" : "Cola cargada. Pulsa reproducir");
      };
      row.querySelector("details").ontoggle = e => {
        const list = row.querySelector(".list");
        if (e.currentTarget.open) ui.mountSongs(list,entry.tracks);
        else list.replaceChildren();
      };
      root.append(row);
    }
  } catch { root.textContent = "Este navegador no permite abrir el historial local."; }
}

function prefetch() {
  let loading, nextId, ready, activeUrl;
  function reset() {
    loading?.abort();
    loading = nextId = ready = null;
  }
  function allowed() {
    const { remote, settings, repeat, shuffle } = player.state;
    const connection = navigator.connection;
    return !remote && !shuffle && repeat !== "one" && !connection?.saveData &&
      !["slow-2g","2g","3g"].includes(connection?.effectiveType) && !document.body.classList.contains("eco")
      && (settings.prefetch ?? matchMedia("(pointer:fine)").matches);
  }
  audio.addEventListener("timeupdate",async () => {
    if (audio.paused || !Number.isFinite(audio.duration) || audio.duration - audio.currentTime > 22 || !allowed()) return;
    const { queue, index } = player.state;
    const track = queue[index+1];
    if (!track?.id || track.yt || String(track.id).startsWith("yt:") || track.id === nextId) return;
    reset();
    nextId = track.id;
    loading = new AbortController();
    const { signal } = loading;
    try {
      const res = await fetch(streamUrl(track.id),{signal,cache:"no-store"});
      const bytes = Number(res.headers.get("Content-Length"));
      if (res.status !== 200 || !bytes || bytes > 12*1024*1024 ||
          !/^audio\//i.test(res.headers.get("Content-Type") || "")) {
        await res.body?.cancel();
        return;
      }
      const blob = await res.blob();
      if (!signal.aborted && bytes === blob.size) ready = blob;
    } catch { /* se utilizará el stream habitual */ }
  });
  player.subscribe(st => {
    if (nextId && (nextId !== st.queue[st.index+1]?.id || !allowed())) reset();
    if (activeUrl && audio.src !== activeUrl) { URL.revokeObjectURL(activeUrl); activeUrl = null; }
  });
  return id => {
    if (activeUrl) URL.revokeObjectURL(activeUrl);
    activeUrl = id === nextId && ready && allowed() ? URL.createObjectURL(ready) : null;
    reset();
    return activeUrl;
  };
}

function sleepControls(ui) {
  let alarm, due = 0;
  const buttons = document.querySelectorAll("[data-sleep]");
  function update() {
    buttons.forEach(b => {
      b.classList.toggle("active", !!due);
      b.setAttribute("aria-label", due ? "Temporizador activo" : "Temporizador");
    });
  }
  function cancel() {
    player.stopAtEnd(false);
    clearTimeout(alarm);
    due = 0;
    update();
  }
  function expire() {
    cancel();
    if (player.state.remote) return;
    player.stopPreview();
    audio.pause();
    ui.toast("Temporizador terminado");
  }
  player.subscribe(st => {
    if (st.remote && due) {
      cancel();
      ui.toast("Temporizador cancelado al pasar a modo mando");
    }
  });
  function check() { if (due > 0 && Date.now() >= due) expire(); }
  audio.addEventListener("mk-slept", expire);
  audio.addEventListener("timeupdate", check);
  document.addEventListener("visibilitychange", check);
  buttons.forEach(b => b.onclick = () => {
    if (player.state.remote) return ui.toast("El temporizador solo está disponible al reproducir en este navegador");
    const { box, modal } = ui;
    box.innerHTML = `<div class="row between"><h2>Temporizador</h2>
      <button class="btn-icon" aria-label="Cerrar">${icon("close")}</button></div>
      <p class="muted">${due < 0 ? "Se parará al acabar el tema." : due ?
        "Quedan " + Math.ceil((due-Date.now())/60000) + " min." : "Pausa la música de este navegador."}</p>
      ${[15,30,60,-1,...(due?[0]:[])].map(m=>`<button class="side-action" data-min="${m}">
        ${m === -1 ? "Al terminar la canción" : m ? m + " minutos" : "Cancelar temporizador"}</button>`).join("")}`;
    modal.showModal();
    box.querySelector("button").onclick = () => modal.close();
    box.querySelectorAll("[data-min]").forEach(el => el.onclick = () => {
      const m = Number(el.dataset.min);
      cancel();
      modal.close();
      if (player.state.remote) return ui.toast("El temporizador solo está disponible al reproducir en este navegador");
      if (m === -1) { due = -1; player.stopAtEnd(true); }
      if (m > 0) { due = Date.now()+60000*m; alarm = setTimeout(expire,m*60000); }
      update();
      ui.toast(m ? "Temporizador activado" : "Temporizador cancelado");
    });
  });
}

async function compact(ui) {
  const pip = window.documentPictureInPicture;
  let win;
  try {
    win = pip ? await pip.requestWindow({width:380,height:150}) :
      window.open("about:blank","_blank","popup,width=380,height=155");
  } catch { /* avisar abajo */ }
  if (!win) return ui.toast("Permite ventanas emergentes para usar el mini reproductor");
  const doc = win.document;
  doc.title = "MusiKita";
  const css = doc.createElement("link");
  css.rel = "stylesheet";
  css.href = new URL("./view.css", import.meta.url).href;
  doc.head.append(css);
  doc.body.className = "compact-player";
  doc.body.innerHTML = `<img alt=""><section><b></b><small></small>
    <div><button aria-label="Anterior">${icon("prev")}</button><button></button>
    <button aria-label="Siguiente">${icon("next")}</button></div></section>`;
  const [prev, play, next] = doc.querySelectorAll("button");
  prev.onclick = player.prevTrack;
  play.onclick = player.togglePlay;
  next.onclick = player.nextTrack;
  function render(st) {
    if (win.closed) return;
    const current = st.queue[st.index];
    doc.querySelector("img").src = new URL(coverUrl(current?.coverArt,200), location.origin).href;
    doc.querySelector("b").textContent = current?.title || "MusiKita";
    doc.querySelector("small").textContent = current?.artist || "Sin reproducción";
    play.setAttribute("aria-label", st.playing ? "Pausar" : "Reproducir");
    play.innerHTML = icon(st.playing ? "pause" : "play");
  }
  const off = player.subscribe(render);
  render(player.state);
  const close = () => win.close();
  window.addEventListener("pagehide",close,{once:true});
  win.addEventListener("pagehide", () => { off(); window.removeEventListener("pagehide",close); },{once:true});
}

export function initListening(ui) {
  importPreviousQueue().catch(() => ui.toast("No se pudo importar la cola anterior de este navegador"));
  player.listeningHooks((...args) => archive(...args).catch(() => ui.toast("No se pudo guardar la cola anterior")), prefetch());
  sleepControls(ui);
  document.querySelectorAll("[data-compact]").forEach(b=>b.onclick=()=>compact(ui));
  const bar = document.querySelector(".player-bar");
  let start, suppress = 0;
  bar.addEventListener("touchstart",e=>{
    start = e.touches.length === 1 && !e.target.closest("input,button") ? e.touches[0] : null;
  },{passive:true});
  bar.addEventListener("touchend",e=>{
    if (!start || !matchMedia("(max-width:820px)").matches) return;
    const end = e.changedTouches[0];
    const x = end.clientX-start.clientX, y = end.clientY-start.clientY;
    start = null;
    if (y < -38 && -y > Math.abs(x)) ui.openNowPlaying();
    else if (Math.abs(x)>46 && Math.abs(x)>Math.abs(y)*1.3) {
      if (x<0) player.nextTrack();
      else if (player.state.index>0 && !player.state.remote) player.jumpTo(player.state.index-1);
      else player.prevTrack();
    } else return;
    suppress = performance.now()+450;
  },{passive:true});
  bar.addEventListener("click",e=>{ if (performance.now()<suppress) e.stopImmediatePropagation(); },true);
  window.addEventListener("pagehide",()=>{ if (player.state.queue.length) player.saveQueueState({ passive:true }); });
}

// Agrupar las retiradas de una misma lista permite deshacerlas antes de
// enviarlas de una sola vez. No se repite una escritura si falla la red.
const removals = new Map();

async function fingerprint(ids) {
  const snapshot = new TextEncoder().encode(JSON.stringify(ids));
  const hash = await crypto.subtle.digest("SHA-256", snapshot);
  return Array.from(new Uint8Array(hash), b=>b.toString(16).padStart(2,"0")).join("");
}

const reordersInFlight = new Set();

export function hasPendingRemoval(playlistId) {
  return removals.has(String(playlistId));
}

export async function reorderPlaylist(ui, playlistId, oldTracks, newTracks, { onApplied, onRevert, label = "Playlist reordenada", allowUndo = true } = {}) {
  const ident = String(playlistId);
  if (hasPendingRemoval(ident)) {
    ui.toast("Confirma o deshaz la retirada pendiente antes de reordenar");
    onRevert?.(oldTracks);
    return false;
  }
  if (reordersInFlight.has(ident)) {
    ui.toast("Espera a que se guarde el cambio anterior");
    onRevert?.(oldTracks);
    return false;
  }
  const oldIds = oldTracks.map((s) => String(s.id));
  const newIds = newTracks.map((s) => String(s.id));
  if (oldIds.length !== newIds.length || !oldIds.length) {
    onRevert?.(oldTracks);
    return false;
  }
  if (oldIds.every((id, i) => id === newIds[i])) return true;

  reordersInFlight.add(ident);
  try {
    const fp = await fingerprint(oldIds);
    await apiJson("/api/web/playlist/reordenar", {
      method: "POST",
      body: JSON.stringify({ playlistId: ident, fingerprint: fp, ids: newIds }),
    });
    onApplied?.(newTracks);
    ui.refreshPlaylists();
    if (allowUndo) {
      ui.toast(label, () => {
        void reorderPlaylist(ui, ident, newTracks, oldTracks, {
          onApplied,
          onRevert,
          label: "Orden anterior restaurado",
          allowUndo: false,
        });
      });
    } else {
      ui.toast(label);
    }
    return true;
  } catch (error) {
    ui.toast(error.message || "No se pudo reordenar la playlist");
    onRevert?.(oldTracks);
    if (location.hash === "#playlist/" + encodeURIComponent(ident)) {
      ui.navigate(location.hash);
    }
    return false;
  } finally {
    reordersInFlight.delete(ident);
  }
}

export function removeFromPlaylist(ui, playlistId, index, tracks) {
  const ident = String(playlistId);
  let group = removals.get(ident);
  if (!tracks[index]?.id || group?.busy) return ui.toast("Espera a que se actualice la playlist");
  const ids = tracks.map(s => String(s.id));
  if (group && (ids.length !== group.ids.length || ids.some((id,i)=>group.ids[i] !== id))) {
    return ui.toast("La lista ha cambiado. Cancela la retirada pendiente y vuelve a abrirla.");
  }
  if (!group) {
    const notice = document.createElement("div");
    notice.className = "undo-notice pending-list";
    notice.innerHTML = `<span></span><button>Deshacer</button><button>Quitar ya</button>`;
    document.getElementById("undo-stack").append(notice);
    group = { notice, ids, indexes:new Set(), busy:false };
    removals.set(ident, group);
    const [undo, now] = notice.querySelectorAll("button");
    const dismiss = () => {
      clearTimeout(group.timer);
      removals.delete(ident);
      notice.remove();
    };
    undo.onclick = dismiss;
    group.commit = async () => {
      if (group.busy || removals.get(ident) !== group) return;
      clearTimeout(group.timer);
      group.busy = undo.disabled = now.disabled = true;
      notice.textContent = "Actualizando la playlist…";
      try {
        const changes = Array.from(group.indexes, i => ({ index:i, id:group.ids[i] }));
        const body = { playlistId:ident, fingerprint:await fingerprint(group.ids), changes };
        await apiJson("/api/web/playlist/quitar", { method:"POST", body:JSON.stringify(body) });
        ui.toast(changes.length === 1 ? "Quitado de la playlist" : "Temas quitados de la playlist");
        ui.refreshPlaylists();
      } catch (error) {
        ui.toast(error.message || "No se pudo confirmar el cambio");
      } finally {
        dismiss();
        if (location.hash === "#playlist/" + encodeURIComponent(ident)) ui.navigate(location.hash);
      }
    };
    now.onclick = group.commit;
  }
  if (group.indexes.size >= 50) return ui.toast("Confirma el primer grupo de temas antes de continuar");
  group.indexes.add(index);
  const count = group.indexes.size;
  const text = count === 1 ? "Se quitará «"+tracks[index].title+"»" : "Se quitarán "+count+" temas";
  group.notice.querySelector("span").textContent = text+" en 8 s. Mantén abierta la pestaña.";
  clearTimeout(group.timer);
  group.timer = setTimeout(group.commit, 8000);
}
