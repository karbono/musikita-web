import { bindTools, renderLine, paintWords } from "./karaoke.js";
import { inspectCollection, newTracks } from "./insights.js";
import { getAuth, setAuth, clearAuth, restoreAuth, takeLegacyAccount, userKey, sub, ytm, coverUrl, conAuth, apiJson } from "./api.js";
import * as player from "./player.js";
import { icon, esc, mountRows, scrollToRow, retry, read, write, claveArtista, gustosArtistas, gustoArtistaHTML, paintArtistTaste } from "./widgets.js";
import { refreshStage, closeLook, coverButtons, currentLook, setLook } from "./stage.js";
import { guidePending, guideSeen, openGuide } from "./guide.js";
import { finishNotices, initFinish, setFinishNotices } from "./finish.js";
import { bindDragReorder, dragHandleHTML, moveItem } from "./reorder.js";
let atmosphere, THEME_PRESETS, SCENES, SKINS, plainSkin, scheduledSkin;
const FAMILIAS = [
  { label: "Mix general", value: "" },
  { label: "Rap y trap", value: "Rap y trap" },
  { label: "Urbano latino", value: "Urbano latino" },
  { label: "Tropical", value: "Tropical" },
  { label: "Flamenco y rumba", value: "Flamenco y rumba" },
  { label: "Pop", value: "Pop" },
  { label: "Rock", value: "Rock" },
  { label: "Electrónica", value: "Electronica" },
  { label: "Tranquila", value: "Tranquila" },
];

// Claves internas de genero (ytm-recomendar) -> nombre para mostrar.
const NOMBRES_GENERO = {
  reggaeton: "Reggaetón", rap: "Rap", trap: "Trap", salsa: "Salsa", merengue: "Merengue",
  bachata: "Bachata", cumbia: "Cumbia", flamenco: "Flamenco", pop: "Pop", rock: "Rock",
  indie: "Indie", punk: "Punk", metal: "Metal", electronica: "Electrónica", clasica: "Clásica",
  jazz: "Jazz", soul: "Soul y R&B", reggae: "Reggae", folk: "Folk", afrobeats: "Afrobeats",
  latino: "Latino", otros: "Otros",
};
function nombreGenero(g) {
  const k = String(g || "").trim().toLowerCase();
  if (!k) return "Otros";
  return NOMBRES_GENERO[k] || k.charAt(0).toUpperCase() + k.slice(1);
}

const ALBUM_SORTS = [
  { key: "newest", label: "Recientes" },
  { key: "frequent", label: "Más escuchados" },
  { key: "recent", label: "Recién escuchados" },
  { key: "alphabeticalByName", label: "A–Z" },
  { key: "alphabeticalByArtist", label: "Artista" },
  { key: "byYear", label: "Año" },
];

const mainEl = document.getElementById("main-view");
// Todos los carruseles de tarjetas comparten navegación visible y rueda horizontal.
function prepareRails() {
  mainEl.querySelectorAll(".rail:not([data-rail-ready])").forEach((rail) => {
    rail.dataset.railReady = "1";
    const header = rail.parentElement?.querySelector(":scope > .section-head");
    if (!header) return;
    const controls = document.createElement("div");
    controls.className = "rail-controls";
    controls.innerHTML = '<button type="button" class="rail-arrow" aria-label="Desplazar a la izquierda">‹</button><button type="button" class="rail-arrow" aria-label="Desplazar a la derecha">›</button>';
    header.append(controls);
    const [left, right] = controls.querySelectorAll("button");
    const update = () => {
      const max = rail.scrollWidth - rail.clientWidth;
      controls.hidden = max < 2;
      left.disabled = rail.scrollLeft <= 1;
      right.disabled = rail.scrollLeft >= max - 1;
    };
    left.onclick = () => rail.scrollBy({ left: -rail.clientWidth * .8, behavior: "smooth" });
    right.onclick = () => rail.scrollBy({ left: rail.clientWidth * .8, behavior: "smooth" });
    rail.addEventListener("scroll", update, { passive: true });
    rail.addEventListener("wheel", (event) => {
      if (Math.abs(event.deltaY) <= Math.abs(event.deltaX)) return;
      const max = rail.scrollWidth - rail.clientWidth;
      const next = Math.max(0, Math.min(max, rail.scrollLeft + event.deltaY));
      if (Math.abs(next - rail.scrollLeft) < 1) return;
      event.preventDefault();
      rail.scrollLeft = next;
    }, { passive: false });
    new ResizeObserver(update).observe(rail);
    requestAnimationFrame(update);
  });
}
let railsScheduled = false;
new MutationObserver(() => {
  if (railsScheduled) return;
  railsScheduled = true;
  requestAnimationFrame(() => { railsScheduled = false; prepareRails(); });
}).observe(mainEl, { childList: true, subtree: true });
const queueDrawer = document.getElementById("queue-drawer");
const lyricsDrawer = document.getElementById("lyrics-drawer");
const lyricsBody = document.getElementById("lyrics-body");
const lyricsMeta = document.getElementById("lyrics-meta");
const modalDialog = document.getElementById("modal-dialog");
const modalBody = document.getElementById("modal-body");
const loginDialog = document.getElementById("login-dialog");
const toastEl = document.getElementById("toast");
const audioMainEl = document.getElementById("audio-main");

const lyricsCache = new Map();
let activeLyricState = { songId: "", lines: [], sync: false, activeIdx: -1 };
let lastAtmosphereTrackId = "";
window.addEventListener("musiquita:ambient-image", (e) => {
  const bd = document.getElementById("np-backdrop");
  if (bd && e.detail?.scene === "artista" && e.detail.url) bd.src = e.detail.url;
});

function findActiveLyricIndex(lines, currentMs) {
  if (!lines || !lines.length) return -1;
  let idx = -1;
  for (let i = 0; i < lines.length; i++) {
    const t = lines[i].t;
    if (t !== null && t !== undefined && t <= currentMs + 150) idx = i;
    else if (t !== null && t !== undefined && t > currentMs + 150) break;
  }
  return idx;
}

const lyricUserScrollUntil = new WeakMap();

function markLyricUserScroll(container) {
  if (container) lyricUserScrollUntil.set(container, Date.now() + 5000);
}

function isLyricAutoScrollPaused(container) {
  return (lyricUserScrollUntil.get(container) || 0) > Date.now();
}

function scrollContainerToEl(container, el, immediate = false) {
  if (!container || !el || container.offsetParent === null) return;
  const cRect = container.getBoundingClientRect();
  const eRect = el.getBoundingClientRect();
  const targetTop = Math.max(
    0,
    container.scrollTop + (eRect.top - cRect.top) - container.clientHeight / 2 + eRect.height / 2
  );
  container.scrollTo({ top: targetTop, behavior: immediate ? "instant" : "smooth" });
}

function updateActiveLyricLine(forceScroll = false) {
  const curSec = player.currentSeconds();
  const curMs = curSec * 1000 - lyricDelay;
  const dur = player.durationSeconds();
  const npOpen = npView && !npView.classList.contains("hidden");
  if (lyricsDrawer.classList.contains("hidden") && !npOpen) return;
  const containers = [lyricsBody, npLyricsBody].filter(Boolean);
  if (forceScroll) containers.forEach((container) => lyricUserScrollUntil.delete(container));
  if (!activeLyricState.sync) {
    if (!activeLyricState.lines.length || dur <= 0) return;
    const ratio = Math.max(0, Math.min(1, (curSec - 5) / Math.max(dur - 10, 1)));
    for (const container of containers) {
      if (container.offsetParent === null || isLyricAutoScrollPaused(container)) continue;
      const maxScroll = container.scrollHeight - container.clientHeight;
      if (maxScroll <= 0) continue;
      const targetTop = Math.round(ratio * maxScroll);
      if (Math.abs(container.scrollTop - targetTop) > 4) {
        container.scrollTo({ top: targetTop, behavior: forceScroll ? "instant" : "smooth" });
      }
    }
    return;
  }
  const idx = findActiveLyricIndex(activeLyricState.lines, curMs);
  if (idx === activeLyricState.activeIdx && !forceScroll) {
    if (activeLyricState.words) paintWords(containers,curMs);
    return;
  }
  activeLyricState.activeIdx = idx;
  for (const container of containers) {
    const rows = container.querySelectorAll("[data-lyric-idx]");
    rows.forEach((el, i) => {
      const isAct = i === idx;
      el.classList.toggle("active", isAct);
      if (isAct && !isLyricAutoScrollPaused(container)) {
        scrollContainerToEl(container, el, forceScroll);
      }
    });
  }
  if (activeLyricState.words) paintWords(containers,curMs);
}

audioMainEl?.addEventListener("timeupdate", () => updateActiveLyricLine());
audioMainEl?.addEventListener("seeked", () => updateActiveLyricLine(true));
setInterval(() => { if (player.state.remote) updateActiveLyricLine(); }, 500);

const npView = document.getElementById("now-playing-view");
const npLyricsBody = document.getElementById("np-lyrics-body");
for (const box of [lyricsBody, npLyricsBody]) {
  if (!box) continue;
  box.addEventListener("wheel", () => markLyricUserScroll(box), { passive: true });
  box.addEventListener("touchstart", () => markLyricUserScroll(box), { passive: true });
  box.addEventListener("touchmove", () => markLyricUserScroll(box), { passive: true });
}
const npQueueList = document.getElementById("np-queue-list");
let lastNpCoverSrc = "";
let lastNpQueueSig = "";

// Positive delay shows a line later. Apply the inverse transform when seeking.
let lyricDelay = 0;
const delayKey = () => userKey("mk-lyrics:" + encodeURIComponent(activeLyricState.songId));
function adjustLyrics(step) {
  lyricDelay = step === 0 ? 0 : Math.max(-10000, Math.min(10000, lyricDelay + step));
  if (!write(delayKey(), lyricDelay)) toast("El ajuste solo se aplicará durante esta escucha");
  for (const label of document.querySelectorAll(".lyrics-delay output")) label.textContent = delayLabel();
  for (const box of [lyricsBody, npLyricsBody]) markLyricUserScroll(box);
  activeLyricState.activeIdx = -2;
  updateActiveLyricLine();
}
function delayLabel() {
  const sign = lyricDelay > 0 ? "+" : "";
  return sign + (lyricDelay / 1000).toFixed(2).replace(".", ",") + " s";
}

let lyricsRequest = 0;
const localLyrics = new Map();
const sourceKey = id => userKey("mk-source:" + encodeURIComponent(id));
function paintLyricsHTML(htmlText, isSync = false, track = null, source = "auto") {
  const saved = isSync ? read(delayKey(), 0) : 0;
  lyricDelay = Number.isInteger(saved) && Math.abs(saved) <= 10000 ? saved : 0;
  for (const box of [lyricsBody, npLyricsBody]) {
    if (!box) continue;
    box.innerHTML = htmlText;
    if (track) bindTools(box, {
      source, toast, hasMetadata:Boolean(track.artist && track.title),
      change(next) {
        localLyrics.delete(track.id);
        write(sourceKey(track.id),next);
        loadLyricsForTrack(track,true,next);
      },
      file(lineas) {
        localLyrics.set(track.id,{ lineas, sincronizada:true, fuente:"LRC" });
        loadLyricsForTrack(track,true,"local");
      },
    });
    if (isSync) {
      box.insertAdjacentHTML("afterbegin", `<details class="lyrics-delay">
        <summary>Ajustar sincronía · <output>${delayLabel()}</output></summary>
        <div>
          <button class="btn-sm" data-shift="-250">Antes</button>
          <button class="btn-sm" data-shift="0">Restablecer</button>
          <button class="btn-sm" data-shift="250">Después</button>
        </div>
      </details>`);
      for (const button of box.querySelectorAll("[data-shift]")) {
        button.onclick = () => adjustLyrics(Number(button.dataset.shift));
      }
      box.querySelectorAll("[data-lyric-ms]").forEach((btn) => {
        btn.addEventListener("click", () => {
          player.seekSeconds(Math.max(0, (Number(btn.dataset.lyricMs) + lyricDelay) / 1000));
        });
      });
    }
  }
}

// El servidor está alineando el audio del fichero (bajado del videoclip) con la pista del
// disco: cuando acaba, se cambian solo los tiempos de las líneas ya pintadas, sin repintar.
// Intervalo creciente (5 s hasta 20 s) durante unos 6 min, mientras siga sonando la pista.
const AJUSTE_LETRA_MAX = 24;
let ajusteLetraGen = 0;
function reintentarAjusteLetra(track, params, intento, gen = ++ajusteLetraGen) {
  if (intento >= AJUSTE_LETRA_MAX) return;
  const espera = Math.min(5000 * 1.25 ** intento, 20000);
  setTimeout(async () => {
    if (gen !== ajusteLetraGen || activeLyricState.songId !== track.id) return;
    let data;
    try {
      data = await ytm.letra(params);
    } catch {
      return reintentarAjusteLetra(track, params, intento + 1, gen);
    }
    if (gen !== ajusteLetraGen || activeLyricState.songId !== track.id) return;
    if (data?.ajuste === "pendiente") return reintentarAjusteLetra(track, params, intento + 1, gen);
    const lineas = data?.lineas || [];
    if (!data?.sincronizada) return;
    if (!params.fuente && !data.ajuste) lyricsCache.set(track.id, data);
    const viejas = activeLyricState.lines;
    if (lineas.length !== viejas.length || lineas.some((l, i) => l.texto !== viejas[i].texto)) {
      // otra versión de la letra: se repinta entera con la definitiva
      if (!data.ajuste) loadLyricsForTrack(track,true);
      return;
    }
    activeLyricState.lines = lineas;
    activeLyricState.activeIdx = -1;
    for (const el of document.querySelectorAll("[data-lyric-idx]")) {
      const l = lineas[Number(el.dataset.lyricIdx)];
      if (l) {
        el.dataset.lyricMs = String(Number(l.t) || 0);
        const translation = el.querySelector(".lyric-translation");
        el.innerHTML = renderLine(l,Number(data.ajuste_ms)||0,esc);
        if (translation) el.append(translation);
      }
    }
    updateActiveLyricLine();
  }, espera);
}

async function loadLyricsForTrack(track, force=false, override=null) {
  if (!force && track?.id && activeLyricState.songId === track.id) return;
  const request = ++lyricsRequest;
  ++ajusteLetraGen;
  if (!track?.id) {
    activeLyricState = { songId: "", lines: [], sync: false, activeIdx: -1 };
    lyricsMeta.textContent = "Sin reproducción";
    paintLyricsHTML(`<div class="empty-state">Reproduce una canción para ver su letra</div>`);
    return;
  }

  activeLyricState = { songId: track.id, lines: [], sync: false, activeIdx: -1 };
  lyricsMeta.textContent = `${track.title} — ${track.artist || ""}`;
  paintLyricsHTML(`<div class="empty-state">Buscando letra...</div>`);

  const preference = override || read(sourceKey(track.id),"auto");
  const source = localLyrics.has(track.id) ? "local" :
    preference === "navidrome" || (track.artist && track.title && ["ytmusic","lrclib"].includes(preference)) ? preference : "auto";
  try {
    let data = localLyrics.get(track.id) || (source === "auto" && lyricsCache.get(track.id));
    if (!data) {
      const params = player.paramsLetra(track);
      if (!params) {
        paintLyricsHTML(`<div class="empty-state">Sin letra disponible para este tema</div>`, false, track, source);
        return;
      }
      if (source !== "auto") params.fuente = source;
      data = await ytm.letra(params);
      if (request !== lyricsRequest) return;
      // con el ajuste de tiempos aún calculándose no se guarda: se vuelve a pedir en unos segundos
      if (data?.ajuste === "pendiente") reintentarAjusteLetra(track, params, 0);
      else if (source === "auto" && !data?.ajuste) lyricsCache.set(track.id, data);   // "error": se pide de nuevo la próxima vez
    }
    const lineas = data?.lineas || [];
    if (!lineas.length) {
      paintLyricsHTML(`<div class="empty-state">Sin letra disponible para este tema</div>`, false, track, source);
      return;
    }
    const isSync = Boolean(data.sincronizada);
    activeLyricState.lines = lineas;
    activeLyricState.sync = isSync;
    activeLyricState.words = lineas.some(l=>String(l.texto).includes("<"));
    const fuente = data.fuente ? ` · ${data.fuente}` : "";
    lyricsMeta.textContent = `${track.title}${fuente}${isSync ? "" : " · sin tiempos"}`;
    if (isSync) {
      const htmlLines = `<div class="lyrics-lines">${lineas
        .map(
          (l, i) =>
            `<button class="lyric-line sync" data-lyric-idx="${i}" data-lyric-ms="${Number(l.t) || 0}">${renderLine(l,Number(data.ajuste_ms)||0,esc)}</button>`
        )
        .join("")}</div>`;
      paintLyricsHTML(htmlLines, true, track, source);
      updateActiveLyricLine();
    } else {
      paintLyricsHTML(`<div class="lyrics-plain">${esc(data.plano || lineas.map((l) => l.texto).join("\n"))}</div>`, false, track, source);
    }
  } catch {
    if (request === lyricsRequest) {
      paintLyricsHTML(`<div class="empty-state">No se pudo cargar la letra</div>`,false,track,source);
    }
  }
}

function canShowDualDrawers() {
  return window.innerWidth >= 1360;
}

matchMedia("(min-width:1360px)").addEventListener("change", (ev) => {
  if (!ev.matches && !queueDrawer.classList.contains("hidden") && !lyricsDrawer.classList.contains("hidden")) {
    lyricsDrawer.classList.add("hidden");
    document.getElementById("btn-lyrics")?.classList.remove("active");
  }
});

function toggleLyricsDrawer() {
  const opening = lyricsDrawer.classList.contains("hidden");
  if (opening && !canShowDualDrawers()) {
    queueDrawer.classList.add("hidden");
    document.getElementById("btn-queue")?.classList.remove("active");
  }
  lyricsDrawer.classList.toggle("hidden", !opening);
  document.getElementById("btn-lyrics")?.classList.toggle("active", opening);
  if (opening) {
    loadLyricsForTrack(player.state.queue[player.state.index]);
  }
}

// Fallback for browsers without <dialog closedby="any"> support (modern-web-guidance: light-dismiss-a-dialog)
if (!("closedBy" in HTMLDialogElement.prototype)) {
  modalDialog.addEventListener("click", (event) => {
    if (event.target !== modalDialog) return;
    const rect = modalDialog.getBoundingClientRect();
    const isDialogContent =
      rect.top <= event.clientY &&
      event.clientY <= rect.top + rect.height &&
      rect.left <= event.clientX &&
      event.clientX <= rect.left + rect.width;
    if (isDialogContent) return;
    modalDialog.close();
  });
}

let toastTimer = null;
function toast(msg, undo) {
  if (typeof undo === "function") {
    const item = document.createElement("div");
    item.className = "undo-notice";
    item.innerHTML = `<span>${esc(msg)}</span><button>Deshacer</button>`;
    document.getElementById("undo-stack").append(item);
    const timer = setTimeout(()=>item.remove(),8000);
    item.querySelector("button").onclick = () => { clearTimeout(timer); item.remove(); undo(); };
    return;
  }
  toastEl.textContent = msg;
  toastEl.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toastEl.classList.add("hidden"), 2800);
}
player.setToastHandler(toast);
player.setAfterPreviewPlay(openNowPlaying);

function formatTotalDuration(totalSec) {
  const s = Math.max(0, Math.floor(Number(totalSec) || 0));
  if (!s) return "";
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (h > 0) return `${h} h ${m} min`;
  return `${Math.max(1, m)} min`;
}

// Estado de navegación
let currentTab = "home";
let library;
let routeController;
let searchFocus = false;
let ytState = { q: "", data: null, pageAlbums: 0, pageSongs: 0 };
let discoverCache = null;

// --- Player bar & Queue UI sync (actualización in-place sin recrear nodos) ---
let lastCoverSrc = "";
let lastQueueSig = "";

function renderPlayerBar(st) {
  player.renderProgress();
  const track = st.queue[st.index];
  const titleEl = document.getElementById("p-title");
  const artistEl = document.getElementById("p-artist");
  const coverEl = document.getElementById("p-cover");
  const playBtn = document.getElementById("btn-play");
  const shufBtn = document.getElementById("btn-shuffle");
  const repBtn = document.getElementById("btn-repeat");
  const likeBtn = document.getElementById("btn-like");
  const muteBtn = document.getElementById("btn-mute");
  const previewPill = document.getElementById("preview-pill");
  const previewText = document.getElementById("preview-text");

  if (track) {
    titleEl.textContent = track.title || "—";
    artistEl.textContent = conAnio(track.artist || "—", track.year);
    const src = coverUrl(track.coverArt || track.albumId, 160);
    if (src !== lastCoverSrc) {
      lastCoverSrc = src;
      coverEl.src = src;
    }
    const liked = Boolean(track.starred) || player.getTrackGusto(track) === "like";
    likeBtn.classList.toggle("active", liked);
    likeBtn.setAttribute("aria-label", liked ? "Quitar me gusta" : "Me gusta");
  } else {
    titleEl.textContent = "Sin reproducción";
    artistEl.textContent = "—";
    if (lastCoverSrc !== "/static/icon.svg") {
      lastCoverSrc = "/static/icon.svg";
      coverEl.src = "/static/icon.svg";
    }
    likeBtn.classList.remove("active");
    likeBtn.setAttribute("aria-label", "Me gusta");
  }

  playBtn.classList.toggle("is-playing", Boolean(st.playing));
  playBtn.setAttribute("aria-label", st.playing ? "Pausar" : "Reproducir");
  shufBtn.classList.toggle("active", st.shuffle);
  repBtn.classList.toggle("active", st.repeat !== "off");
  repBtn.classList.toggle("is-repeat-one", st.repeat === "one");
  repBtn.title = st.repeat === "one" ? "Repetir una" : st.repeat === "all" ? "Repetir todas" : "Repetir";

  if (muteBtn) {
    const isMuted = st.muted || (st.settings.volume ?? 1) === 0;
    muteBtn.classList.toggle("is-muted", isMuted);
    muteBtn.classList.toggle("active", isMuted);
  }

  // Sincronizar chips Mix It Up en Inicio si están visibles
  mainEl.querySelectorAll("[data-mix]").forEach((chip) => {
    chip.classList.toggle("active", st.mode === "mixup" && st.mixupFamily === chip.dataset.mix);
  });

  if (st.preview) {
    previewPill.classList.remove("hidden");
    previewText.textContent = `Adelanto: ${st.preview.title}`;
  } else {
    previewPill.classList.add("hidden");
  }

  const curId = track?.id || "";
  mainEl.querySelectorAll("[data-song-id]").forEach((row) => {
    row.classList.toggle("playing", row.dataset.songId === curId);
  });

  document.body.classList.toggle("is-playing", Boolean(st.playing));
  atmosphere.setPlaying(st.playing);
  const trackCoverUrl = track ? coverUrl(track.coverArt || track.albumId || track.id, 300) : "";
  if ((track?.id || "") !== lastAtmosphereTrackId) {
    lastAtmosphereTrackId = track?.id || "";
    atmosphere.onTrackChange(
      track,
      trackCoverUrl,
      track ? coverUrl(track.coverArt || track.albumId || track.id, 800) : ""
    );
  }
  if (!lyricsDrawer.classList.contains("hidden") || (npView && !npView.classList.contains("hidden"))) {
    loadLyricsForTrack(track);
  }

  renderNowPlaying(st);
  renderQueueDrawer(st);
}

function renderNowPlaying(st) {
  if (!npView || npView.classList.contains("hidden")) return;
  const track = st.queue[st.index];
  const npCover = document.getElementById("np-cover");
  const npBackdrop = document.getElementById("np-backdrop");
  const npTitle = document.getElementById("np-title");
  const npArtBtn = document.getElementById("np-artist-btn");
  const npAlbBtn = document.getElementById("np-album-btn");
  const npCtx = document.getElementById("np-context");
  const npPlay = document.getElementById("np-play");
  const npShuf = document.getElementById("np-shuffle");
  const npRep = document.getElementById("np-repeat");
  const npLike = document.getElementById("np-like");

  document.getElementById("np-note").textContent = track?.title || "MusiKita";
  if (track) {
    npTitle.textContent = track.title || "—";
    npArtBtn.textContent = conAnio(track.artist || "—", track.year);
    npArtBtn.title = track.artist || "";
    npArtBtn.disabled = !track.artistId;
    if (track.album) {
      npAlbBtn.textContent = track.album;
      npAlbBtn.title = track.album;
      npAlbBtn.classList.remove("hidden");
      npAlbBtn.disabled = !track.albumId;
    } else {
      npAlbBtn.classList.add("hidden");
    }
    const bigSrc = coverUrl(track.coverArt || track.albumId || track.id, 600);
    if (bigSrc !== lastNpCoverSrc) {
      lastNpCoverSrc = bigSrc;
      npCover.src = bigSrc;
      npBackdrop.src = bigSrc;
    }
    const liked = Boolean(track.starred) || player.getTrackGusto(track) === "like";
    npLike?.classList.toggle("active", liked);
  } else {
    npTitle.textContent = "Sin reproducción";
    npArtBtn.textContent = "—";
    npArtBtn.title = "";
    npAlbBtn.classList.add("hidden");
    if (lastNpCoverSrc !== "/static/icon.svg") {
      lastNpCoverSrc = "/static/icon.svg";
      npCover.src = "/static/icon.svg";
      npBackdrop.src = "/static/icon.svg";
    }
    npLike?.classList.remove("active");
  }

  npCtx.textContent =
    st.remote
      ? `Sonando en ${st.remote.nombre || "otro dispositivo"}`
      : st.mode === "radio"
      ? `Radio · ${st.radioSeed?.artist || "Automática"}`
      : st.mode === "mixup"
      ? `Mezcla · ${st.mixupFamily || "General"}`
      : "Reproduciendo ahora";

  const radioButton = document.getElementById("np-radio");
  const preparing = player.preparingRadio();
  radioButton.disabled = !track || Boolean(st.remote) || preparing;
  document.getElementById("np-radio-label").textContent = preparing ? "Preparando…" :
    st.mode === "radio" ? "Ver radio" : "Crear radio";
  radioButton.title = st.remote ? "Control desde otro dispositivo" : st.mode === "radio"
    ? "Ver la cola de la radio actual" : "Añadir canciones parecidas al final de la cola";
  npPlay?.classList.toggle("is-playing", Boolean(st.playing));
  npShuf?.classList.toggle("active", st.shuffle);
  npRep?.classList.toggle("active", st.repeat !== "off");
  npRep?.classList.toggle("is-repeat-one", st.repeat === "one");

  player.renderProgress();
  npLike?.setAttribute("aria-pressed", String(npLike.classList.contains("active")));

  if (npQueueList) {
    if (!st.queue.length) {
      lastNpQueueSig = "";
      npQueueList.innerHTML = `<div class="empty-state">Cola vacía</div>`;
    } else {
      queueRows(npQueueList, st, true, false);
    }
  }
}

function queueRows(root, st, np, scroll) {
  const idxAttr = np ? "data-np-qidx" : "data-qidx";
  const sig = st.queue.map(t => [t.id,t.title,t.artist,t.year].join("·")).join("|");
  const same = sig === (np ? lastNpQueueSig : lastQueueSig);
  if (np) lastNpQueueSig = sig; else lastQueueSig = sig;
  if (same && root.querySelector("[" + idxAttr + "]")) {
    root.querySelectorAll("[" + idxAttr + "]").forEach(r=>r.classList.toggle("playing",Number(r.getAttribute(idxAttr)) === st.index));
    if (scroll) scrollToRow(root,st.index);
  } else {
    mountRows(root,st.queue,(t,i)=>`
      <div class="track-row compact reorderable ${i===st.index?"playing":""}" ${idxAttr}="${i}">
        ${dragHandleHTML(i, t.title)}
        <img class="track-thumb" src="${esc(coverUrl(t.coverArt || t.albumId,100))}" alt="" loading="lazy">
        <button class="track-info" data-qplay="${i}">
          <div class="track-title truncate">${esc(t.title)}</div>
          <div class="track-sub truncate">${esc(conAnio(t.artist, t.year))} · ${player.formatTime(t.duration)}</div>
        </button>
        <button class="btn-icon" data-qdel="${i}" aria-label="Quitar ${esc(t.title)} de la cola">${icon("close",16)}</button>
      </div>`, container => {
        container.querySelectorAll("[data-qplay]").forEach(b=>b.onclick=()=>player.jumpTo(Number(b.dataset.qplay)));
        container.querySelectorAll("[data-qdel]").forEach(b=>b.onclick=()=>player.removeFromQueue(Number(b.dataset.qdel)));
      },{index:scroll ? st.index : -1,height:60});
    bindDragReorder(root, {
      rowSelector: `[${idxAttr}]`,
      idxAttr,
      canStart: () => !player.state.remote,
      onMove: (from, to) => player.moveQueueItem(from, to),
    });
  }
  if (scroll) root.querySelector(".playing")?.scrollIntoView({block:"nearest"});
}

const roomButton = document.getElementById("np-room");
function roomMode(on) {
  npView.classList.toggle("room",on);
  roomButton.setAttribute("aria-pressed",String(on));
}
roomButton.onclick = async () => {
  const on = !npView.classList.contains("room");
  roomMode(on);
  try {
    if (on && document.fullscreenEnabled) await npView.requestFullscreen();
    else if (!on && document.fullscreenElement === npView) await document.exitFullscreen();
  } catch { /* El diseño de salón también funciona dentro de la ventana. */ }
};
document.addEventListener("fullscreenchange",()=>{
  if (!document.fullscreenElement) roomMode(false);
});

function openNowPlaying() {
  if (!npView) return;
  npView.classList.remove("hidden");
  refreshStage();
  import("./videoclip.js").then(({ initVideoclip }) => initVideoclip({ toast }))
    .catch(() => toast("No se pudo cargar el vídeo"));
  document.getElementById("btn-now-playing")?.classList.add("active");
  if (!matchMedia("(max-width:820px)").matches) {
    let savedTab = "lyrics";
    try { savedTab = read(userKey("mk-np-side-tab"), "lyrics") || "lyrics"; } catch { /* opcional */ }
    applyNpSideTab(savedTab, { persist: false });
  }
  loadLyricsForTrack(player.state.queue[player.state.index]);
  renderNowPlaying(player.state);
  updateActiveLyricLine(true);
}

function closeNowPlaying() {
  if (!npView) return;
  if (document.fullscreenElement === npView || npView.contains(document.fullscreenElement)) {
    document.exitFullscreen().catch(()=>{});
  }
  roomMode(false);
  closeLook();
  npView.classList.add("hidden");
  document.getElementById("btn-now-playing")?.classList.remove("active");
}

function toggleNowPlaying() {
  if (!npView) return;
  if (npView.classList.contains("hidden")) openNowPlaying();
  else closeNowPlaying();
}

function renderQueueDrawer(st, { scrollToActive = false } = {}) {
  if (queueDrawer.classList.contains("hidden")) return;
  const listEl = document.getElementById("queue-list");
  const modeLabel = document.getElementById("queue-mode-label");
  const radioStatusEl = document.getElementById("queue-radio-status");
  const saveRadioBtn = document.getElementById("btn-save-radio");
  const qShufBtn = document.getElementById("btn-q-shuffle");
  const qRepBtn = document.getElementById("btn-q-repeat");

  if (qShufBtn) qShufBtn.classList.toggle("active", st.shuffle);
  if (qRepBtn) {
    qRepBtn.classList.toggle("active", st.repeat !== "off");
    qRepBtn.textContent = st.repeat === "one" ? "↻¹" : "↻";
  }

  const remSec = st.queue
    .slice(Math.max(0, st.index))
    .reduce((acc, t) => acc + (Number(t.duration) || 0), 0);
  const durStr = formatTotalDuration(remSec);
  const durSuffix = durStr ? ` · ${durStr}` : "";

  modeLabel.textContent =
    st.mode === "radio"
      ? `Radio automática (${st.queue.length})${durSuffix}`
      : st.mode === "mixup"
      ? `Mezcla · ${st.mixupFamily || "General"} (${st.queue.length})${durSuffix}`
      : `${st.queue.length} temas${durSuffix}`;

  if (st.radioStatus) {
    radioStatusEl.textContent = st.radioStatus;
    radioStatusEl.classList.remove("hidden");
  } else {
    radioStatusEl.classList.add("hidden");
  }

  saveRadioBtn.classList.toggle("hidden", !(st.queue.length > 0 && !st.radioSaved));

  if (!st.queue.length) {
    lastQueueSig = "";
    listEl.innerHTML = `<div class="empty-state">Cola vacía</div>`;
    return;
  }

  queueRows(listEl, st, false, scrollToActive);
}

player.subscribe(renderPlayerBar);

// --- Nav & Controls ---
function setActiveNav(tab) {
  currentTab = tab;
  document.querySelectorAll(".nav-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tab);
  });
}

document.querySelectorAll(".nav-btn").forEach((btn) => {
  btn.addEventListener("click", () => navigate(`#${btn.dataset.tab}`));
});

document.getElementById("btn-play").addEventListener("click", player.togglePlay);
document.getElementById("btn-next").addEventListener("click", player.nextTrack);
document.getElementById("btn-prev").addEventListener("click", player.prevTrack);
document.getElementById("btn-shuffle").addEventListener("click", player.toggleShuffle);
document.getElementById("btn-repeat").addEventListener("click", player.cycleRepeat);
document.getElementById("btn-q-shuffle")?.addEventListener("click", player.toggleShuffle);
document.getElementById("btn-q-repeat")?.addEventListener("click", player.cycleRepeat);
document.getElementById("btn-like").addEventListener("click", player.toggleLikeCurrent);
document.getElementById("btn-dislike").addEventListener("click", player.dislikeCurrent);
document.getElementById("btn-mute")?.addEventListener("click", player.toggleMute);
document.getElementById("btn-radio-preview")?.addEventListener("click", () => {
  void player.startRadioFromPreview();
});
document.getElementById("btn-stop-preview").addEventListener("click", player.stopPreview);

const seekBar = document.getElementById("seek-bar");
player.syncSliderValue(seekBar);
seekBar.addEventListener("pointerdown", () => player.setDraggingSeek(true));
seekBar.addEventListener("touchstart", () => player.setDraggingSeek(true), { passive: true });
// soltar sin mover no dispara "change": sin esto la barra se quedaba congelada
for (const ev of ["pointerup", "pointercancel", "touchend", "touchcancel", "lostpointercapture", "blur"]) seekBar.addEventListener(ev, () => setTimeout(() => player.setDraggingSeek(false), 0));
seekBar.addEventListener("input", (e) => {
  player.previewSeekFraction(Number(e.target.value) / 1000);
});
seekBar.addEventListener("change", (e) => {
  player.seekFraction(Number(e.target.value) / 1000);
  updateActiveLyricLine(true);
});

const volBar = document.getElementById("vol-bar");
volBar.value = String(player.state.settings.volume ?? 1);
player.syncSliderValue(volBar);
volBar.addEventListener("input", (e) => player.setVolume(e.target.value));
const npVolBar = document.getElementById("np-vol-bar");
if (npVolBar) {
  npVolBar.value = volBar.value;
  player.syncSliderValue(npVolBar);
  npVolBar.addEventListener("input", (e) => player.setVolume(e.target.value));
}

function openQueueDrawer({ onlyDesktop = false } = {}) {
  if (onlyDesktop && window.innerWidth <= 820) return;
  if (npView && !npView.classList.contains("hidden")) {
    if (matchMedia("(max-width:820px)").matches) {
      document.querySelector('[data-np-mob-tab="queue"]')?.click();
      return;
    }
    const side = npView.querySelector(".np-side");
    if (side?.classList.contains("split") && window.innerWidth >= 960) return;
    applyNpSideTab("queue");
    return;
  }
  if (!canShowDualDrawers()) {
    lyricsDrawer.classList.add("hidden");
    document.getElementById("btn-lyrics")?.classList.remove("active");
  }
  queueDrawer.classList.remove("hidden");
  document.getElementById("btn-queue")?.classList.add("active");
  renderQueueDrawer(player.state, { scrollToActive: true });
}

document.getElementById("btn-queue").addEventListener("click", () => {
  const opening = queueDrawer.classList.contains("hidden");
  if (opening) openQueueDrawer();
  else {
    queueDrawer.classList.add("hidden");
    document.getElementById("btn-queue")?.classList.remove("active");
  }
});
document.getElementById("btn-close-queue").addEventListener("click", () => {
  queueDrawer.classList.add("hidden");
  document.getElementById("btn-queue")?.classList.remove("active");
});
document.getElementById("btn-lyrics")?.addEventListener("click", toggleLyricsDrawer);
document.getElementById("btn-close-lyrics")?.addEventListener("click", () => {
  lyricsDrawer.classList.add("hidden");
  document.getElementById("btn-lyrics")?.classList.remove("active");
});
document.getElementById("btn-user-pill")?.addEventListener("click", () => openSettingsModal({ tab: "cuenta" }));
document.getElementById("btn-now-playing")?.addEventListener("click", toggleNowPlaying);
document.getElementById("btn-close-np")?.addEventListener("click", closeNowPlaying);

function quickSearch() {
  const box = document.getElementById("yt-input");
  if (box) { box.focus(); box.select(); return; }
  searchFocus = true;
  navigate("#yt");
}
document.getElementById("btn-quick-search")?.addEventListener("click", quickSearch);

async function refreshSidebarPlaylists() {
  const listEl = document.getElementById("sidebar-playlists");
  if (!listEl) return;
  try {
    const pls = await sub.playlists();
    if (!pls.length) {
      listEl.innerHTML = `<div class="muted small" style="padding:4px 10px">Sin playlists</div>`;
      return;
    }
    listEl.querySelectorAll(":scope > :not([data-sb-pl])").forEach((n) => n.remove());
    const existing = new Map([...listEl.querySelectorAll("[data-sb-pl]")].map((n) => [n.dataset.sbPl, n]));
    let prev = null;
    pls.forEach((p) => {
      let btn = existing.get(String(p.id));
      existing.delete(String(p.id));
      if (!btn) {
        btn = document.createElement("button");
        btn.className = "sb-pl-item";
        btn.dataset.sbPl = p.id;
        btn.innerHTML = `<img src="${esc(coverUrl(p.coverArt || p.id, 80))}" alt="" loading="lazy"><span class="truncate"></span><span class="muted small"></span>`;
        btn.addEventListener("click", () => navigate(`#playlist/${encodeURIComponent(btn.dataset.sbPl)}`));
        btn.addEventListener("contextmenu", (e) => {
          e.preventDefault();
          confirmDeletePlaylist(btn.dataset.sbPl, btn.title);
        });
        // Pulsación larga (~500 ms) para móvil
        let lpTimer = null;
        let lpFired = false;
        const lpCancel = () => clearTimeout(lpTimer);
        btn.addEventListener("touchstart", () => {
          lpFired = false;
          lpTimer = setTimeout(() => {
            lpFired = true;
            confirmDeletePlaylist(btn.dataset.sbPl, btn.title);
          }, 500);
        }, { passive: true });
        ["touchend", "touchmove", "touchcancel"].forEach((ev) => btn.addEventListener(ev, lpCancel, { passive: true }));
        btn.addEventListener("click", (e) => {
          if (lpFired) {
            e.stopImmediatePropagation();
            lpFired = false;
          }
        }, true);
      }
      btn.title = p.name;
      btn.children[1].textContent = p.name;
      btn.children[2].textContent = p.songCount || 0;
      const want = prev ? prev.nextSibling : listEl.firstChild;
      if (btn !== want) listEl.insertBefore(btn, want);
      prev = btn;
    });
    existing.forEach((n) => n.remove());
  } catch {
    /* mantener lo que hay */
  }
}

// Punto único para refrescar playlists (sidebar + vista Biblioteca/Playlists abierta).
async function refreshPlaylists() {
  const tasks = [refreshSidebarPlaylists()];
  if (location.hash === "#library" && library?.viewingPlaylists()) tasks.push(library.renderLibrary(ui));
  await Promise.all(tasks);
}

// Modal de confirmación propio (sustituye al diálogo nativo). action: async () => void; si lanza, se muestra toast.
function confirmModal({ title, text, okLabel = "Eliminar", action, danger = true }) {
  modalBody.innerHTML = `
    <div class="row between">
      <h3 class="truncate">${esc(title)}</h3>
      <button class="btn-icon" id="cm-x" aria-label="Cerrar">✕</button>
    </div>
    <p class="muted">${esc(text)}</p>
    <div id="cm-error" class="error-text" role="alert"></div>
    <div class="row end gap-sm wrap">
      <button class="btn-sm" id="cm-cancel">Cancelar</button>
      <button class="${danger ? "btn-sm danger" : "btn-primary"}" id="cm-ok">${esc(okLabel)}</button>
    </div>`;
  modalDialog.showModal();
  const close = () => modalDialog.close();
  document.getElementById("cm-x").addEventListener("click", close);
  document.getElementById("cm-cancel").addEventListener("click", close);
  const ok = document.getElementById("cm-ok");
  const error = document.getElementById("cm-error");
  ok.addEventListener("click", async () => {
    error.textContent = "";
    ok.disabled = true;
    try {
      await action();
    } catch (err) {
      ok.disabled = false;
      error.textContent = err.message || "No se pudo completar la acción";
      return;
    }
    if (ok.isConnected) close();
  });
}

function confirmDeletePlaylist(id, name) {
  confirmModal({
    title: "Eliminar playlist",
    text: `¿Eliminar “${name || "esta playlist"}”? Los temas seguirán en tu biblioteca.`,
    action: async () => {
      await sub.deletePlaylist(id);
      document.querySelectorAll("[data-sb-pl],[data-open-pl]").forEach((n) => {
        if ((n.dataset.sbPl ?? n.dataset.openPl) === String(id)) n.remove();
      });
      toast(`Playlist “${name || ""}” eliminada`);
      if (location.hash === `#playlist/${encodeURIComponent(id)}`) navigate("#library");
      refreshPlaylists();
    },
  });
}

document.getElementById("btn-sb-new-pl")?.addEventListener("click", async () => {
  const name = prompt("Nombre de la nueva playlist:");
  if (!name || !name.trim()) return;
  try {
    await sub.createPlaylist(name.trim(), []);
    toast(`Playlist "${name.trim()}" creada`);
    refreshPlaylists();
  } catch (err) {
    toast(err.message || "No se pudo crear la playlist");
  }
});

const npSeekBar = document.getElementById("np-seek-bar");
if (npSeekBar) {
  player.syncSliderValue(npSeekBar);
  npSeekBar.addEventListener("pointerdown", () => player.setDraggingSeek(true));
  npSeekBar.addEventListener("touchstart", () => player.setDraggingSeek(true), { passive: true });
  for (const ev of ["pointerup", "pointercancel", "touchend", "touchcancel", "lostpointercapture", "blur"]) npSeekBar.addEventListener(ev, () => setTimeout(() => player.setDraggingSeek(false), 0));
  npSeekBar.addEventListener("input", (e) => {
    player.previewSeekFraction(Number(e.target.value) / 1000);
  });
  npSeekBar.addEventListener("change", (e) => {
    player.seekFraction(Number(e.target.value) / 1000);
    updateActiveLyricLine(true);
  });
}
document.getElementById("np-play")?.addEventListener("click", player.togglePlay);
document.getElementById("np-prev")?.addEventListener("click", player.prevTrack);
document.getElementById("np-next")?.addEventListener("click", player.nextTrack);
document.getElementById("np-shuffle")?.addEventListener("click", player.toggleShuffle);
document.getElementById("np-repeat")?.addEventListener("click", player.cycleRepeat);
document.getElementById("np-like")?.addEventListener("click", player.toggleLikeCurrent);
document.getElementById("np-dislike")?.addEventListener("click", player.dislikeCurrent);
function offerRadio(song) {
  const st = player.state;
  if (!song || st.remote) return;
  const current = st.queue[st.index];
  const same = current?.id === song.id;
  if (same && st.mode === "radio") {
    if (modalDialog.open) modalDialog.close();
    openQueueDrawer();
    return;
  }
  if (same && player.preparingRadio()) return;
  const title = song.title || "este tema";
  const mix = st.mode === "mixup" ? " La radio tomará el relevo de la mezcla." : "";
  const text = same
    ? `Al terminar la cola sonarán temas parecidos a «${title}». Se conservan las canciones y la posición actual.${mix}`
    : `Sonará «${title}» y después una selección de temas parecidos.${st.queue.length ? " Sustituirá la cola actual." : ""}`;
  confirmModal({
    title: same ? "Radio al final de la cola" : "Iniciar otra radio",
    text: text + " La radio puede descargar música a tu biblioteca.",
    okLabel: same ? "Añadir al final" : st.queue.length ? "Sustituir cola" : "Iniciar radio",
    danger: !same && Boolean(st.queue.length),
    action: () => {
      if (st.remote || current !== st.queue[st.index]) throw new Error("Ha cambiado la reproducción. Vuelve a elegir el tema.");
      if (same) {
        void player.continueWithRadio(current);
      } else {
        player.startRadioFromSong(song);
        openQueueDrawer({ onlyDesktop: true });
      }
    },
  });
}
document.getElementById("np-radio")?.addEventListener("click", () => {
  offerRadio(player.state.queue[player.state.index]);
});
document.getElementById("np-artist-btn")?.addEventListener("click", () => {
  const track = player.state.queue[player.state.index];
  if (!track?.artistId) return;
  closeNowPlaying();
  navigate(`#artist/${encodeURIComponent(track.artistId)}`);
});
document.getElementById("np-album-btn")?.addEventListener("click", () => {
  const track = player.state.queue[player.state.index];
  if (!track?.albumId) return;
  closeNowPlaying();
  navigate(`#album/${encodeURIComponent(track.albumId)}`);
});
function applyNpSideTab(tab, { persist = true } = {}) {
  const effective = tab === "both" && window.innerWidth < 960 ? "lyrics" : tab;
  const side = npView?.querySelector(".np-side");
  side?.classList.toggle("split", effective === "both");
  document.querySelectorAll("[data-np-tab]").forEach((b) => {
    const active = b.dataset.npTab === effective;
    b.classList.toggle("active", active);
    b.setAttribute("aria-pressed", String(active));
  });
  npLyricsBody?.classList.toggle("hidden", effective === "queue");
  npQueueList?.classList.toggle("hidden", effective === "lyrics");
  if (persist) {
    try { write(userKey("mk-np-side-tab"), effective); } catch { /* opcional */ }
  }
}

matchMedia("(min-width:960px)").addEventListener("change", (ev) => {
  if (!ev.matches && npView?.querySelector(".np-side")?.classList.contains("split")) {
    applyNpSideTab("lyrics", { persist: false });
  } else if (ev.matches && npView && !npView.classList.contains("hidden")) {
    let savedTab = "lyrics";
    try { savedTab = read(userKey("mk-np-side-tab"), "lyrics") || "lyrics"; } catch { /* opcional */ }
    if (savedTab === "both") applyNpSideTab("both", { persist: false });
  }
});

document.querySelectorAll("[data-np-tab]").forEach((btn) => {
  btn.addEventListener("click", () => applyNpSideTab(btn.dataset.npTab));
});
document.querySelectorAll("[data-np-mob-tab]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const tab = btn.dataset.npMobTab;
    document.querySelectorAll("[data-np-mob-tab]").forEach(b => {
      b.classList.toggle("active", b === btn);
      b.setAttribute("aria-pressed", String(b === btn));
    });
    if (npView) npView.dataset.mobTab = tab;
    if (tab === "lyrics" || tab === "queue") {
      applyNpSideTab(tab, { persist: false });
    }
  });
});
document.getElementById("btn-clear-queue").addEventListener("click", player.clearQueue);
document.getElementById("btn-save-radio").addEventListener("click", () => {
  const st = player.state;
  if (st.mode === "radio" || st.mode === "mixup") {
    player.saveRadioAsPlaylist();
  } else {
    const custom = prompt("Nombre para guardar esta cola como playlist:", "Mi cola");
    if (custom) player.saveRadioAsPlaylist(custom);
  }
});

document.getElementById("btn-downloads").addEventListener("click", openDownloadsModal);
document.getElementById("btn-following").addEventListener("click", openFollowingModal);
document.getElementById("btn-settings").addEventListener("click", openSettingsModal);
document.getElementById("btn-downloads-mob")?.addEventListener("click", openDownloadsModal);
document.getElementById("btn-following-mob")?.addEventListener("click", openFollowingModal);
document.getElementById("btn-settings-mob")?.addEventListener("click", openSettingsModal);

// --- Router ---
function setupLayout() {
  document.querySelectorAll("[data-icon]").forEach(b => b.innerHTML = icon(b.dataset.icon));
  const sidebar = document.querySelector(".sidebar");
  const fold = document.getElementById("fold"), grip = document.getElementById("resize-nav");
  const key = userKey("mk-sidebar");
  const prefs = read(key,{width:244,folded:false});
  function paint() {
    prefs.width = Math.min(380,Math.max(210,Number(prefs.width)||244));
    document.body.style.setProperty("--sidebar-w", prefs.width+"px");
    sidebar.classList.toggle("folded",prefs.folded);
    fold.title = prefs.folded ? "Desplegar menú" : "Plegar menú";
    fold.setAttribute("aria-label",fold.title);
    fold.setAttribute("aria-expanded",String(!prefs.folded));
    grip.setAttribute("aria-valuenow", String(prefs.width));
  }
  sidebar.querySelectorAll(".side-action,.nav-btn").forEach(el => {
    const label = el.title || el.textContent.trim().replace(/\s+0$/, "");
    el.setAttribute("aria-label",label);
    el.title = label;
  });
  paint();
  fold.onclick = () => { prefs.folded = !prefs.folded; paint(); write(key,prefs); };
  grip.onpointerdown = e => grip.setPointerCapture(e.pointerId);
  grip.onpointermove = e => {
    if (grip.hasPointerCapture(e.pointerId)) {
      prefs.width = Math.round(e.clientX - sidebar.getBoundingClientRect().left);
      paint();
    }
  };
  grip.onlostpointercapture = () => write(key,prefs);
  grip.onkeydown = e => {
    if (!["ArrowLeft","ArrowRight"].includes(e.key)) return;
    e.preventDefault(); e.stopPropagation();
    prefs.width += e.key === "ArrowLeft" ? -12 : 12;
    paint(); write(key,prefs);
  };
  mainEl.addEventListener("click", e => {
    if (e.target.closest("[data-back]")) history.state?.musikitaInterna ? history.back() : navigate("#home");
  });
  document.addEventListener("keydown", e => {
    if (["Enter"," "].includes(e.key) && !e.defaultPrevented && e.target.matches('div[role="button"],span[role="button"]')) {
      e.preventDefault(); e.stopPropagation(); e.target.click();
    }
  });
  document.body.classList.toggle("eco",Boolean(atmosphere.getAppearance().eco));
}

let deferredRoute;
function navigate(hash) {
  if (modalDialog.open) modalDialog.close();
  if ((history.state?.musikitaCapa === "modal" && pilaCapas.includes("modal")) || popsIgnorar) {
    deferredRoute = hash;
    return;
  }
  if (location.hash === hash) return handleRoute();
  history.pushState({ musikitaInterna:true }, "", hash);
  handleRoute();
}

window.addEventListener("hashchange", handleRoute);

// --- Botón «Atrás» (Android) ---
// Las capas (Ahora suena, letra, cola, diálogos) no cambian el hash: sin esto, Atrás salía de
// la web. Al abrirse una capa se añade una entrada al historial y Atrás la cierra. Si se
// cierra con su botón, se retira esa entrada para que el siguiente Atrás no quede «gastado».
const capasAtras = [
  ["np", npView, () => closeNowPlaying()],
  ["letra", lyricsDrawer, () => { lyricsDrawer.classList.add("hidden"); document.getElementById("btn-lyrics")?.classList.remove("active"); }],
  ["cola", queueDrawer, () => { queueDrawer.classList.add("hidden"); document.getElementById("btn-queue")?.classList.remove("active"); }],
  ["modal", modalDialog, () => modalDialog.close()],
  ["videoclip", document.getElementById("videoclip-dialog"), (el) => el.close()],
].filter(([, el]) => el);
const capaAbierta = (el) => (el instanceof HTMLDialogElement ? el.open : !el.classList.contains("hidden"));
const pilaCapas = [];          // ids abiertos, en orden
let popsIgnorar = 0;
let popsTimer = null;
let cerrandoPorAtras = false;
function vigilarCapas() {
  for (const [id, el] of capasAtras) {
    const abierta = capaAbierta(el);
    const i = pilaCapas.indexOf(id);
    if (abierta && i < 0) {
      pilaCapas.push(id);
      history.pushState({ musikitaCapa: id }, "");
    } else if (!abierta && i >= 0) {
      pilaCapas.splice(i, 1);
      // cerrada con su botón: si su entrada es la actual, se retira (si ya se navegó a otra
      // sección, la entrada actual es otra y no se toca)
      if (!cerrandoPorAtras && history.state?.musikitaCapa === id) {
        popsIgnorar++;
        history.back();
        clearTimeout(popsTimer);                        // por si el popstate no llega
        popsTimer = setTimeout(finishPop, 1000);
      }
    }
  }
}
const observadorCapas = new MutationObserver(vigilarCapas);
for (const [, el] of capasAtras) observadorCapas.observe(el, { attributes: true, attributeFilter: ["class", "open"] });
function finishPop() {
  clearTimeout(popsTimer);
  popsIgnorar = 0;
  if (deferredRoute) {
    const next = deferredRoute;
    deferredRoute = null;
    navigate(next);
  }
}
window.addEventListener("popstate", () => {
  if (popsIgnorar > 0) { if (!--popsIgnorar) finishPop(); return; }
  const id = pilaCapas[pilaCapas.length - 1];
  if (!id) return;
  const capa = capasAtras.find(([c]) => c === id);
  cerrandoPorAtras = true;
  try {
    capa[2](capa[1]);
    vigilarCapas();             // el observador va en diferido: se actualiza ya la pila
  } finally {
    cerrandoPorAtras = false;
  }
});

const ui = {
  main: mainEl, modal: modalDialog, box: modalBody, toast, navigate, mountSongs,
  bindAlbumCards, albumCardHTML, openImportModal, confirmDeletePlaylist, confirmModal,
  sorts: ALBUM_SORTS, genreName: nombreGenero, refreshDlBadge, drawYTResults,
  formatTotalDuration, openSongMenu, refreshPlaylists, openNowPlaying,
  settings: openSettingsModal,
  search(q) {
    ytState = { q, data:null, pageAlbums:0, pageSongs:0 };
    navigate("#yt");
  },
  async goLibrary(tab, filters = {}, q = "") {
    library ||= await import("./library.js");
    library.resetLibrary(tab, filters, q);
    navigate("#library");
  },
  async openSmart(settings, meta) {
    const { smartForm } = await import("./explore.js");
    smartForm(ui, settings, meta);
  },
};

function invalidateCatalog() {
  library?.invalidate();
  ytState.stale = true;
}

async function handleRoute() {
  if (location.hash.startsWith("#fiesta/")) {
    // Al pasar de la app a una invitación hay que detener audio y sincronía.
    // El arranque directo de una invitación entra en joinParty antes del login.
    if (booted || loginDialog.open) location.reload();
    return;
  }
  if (!getAuth()) return;
  routeController?.abort();
  routeController = new AbortController();
  const { signal } = routeController;
  artistRenderSeq++;
  const h = location.hash || "#home";
  const [route, arg] = h.slice(1).split("/");
  if (mainEl.querySelector("#lib-body")) library?.leaveLibrary(mainEl);
  if (mainEl.querySelector("#yt-input") && route !== "yt") ytState.scroll = mainEl.scrollTop;
  mainEl.scrollTop = 0;
  mainEl.replaceChildren();
  mainEl.dataset.route = route;
  setActiveNav(({ discover:"discover", yt:"yt", "yt-artist":"yt", library:"library", album:"library",
    artist:"library", playlist:"library", smart:"library" })[route] || "home");
  try {
    if (route === "discover") await renderDiscover();
    else if (route === "yt") {
      const { renderSearch } = await import("./search.js");
      if (signal.aborted) return;
      ytState.focus = searchFocus;
      searchFocus = false;
      await renderSearch(ui, ytState, signal);
    } else if (route === "yt-artist" && arg) await renderYTArtist(decodeURIComponent(arg));
    else if (route === "library") {
      library ||= await import("./library.js");
      if (!signal.aborted) await library.renderLibrary(ui);
    } else if (route === "album" && arg) await renderAlbumDetail(decodeURIComponent(arg));
    else if (route === "artist" && arg) await renderArtistDetail(decodeURIComponent(arg));
    else if (route === "playlist" && arg) await renderPlaylistDetail(decodeURIComponent(arg));
    else if (["smart", "stats", "session", "rediscover"].includes(route)) {
      const { explore } = await import("./explore.js");
      if (!signal.aborted) await explore(ui, route, arg, signal);
    } else if (route === "party") {
      const { hostParty } = await import("./party.js");
      if (!signal.aborted) await hostParty(ui,signal);
    } else if (route === "history") {
      const { historyView } = await import("./listening.js");
      if (!signal.aborted) historyView(ui);
    } else await renderHome();
  } catch {
    if (!signal.aborted) retry(mainEl, "No se pudo abrir esta sección.", handleRoute);
  }
}

function mountSongs(root, songs, opts = {}) {
  mountRows(root, songs, (s,i) => songRowHTML(s,i,"",opts.reorderable), el => bindSongRows(songs, el, opts));
}

// --- Componentes reutilizables ---
function albumCardHTML(a, { badge = "" } = {}) {
  return `
    <div class="card" data-open-album="${esc(a.id)}" style="cursor:pointer">
      <div class="card-cover-wrap">
        <img src="${esc(coverUrl(a.coverArt || a.id, 300))}" alt="" loading="lazy">
        <button class="card-play-fab" data-play-album="${esc(a.id)}" title="Reproducir" aria-label="Reproducir ${esc(a.name || a.title)}">▶</button>
      </div>
      <button class="card-title truncate" title="${esc(a.name || a.title)}">${esc(a.name || a.title)}</button>
      <div class="card-sub truncate">${esc(a.artist || "")}${a.year ? ` · ${esc(a.year)}` : ""}</div>
      ${badge ? `<span class="badge">${esc(badge)}</span>` : ""}
    </div>`;
}

function bindAlbumCards(root = mainEl) {
  root.querySelectorAll("[data-open-album]").forEach((el) => {
    if (el.dataset.bound) return;
    el.dataset.bound = "1";
    el.addEventListener("click", () => openLibraryAlbum(el.dataset.openAlbum));
  });
  root.querySelectorAll("[data-play-album]").forEach((btn) => {
    if (btn.dataset.bound) return;
    btn.dataset.bound = "1";
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      try {
        const alb = await sub.album(btn.dataset.playAlbum);
        const songs = alb?.song || [];
        if (songs.length === 1) {
          player.playSingle(songs[0]);
          openQueueDrawer({ onlyDesktop: true });
        } else if (songs.length > 1) {
          player.playQueue(songs, 0);
        }
      } catch (err) {
        toast(err.message || "Error al reproducir álbum");
      }
    });
  });
}

// Regla del usuario: álbum de 1 tema (single) reproduce directo al tocar
async function openLibraryAlbum(albumId) {
  try {
    const alb = await sub.album(albumId);
    const songs = alb?.song || [];
    if (songs.length === 1) {
      player.playSingle(songs[0]);
      openQueueDrawer({ onlyDesktop: true });
      return;
    }
    navigate(`#album/${encodeURIComponent(albumId)}`);
  } catch (e) {
    toast(e.message || "Error al abrir álbum");
  }
}

function conAnio(texto, year) {
  const y = year && String(year) !== "0" ? String(year) : "";
  return [texto, y].filter(Boolean).join(" · ");
}

function songRowHTML(s, i, listKey = "", reorderable = false) {
  const playing = player.state.queue[player.state.index]?.id === s.id;
  return `
    <div class="track-row ${reorderable ? "reorderable" : ""} ${playing ? "playing" : ""}" data-song-id="${esc(s.id)}" data-idx="${i}">
      ${reorderable ? dragHandleHTML(i, s.title) : ""}
      <img class="track-thumb" src="${esc(coverUrl(s.coverArt || s.albumId || s.id, 100))}" alt="" loading="lazy">
      <div class="track-info" role="button" tabindex="0" style="cursor:pointer" data-play-song="${esc(s.id)}" data-list-key="${esc(listKey)}" data-idx="${i}">
        <div class="track-title truncate">${esc(s.title)}</div>
        <div class="track-sub truncate">${esc(conAnio(s.artist || "", s.year))}</div>
      </div>
      <div class="track-album truncate">${esc(s.album || "")}</div>
      <div class="track-actions">
        <span class="eq-bars" aria-hidden="true"><i></i><i></i><i></i></span>
        <span class="muted small">${player.formatTime(s.duration)}</span>
        <button class="btn-icon" data-song-menu="${esc(s.id)}" data-idx="${i}" title="Más opciones" aria-label="Opciones para ${esc(s.title)}">⋯</button>
      </div>
    </div>`;
}

function bindSongRows(songs, root = mainEl, { asSingle = false, playlistId = null, onReorder = null } = {}) {
  root.querySelectorAll("[data-play-song]").forEach((el) => {
    if (el.dataset.bound) return;
    el.dataset.bound = "1";
    el.addEventListener("click", () => {
      const idx = Number(el.dataset.idx);
      const s = songs[idx];
      if (!s) return;
      if (asSingle) {
        player.playSingle(s);
        openQueueDrawer({ onlyDesktop: true });
      } else {
        player.playQueue(songs, idx);
      }
    });
  });
  root.querySelectorAll("[data-song-menu]").forEach((btn) => {
    if (btn.dataset.bound) return;
    btn.dataset.bound = "1";
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const idx = Number(btn.dataset.idx);
      const s = songs[idx] || songs.find((x) => x.id === btn.dataset.songMenu);
      if (s) openSongMenu(s, { playlistId, playlistIdx: idx, tracks:songs, onReorder });
    });
  });
}

function greetingForHour() {
  const h = new Date().getHours();
  if (h < 13) return "Buenos días";
  if (h < 21) return "Buenas tardes";
  return "Buenas noches";
}

function updateUserBadgeUI() {
  const auth = getAuth();
  const user = auth?.user || "—";
  const nameEl = document.getElementById("user-pill-name");
  const avatarEl = document.getElementById("user-avatar");
  const moodEl = document.getElementById("user-pill-mood");
  if (nameEl) nameEl.textContent = user;
  if (avatarEl) avatarEl.textContent = user && user !== "—" ? user[0].toUpperCase() : "♪";
  if (moodEl) moodEl.textContent = atmosphere.getTasteSummary()?.label || "Tu atmósfera";
}

// --- Vista: INICIO ---
const HOME_BLOCKS = {
  spotlight:"Continuar escuchando", links:"Accesos rápidos", recent:"Últimas escuchas",
  followed:"Nuevo de lo que sigues", picks:"Artistas para ti", new:"Añadidos recientemente",
  genres:"Mezclas por género",
};
function homeLayout() {
  const keys = Object.keys(HOME_BLOCKS);
  const saved = read(userKey("mk-layout"),null);
  const valid = list => Array.isArray(list) ? list.filter(id=>keys.includes(id)) : [];
  return { order:[...new Set([...valid(saved?.order),...keys])], hidden:valid(saved?.hidden) };
}
function arrangeHome() {
  const anchor = mainEl.querySelector("#home-open-import");
  if (!anchor) return;
  const {order,hidden} = homeLayout();
  for (const id of order) {
    const node = mainEl.querySelector("#home-"+id);
    if (!node) continue;
    node.hidden = hidden.includes(id);
    anchor.before(node);
  }
}
function editHome(root) {
  const config = homeLayout();
  function save() {
    if (!write(userKey("mk-layout"),config)) return toast("No se pudo guardar el inicio");
    arrangeHome();
  }
  function draw() {
    root.innerHTML = config.order.map((id,i)=>`<div class="row">
      <label><input type="checkbox" ${config.hidden.includes(id)?"":"checked"}> ${HOME_BLOCKS[id]}</label>
      <button class="btn-icon" aria-label="Subir ${HOME_BLOCKS[id]}" ${i===0?"disabled":""}>↑</button>
      <button class="btn-icon" aria-label="Bajar ${HOME_BLOCKS[id]}" ${i===config.order.length-1?"disabled":""}>↓</button>
    </div>`).join("");
    [...root.children].forEach((row,i)=>{
      const id=config.order[i];
      row.querySelector("input").onchange=e=>{
        config.hidden=config.hidden.filter(key=>key!==id);
        if (!e.target.checked) config.hidden.push(id);
        save();
      };
      row.querySelectorAll("button").forEach((button,j)=>button.onclick=()=>{
        const next=i+(j ? 1 : -1);
        [config.order[i],config.order[next]]=[config.order[next],id];
        save();
        draw();
        root.children[next].querySelector("input").focus();
      });
    });
  }
  draw();
}

function renderHome() {
  const { signal } = routeController;
  mainEl.innerHTML = `
    <header class="home-top section-head">
      <h1>${greetingForHour()}, ${esc(getAuth().user)}</h1>
      <button class="btn-sm" data-to="stats">${icon("chart",16)} Mis cifras</button>
    </header>
    <section class="home-hero spotlight" id="home-spotlight"></section>
    <section id="home-links" class="home-links">
      ${[["session","spark","Sesión a medida"],["favorites","like","Favoritos"],["rediscover","radio","Redescubrir"],["party","party","Modo fiesta"],["history","clock","Historial de colas"]].map(([to,i,name]) =>
        `<button data-to="${to}" title="${name}">${icon(i)}<span class="full">${name}</span><span class="short">${{session:"A medida",favorites:"Favoritos",rediscover:"Recuerdos",party:"Fiesta",history:"Historial"}[to]}</span></button>`).join("")}
    </section>
    <div id="home-recent" class="section"></div>
    <section id="welcome-card" class="panel section hidden">
      <h2>Trae tu música</h2><p class="muted">Importa tus listas de Spotify, Deezer o YouTube Music.</p>
      <button class="btn-primary" id="welcome-go">Importar listas</button>
      <button class="btn-sm" id="welcome-close">Ahora no</button>
    </section>
    <section id="guide-card" class="panel section" hidden>
      <h2>Novedades</h2><p class="muted">Modo claro y los mismos ajustes en la app y en la web.</p>
      <div class="row gap-sm"><button class="btn-primary" id="guide-open">Ver guía</button>
      <button class="btn-sm" id="guide-close">Ahora no</button></div>
    </section>
    <div id="home-followed"></div><div id="home-picks"></div>
    <div id="home-new"><div role="status" class="empty-state">Cargando música…</div></div>
    <section id="home-genres" class="section">
      <div class="section-head"><h2>Mezclas por género</h2></div>
      <div class="chips" id="mixup-chips">${FAMILIAS.map(f=>`<button class="chip" data-mix="${esc(f.value)}">${esc(f.label)}</button>`).join("")}</div>
    </section>
    <button class="btn-sm" id="home-open-import">${icon("down",15)} Importar música</button>`;
  arrangeHome();
  const hero = document.getElementById("home-spotlight");
  const recent = document.getElementById("home-recent");
  const newest = document.getElementById("home-new");
  const followed = document.getElementById("home-followed");
  const picks = document.getElementById("home-picks");
  const welcome = document.getElementById("welcome-card");
  let records = [], played = [], previous;
  function refresh(st) {
    const current = st.queue[st.index];
    const record = current || played[0] || records[0];
    const key = [record?.id, st.playing, records.length, played.length, !!current].join("|");
    if (previous === key || !hero.isConnected) return;
    previous = key;
    const art = [...new Set([record,...played,...records].filter(Boolean).map(a=>a.coverArt || a.id))].slice(0,3);
    const label = current ? st.playing ? "Ahora suena" : "Continuar escuchando" : played.length ? "Vuelve a escuchar" : "En tu biblioteca";
    hero.innerHTML = `
      <div class="spot-info">
        <span class="overline">${esc(label)}</span>
        <h2>${esc(record?.title || record?.name || "Tu música")}</h2>
        <p class="truncate">${esc(record?.artist || "Elige cómo empezar")}</p>
        <div class="row gap-sm">
          ${record ? `<button class="btn-primary" id="resume-song">${icon(current && st.playing ? "pause" : "play",15)} ${current && st.playing ? "Pausar" : current ? "Continuar" : "Reproducir"}</button>` : ""}
          <button class="btn-sm" id="home-quick-mix" aria-label="Mezcla rápida" title="Mezcla rápida">${icon("shuffle",18)} <span>Mezcla rápida</span></button>
        </div>
      </div>
      <button class="spot-art" aria-label="${current ? "Abrir Ahora suena" : "Abrir álbum"}" ${!record ? "disabled" : ""}>
        ${(art.length ? art : [null]).map((a,i)=>`<img src="${esc(coverUrl(a, 300))}" alt="" ${i===0 ? 'fetchpriority="high"' : ""}>`).join("")}
      </button>`;
    hero.querySelector("#home-quick-mix").onclick = () => player.startMixup("");
    const button = hero.querySelector("#resume-song");
    if (button) button.onclick = () => current ? player.togglePlay() : played.length ? player.playQueue(played) : openLibraryAlbum(record.id);
    hero.querySelector(".spot-art").onclick = () => current ? openNowPlaying() : navigate("#album/"+encodeURIComponent(record.albumId || record.id));
  }
  refresh(player.state);
  signal.addEventListener("abort",player.subscribe(refresh),{once:true});
  mainEl.querySelectorAll("[data-mix]").forEach(b=>b.onclick=()=>player.startMixup(b.dataset.mix));
  mainEl.querySelectorAll("[data-to]").forEach(b=>b.onclick=()=>b.dataset.to === "favorites" ? ui.goLibrary("starred") : navigate("#"+b.dataset.to));
  document.getElementById("home-open-import").onclick = openImportModal;
  const dismiss = () => { welcome.classList.add("hidden"); ytm.bienvenidaVista().catch(()=>{}); };
  document.getElementById("welcome-go").onclick = () => { dismiss(); openImportModal(); };
  document.getElementById("welcome-close").onclick = dismiss;
  const guideCard = document.getElementById("guide-card");
  guideCard.hidden = !guidePending();
  document.getElementById("guide-open").onclick = () => { guideCard.hidden = true; openGuide(ui); };
  document.getElementById("guide-close").onclick = () => { guideCard.hidden = true; guideSeen(); };
  function shelf(root,title,albums,all) {
    if (!albums.length || !root.isConnected) { root.replaceChildren(); return; }
    root.innerHTML = `<section class="section"><div class="section-head"><h2>${esc(title)}</h2>
      <button class="link-btn">Ver todo ${icon("arrow",14)}</button></div>
      <div class="rail">${albums.map(a=>albumCardHTML(a)).join("")}</div></section>`;
    root.querySelector(".link-btn").onclick = all;
    bindAlbumCards(root);
  }
  function loadNew() {
    return sub.albumList("newest",12).then(albums=>{
      if (signal.aborted) return;
      records = albums;
      refresh(player.state);
      shelf(newest,"Añadidos recientemente",albums,()=>ui.goLibrary("albums"));
      if (!albums.length) ytm.bienvenida().then(b => { if (!b.vista) welcome.classList.remove("hidden"); }).catch(()=>{});
    }).catch(()=>retry(newest,"No se pudo leer la biblioteca.", loadNew));
  }
  const newestReady = loadNew();
  apiJson("/api/web/catalogo?rule=recent&sort=recent&limit=6&meta=0",{signal}).then(data=>{
    if (signal.aborted) return;
    played = data.items;
    refresh(player.state);
    if (!played.length) { recent.remove(); return; }
    recent.innerHTML = `<div class="section-head"><h2>Últimas escuchas</h2><button class="link-btn">Ver todo ${icon("arrow",14)}</button></div><div class="home-songs"></div>`;
    recent.querySelector("button").onclick = () => ui.goLibrary("songs",{rule:"recent"});
    mountSongs(recent.querySelector(".home-songs"),played);
  }).catch(()=>recent.remove());
  Promise.all([sub.albumList("frequent",12).catch(()=>[]),sub.starred().catch(()=>({})),newestReady]).then(([frequent,starred])=>{
    if (signal.aborted) return;
    atmosphere.applyUserTaste({ albums:frequent.concat(records), starredSongs:starred.song || [] });
    updateUserBadgeUI();
  }).catch(()=>{});
  (discoverCache ? Promise.resolve(discoverCache.seg) : ytm.novedadesSeguidos()).then(seg=>{
    shelf(followed,"Nuevo de lo que sigues",seg.slice(0,10).map(n=>({id:n.album_id,name:n.titulo,artist:n.seguido,coverArt:n.cover})),()=>navigate("#discover"));
  }).catch(()=>{});
  (discoverCache ? Promise.resolve(discoverCache.disc) : ytm.descubrir()).then(d=>{
    if (signal.aborted || !d.similares?.length) return;
    picks.innerHTML = `<section class="section"><div class="section-head"><h2>Artistas para ti</h2>
      <button class="link-btn">Descubrir ${icon("arrow",14)}</button></div>
      <div class="rail artists">${d.similares.slice(0,10).map(a=>`<div class="artist-cell" data-taste-drop><button class="card" data-pick="${esc(a.nombre)}">
        <span class="card-cover-wrap round artist-photo"><span class="artist-initials" aria-hidden="true">${esc(String(a.nombre || "").trim().split(/\s+/).slice(0,2).map(p=>p[0] || "").join("").toUpperCase())}</span>${a.foto ? `<img src="${esc(a.foto)}" alt="" loading="lazy">` : ""}</span>
        <span class="card-title truncate">${esc(a.nombre)}</span>
        <span class="card-sub truncate">${esc(capitalizar(a.motivo || ""))}</span></button>${gustoArtistaHTML(a.nombre)}</div>`).join("")}</div></section>`;
    picks.querySelector(".link-btn").onclick = () => navigate("#discover");
    picks.querySelectorAll("[data-pick]").forEach(b => b.onclick = () => ui.search(b.dataset.pick));
    picks.querySelectorAll("[data-pick]").forEach((card) => {
      const wrap = card.querySelector(".artist-photo");
      let img = wrap.querySelector("img");
      const fallback = async () => {
        img?.remove();
        img = null;
        try {
          const data = await apiJson(`/api/visual?artista=${encodeURIComponent(card.dataset.pick)}`, { signal });
          if (!signal.aborted && card.isConnected && data.avatar) {
            img = document.createElement("img");
            img.alt = "";
            img.onerror = () => img.remove();
            img.src = data.avatar;
            wrap.append(img);
          }
        } catch { /* quedan las iniciales si tampoco hay foto externa */ }
      };
      if (img) img.onerror = fallback;
      else fallback();
    });
  }).catch(()=>{});
}

function loadArtistTaste() {
  gustosArtistas.clear();
  ytm.gustosArtistas().then((datos) => {
    for (const [clave, g] of Object.entries(datos || {})) gustosArtistas.set(clave, g.gusto);
    paintArtistTaste();
  }).catch(() => {});
}

document.addEventListener("click", async (ev) => {
  const btn = ev.target.closest?.("[data-taste]");
  if (!btn) return;
  ev.preventDefault();
  ev.stopPropagation();
  const name = btn.dataset.artistName;
  const key = claveArtista(name);
  const value = gustosArtistas.get(key) === btn.dataset.taste ? "nada" : btn.dataset.taste;
  try {
    await ytm.gustoArtista(name, value);
  } catch {
    toast("No se pudo guardar. Inténtalo de nuevo.");
    return;
  }
  if (value === "nada") gustosArtistas.delete(key);
  else gustosArtistas.set(key, value);
  discoverCache = null;
  paintArtistTaste();
  toast(value === "like" ? `Te recomendaremos más como ${name}`
    : value === "dislike" ? `No volveremos a recomendarte a ${name}` : `${name}: sin valorar`);
  if (value === "dislike") btn.closest("[data-taste-drop]")?.remove();
}, true);

// --- Vista: DESCUBRIR ---
async function renderDiscover(force = false) {
  const { signal } = routeController;
  mainEl.innerHTML = `
    <div class="section-head">
      <h1>Descubrir</h1>
      <div class="row gap-xs">
        <button class="btn-sm" id="btn-disc-refresh">Actualizar</button>
      </div>
    </div>
    <div id="disc-body"><div class="empty-state">Cargando recomendaciones...</div></div>
  `;
  document.getElementById("btn-disc-refresh").addEventListener("click", () => renderDiscover(true));
  const body = document.getElementById("disc-body");
  const current = () => !signal.aborted && body.isConnected;

  try {
    if (!discoverCache || force) {
      const [disc, seg] = await Promise.all([ytm.descubrir(), ytm.novedadesSeguidos().catch(() => [])]);
      if (!current()) return;
      discoverCache = { disc, seg };
    }
    const { disc, seg } = discoverCache;

    // Como la APK: lo de seguidos en lista compacta y solo los 10 ultimos, para que
    // las novedades por gustos y los artistas relacionados se vean sin hacer scroll infinito.
    const SEG_MAX = 10;
    const segVer = discoverCache.segTodo ? seg : seg.slice(0, SEG_MAX);
    const segHTML = seg.length
      ? `<section class="section">
          <h2>Nuevo de lo que sigues</h2>
          <div class="list">
            ${segVer
              .map(
                (n) => `
              <div class="track-row compact" data-open-album="${esc(n.album_id)}" style="cursor:pointer">
                <img class="track-thumb" src="${esc(coverUrl(n.cover, 150))}" alt="" loading="lazy">
                <div class="track-info">
                  <div class="track-title truncate">${esc(n.titulo)}</div>
                  <div class="track-sub truncate">${esc(n.seguido || "")}${n.t ? ` · ${esc(new Date(n.t * 1000).toLocaleDateString())}` : ""}</div>
                </div>
              </div>`
              )
              .join("")}
          </div>
          ${
            seg.length > SEG_MAX
              ? `<button class="btn-sm" id="btn-seg-todo">${discoverCache.segTodo ? "Ver menos" : `Ver todo (${seg.length})`}</button>`
              : ""
          }
        </section>`
      : "";

    // Agrupadas por genero (la API ya las manda ordenadas asi), igual que la APK.
    const novGrupos = [];
    (disc.novedades || []).forEach((n, idx) => {
      const last = novGrupos[novGrupos.length - 1];
      if (last && last.genero === n.genero) last.items.push([n, idx]);
      else novGrupos.push({ genero: n.genero, items: [[n, idx]] });
    });
    const novHTML = novGrupos.length
      ? `<section class="section">
          <h2>Novedades de lo que escuchas</h2>
          ${novGrupos
            .map(
              (g) => `<div class="genre-group">
          <div class="genre-head">
            <h3 class="genre-title">${esc(nombreGenero(g.genero))}</h3>
            <span class="genre-count">${g.items.length} ${g.items.length === 1 ? "novedad" : "novedades"}</span>
          </div>
          <div class="grid">
            ${g.items
              .map(
                ([n, idx]) => `
              <div class="card">
                <div class="card-cover-wrap">
                  <img src="${esc(n.portada || "/static/icon.svg")}" alt="" loading="lazy">
                </div>
                <div class="card-title truncate">${esc(n.album)}</div>
                <div class="card-sub truncate">${esc(conAnio(n.artista, n.anio))}</div>
                <div class="card-actions">
                  <button class="btn-sm" data-nov-play="${idx}" title="Adelanto" aria-label="Escuchar adelanto de ${esc(n.album)}">▶</button>
                  <button class="btn-sm" data-nov-radio="${idx}" title="Iniciar radio" aria-label="Iniciar radio de ${esc(n.album)}">${icon("radio", 15)}</button>
                  ${
                    n.ya
                      ? `<span class="badge">En biblio</span>`
                      : `<button class="btn-sm accent" data-nov-dl="${idx}">Bajar</button>`
                  }
                </div>
              </div>`
              )
              .join("")}
          </div>
          </div>`
            )
            .join("")}
        </section>`
      : "";

    const simHTML = (disc.similares || []).length
      ? `<section class="section">
          <h2>Artistas relacionados con lo que escuchas</h2>
          <div class="list">
            ${disc.similares
              .map(
                (s, idx) => `
              <div class="track-row compact" data-sim-row="${esc(s.clave)}" data-taste-drop>
                <img class="track-thumb" src="${esc(s.foto || "/static/icon.svg")}" alt="" loading="lazy">
                <div class="track-info">
                  <div class="track-title truncate">${esc(s.nombre)} <span class="genre-tag">${esc(nombreGenero(s.genero))}</span></div>
                  <div class="track-sub truncate">${esc(capitalizar(s.motivo))}</div>
                </div>
                <div class="track-actions">
                  <button class="btn-sm" data-sim-play="${idx}" title="Adelanto" aria-label="Escuchar adelanto de ${esc(s.nombre)}">▶</button>
                  <button class="btn-sm" data-sim-radio="${idx}" title="Iniciar radio" aria-label="Iniciar radio de ${esc(s.nombre)}">${icon("radio", 15)}</button>
                  <button class="btn-sm" data-sim-search="${esc(s.nombre)}">Buscar</button>
                  ${gustoArtistaHTML(s.nombre)}
                </div>
              </div>`
              )
              .join("")}
          </div>
        </section>`
      : `<div class="empty-state">${esc(capitalizar(disc.aviso) || "Sin recomendaciones todavía")}</div>`;

    body.innerHTML = segHTML + novHTML + simHTML;
    bindAlbumCards(body);
    document.getElementById("btn-seg-todo")?.addEventListener("click", () => {
      discoverCache.segTodo = !discoverCache.segTodo;
      renderDiscover();
    });

    body.querySelectorAll("[data-nov-play]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const n = disc.novedades[Number(btn.dataset.novPlay)];
        const op = player.invalidarAdelanto();
        try {
          const p = await ytm.pista({ album: n.id });
          if (!player.adelantoSigue(op)) return;
          player.playPreview(p.id, p.titulo || n.album, p.artista || n.artista, { cover: n.portada, year: p.anio || n.anio });
        } catch (e) {
          toast(e.message || "Sin adelanto");
        }
      });
    });

    body.querySelectorAll("[data-nov-radio]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const n = disc.novedades[Number(btn.dataset.novRadio)];
        const op = player.invalidarAdelanto();
        btn.disabled = true;
        try {
          const p = await ytm.pista({ album: n.id });
          if (!player.adelantoSigue(op)) return;
          await player.startRadioFromPreview({
            videoId: p.id, title: p.titulo || n.album, artist: p.artista || n.artista, cover: n.portada, year: p.anio || n.anio,
          });
        } catch (e) {
          toast(e.message || "No se pudo iniciar la radio");
        } finally {
          btn.disabled = false;
        }
      });
    });

    body.querySelectorAll("[data-nov-dl]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const n = disc.novedades[Number(btn.dataset.novDl)];
        btn.disabled = true;
        btn.textContent = "En cola";
        try {
          await ytm.bajar({
            tipo: n.tipo === "canción" ? "tema" : "album",
            id: n.id,
            titulo: n.album,
            artista: n.artista,
            portada: n.portada,
          });
          toast(`Encolado: ${n.album}`);
          refreshDlBadge();
        } catch (e) {
          toast(e.message);
          btn.disabled = false;
          btn.textContent = "Bajar";
        }
      });
    });

    body.querySelectorAll("[data-sim-play]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const s = disc.similares[Number(btn.dataset.simPlay)];
        const op = player.invalidarAdelanto();
        try {
          const p = await ytm.pista({ artista: s.nombre });
          if (!player.adelantoSigue(op)) return;
          player.playPreview(p.id, p.titulo, p.artista || s.nombre, { cover: s.foto, year: p.anio });
        } catch (e) {
          toast(e.message || "Sin adelanto");
        }
      });
    });

    body.querySelectorAll("[data-sim-radio]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const s = disc.similares[Number(btn.dataset.simRadio)];
        const op = player.invalidarAdelanto();
        btn.disabled = true;
        try {
          const p = await ytm.pista({ artista: s.nombre });
          if (!player.adelantoSigue(op)) return;
          await player.startRadioFromPreview({
            videoId: p.id, title: p.titulo, artist: p.artista || s.nombre, cover: s.foto, year: p.anio,
          });
        } catch (e) {
          toast(e.message || "No se pudo iniciar la radio");
        } finally {
          btn.disabled = false;
        }
      });
    });

    body.querySelectorAll("[data-sim-search]").forEach((btn) => {
      btn.addEventListener("click", () => {
        ytState = { q: btn.dataset.simSearch, data: null, pageAlbums: 0, pageSongs: 0 };
        navigate("#yt");
      });
    });
  } catch {
    if (current()) retry(body,"No se pudieron cargar las recomendaciones.",()=>renderDiscover(true));
  }
}

// --- Vista: BUSCAR YT ---
function ytAlbumCardHTML(a, idx) {
  return `
    <div class="card">
      <div class="card-cover-wrap" data-yt-alb-expand="${idx}" style="cursor:pointer">
        <img src="${esc(a.portada || "/static/icon.svg")}" alt="" loading="lazy">
      </div>
      <div class="card-title truncate">${esc(a.titulo)}</div>
      <div class="card-sub truncate">${esc(a.artista)}${a.anio ? ` · ${esc(a.anio)}` : ""}</div>
      <div class="card-actions">
        <button class="btn-sm" data-yt-alb-prev="${idx}" title="Adelanto" aria-label="Adelanto de ${esc(a.titulo)}">▶</button>
        ${
          a.ya
            ? `<span class="badge">Ya lo tienes</span>`
            : `<button class="btn-sm accent" data-yt-alb-dl="${idx}">Bajar</button>`
        }
      </div>
    </div>`;
}

function ytSongRowHTML(t, idx) {
  return `
    <div class="track-row compact">
      <img class="track-thumb" src="${esc(t.portada || "/static/icon.svg")}" alt="" loading="lazy">
      <div class="track-info">
        <div class="track-title truncate">${esc(t.titulo)}</div>
        <div class="track-sub truncate">${esc(conAnio(t.artista, t.anio))}${t.duracion ? ` · ${esc(t.duracion)}` : ""}</div>
      </div>
      <div class="track-actions">
        <button class="btn-sm" data-yt-song-prev="${idx}" title="Adelanto" aria-label="Adelanto de ${esc(t.titulo)}">▶</button>
        ${
          t.ya
            ? `<span class="badge in-library" role="img" aria-label="En biblioteca" title="En biblioteca">${icon("check",16)}<span>En biblioteca</span></span>`
            : `<button class="btn-sm accent" data-yt-song-dl="${idx}">Bajar</button>`
        }
        <button class="btn-icon" data-yt-add="${idx}" aria-label="Opciones de lista para ${esc(t.titulo)}">${icon("more")}</button>
      </div>
    </div>`;
}

async function ytToList(t) {
  modalBody.innerHTML = `<div class="row between"><h3 class="truncate">${esc(t.titulo)}</h3>
    <button class="btn-icon" aria-label="Cerrar">${icon("close")}</button></div>
    <p class="muted small">${esc(t.artista)}</p><div id="yt-add-track">Buscando en tu biblioteca…</div>`;
  modalDialog.showModal();
  modalBody.querySelector("button").onclick = () => modalDialog.close();
  const box = document.getElementById("yt-add-track");
  const current = () => box.isConnected && modalDialog.open;
  try {
    const song = await player.findSongInNavidrome(t.artista,t.titulo,true);
    if (!current()) return;
    if (song) return openSongMenu(song);
    box.innerHTML = `<p>Para añadir este tema a una lista, necesitas tenerlo en tu biblioteca.</p>
      <button class="btn-primary">Descargar y elegir lista</button>`;
    box.querySelector("button").onclick = async () => {
      box.textContent = "Descargando… Mantén esta ventana abierta para elegir la lista.";
      try {
        await ytm.bajar({ tipo:"tema",id:t.id,titulo:t.titulo,artista:t.artista,portada:t.portada });
        refreshDlBadge();
        for (let n=0; n<30 && current(); n++) {
          await new Promise(done=>setTimeout(done,2500));
          if (!current()) return;
          let jobs;
          try { jobs = await ytm.cola(); }
          catch { continue; }
          const job = jobs.find(j=>j.id === t.id);
          if (job?.estado === "error") throw new Error();
          if (job?.estado !== "listo") continue;
          const added = await player.findSongInNavidrome(t.artista,t.titulo,true);
          if (added && current()) {
            invalidateCatalog();
            openSongMenu(added);
            document.getElementById("sm-pl")?.click();
            return;
          }
        }
        box.textContent = "Todavía no aparece en la biblioteca. Consulta Descargas.";
      } catch { box.textContent = "No se pudo completar la descarga. Revisa Descargas."; }
    };
  } catch { retry(box,"No se pudo buscar el tema.",()=>ytToList(t)); }
}

function bindYTItems(root) {
  const d = ytState.data;
  if (!d) return;
  const albs = d.albumes || [];
  const songs = d.temas || [];

  root.querySelectorAll("[data-yt-alb-expand]").forEach((el) => {
    if (el.dataset.bound) return;
    el.dataset.bound = "1";
    el.addEventListener("click", () => openYTAlbumModal(albs[Number(el.dataset.ytAlbExpand)]));
  });
  root.querySelectorAll("[data-yt-alb-prev]").forEach((btn) => {
    if (btn.dataset.bound) return;
    btn.dataset.bound = "1";
    btn.addEventListener("click", async () => {
      const a = albs[Number(btn.dataset.ytAlbPrev)];
      const op = player.invalidarAdelanto();
      try {
        const p = await ytm.pista({ album: a.id });
        if (!player.adelantoSigue(op)) return;
        player.playPreview(p.id, p.titulo || a.titulo, p.artista || a.artista, { cover: a.portada, year: p.anio || a.anio });
      } catch (e) {
        toast(e.message);
      }
    });
  });
  root.querySelectorAll("[data-yt-alb-dl]").forEach((btn) => {
    if (btn.dataset.bound) return;
    btn.dataset.bound = "1";
    btn.addEventListener("click", async () => {
      const a = albs[Number(btn.dataset.ytAlbDl)];
      btn.disabled = true;
      btn.textContent = "En cola";
      try {
        await ytm.bajar({ tipo: "album", id: a.id, titulo: a.titulo, artista: a.artista, portada: a.portada });
        toast(`Encolado: ${a.titulo}`);
        refreshDlBadge();
      } catch (e) {
        toast(e.message);
        btn.disabled = false;
        btn.textContent = "Bajar";
      }
    });
  });
  root.querySelectorAll("[data-yt-add]").forEach(b=>b.onclick=()=>ytToList(songs[b.dataset.ytAdd]));
  root.querySelectorAll("[data-yt-song-prev]").forEach((btn) => {
    if (btn.dataset.bound) return;
    btn.dataset.bound = "1";
    btn.addEventListener("click", () => {
      const t = songs[Number(btn.dataset.ytSongPrev)];
      player.playPreview(t.id, t.titulo, t.artista, { cover: t.portada, year: t.anio });
    });
  });
  root.querySelectorAll("[data-yt-song-dl]").forEach((btn) => {
    if (btn.dataset.bound) return;
    btn.dataset.bound = "1";
    btn.addEventListener("click", async () => {
      const t = songs[Number(btn.dataset.ytSongDl)];
      btn.disabled = true;
      btn.textContent = "En cola";
      try {
        await ytm.bajar({ tipo: "tema", id: t.id, titulo: t.titulo, artista: t.artista, portada: t.portada });
        toast(`Encolado: ${t.titulo}`);
        refreshDlBadge();
      } catch (e) {
        toast(e.message);
        btn.disabled = false;
        btn.textContent = "Bajar";
      }
    });
  });
}

function drawYTResults(signal = routeController.signal) {
  const wrap = document.getElementById("yt-results");
  const d = ytState.data;
  if (!wrap || !d) return;

  const arts = d.artistas || [];
  const albs = d.albumes || [];
  const songs = d.temas || [];

  wrap.innerHTML = `
    ${
      arts.length
        ? `<section class="section">
            <h2>Artistas</h2>
            <div class="chips">
              ${arts.map((a) => `<button class="chip" data-yt-art="${esc(a.id)}">${esc(a.nombre)}</button>`).join("")}
            </div>
          </section>`
        : ""
    }
    ${
      albs.length
        ? `<section class="section">
            <div class="section-head">
              <h2>Álbumes</h2>
              ${d.mas_albumes ? `<button class="btn-sm" id="yt-more-alb">Cargar más</button>` : ""}
            </div>
            <div class="rail" id="yt-alb-grid">
              ${albs.map((a, idx) => ytAlbumCardHTML(a, idx)).join("")}
            </div>
          </section>`
        : ""
    }
    ${
      songs.length
        ? `<section class="section">
            <div class="section-head">
              <h2>Canciones</h2>
              ${d.mas_temas ? `<button class="btn-sm" id="yt-more-song">Cargar más</button>` : ""}
            </div>
            <div class="list" id="yt-song-list">
              ${songs.map((t, idx) => ytSongRowHTML(t, idx)).join("")}
            </div>
          </section>`
        : !albs.length && !arts.length ? `<p class="muted">Sin coincidencias en YouTube Music</p>` : ""
    }
  `;

  wrap.querySelectorAll("[data-yt-art]").forEach((btn) => {
    btn.addEventListener("click", () => navigate(`#yt-artist/${encodeURIComponent(btn.dataset.ytArt)}`));
  });

  bindYTItems(wrap);

  for (const [id, kind, page, target, card] of [
    ["yt-more-alb", "albumes", "pageAlbums", "yt-alb-grid", ytAlbumCardHTML],
    ["yt-more-song", "temas", "pageSongs", "yt-song-list", ytSongRowHTML],
  ]) {
    document.getElementById(id)?.addEventListener("click", async e => {
      const btn = e.currentTarget;
      const next = ytState[page] + 1;
      btn.disabled = true;
      btn.textContent = "Cargando…";
      try {
        const more = await ytm.buscar(ytState.q, kind, next, signal);
        if (!btn.isConnected || signal.aborted || d !== ytState.data) return;
        const grid = document.getElementById(target);
        const first = d[kind].length;
        const incoming = more[kind] || [];
        d[kind].push(...incoming);
        d["mas_" + kind] = more["mas_" + kind];
        ytState[page] = next;
        grid.insertAdjacentHTML("beforeend", incoming.map((a,i) => card(a, first+i)).join(""));
        bindYTItems(grid);
        if (kind === "albumes") grid.children[first]?.scrollIntoView({ block:"nearest", inline:"start" });
        if (!d["mas_" + kind]) btn.remove();
        btn.textContent = "Cargar más";
      } catch {
        if (!signal.aborted) btn.textContent = "Reintentar";
      } finally { btn.disabled = false; }
    });
  }
}

let artistRenderSeq = 0;

function normArtistName(s) {
  return String(s || "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "");
}

function findArtistFollowState(subs, jobs, { cid = "", name = "" } = {}) {
  const nameNorm = normArtistName(name);
  const subItem =
    (subs || []).find((s) => {
      if (cid) return s.id === cid;
      return s.tipo === "artista" && nameNorm && normArtistName(s.nombre) === nameNorm;
    }) || null;
  const pendingJob =
    (jobs || []).find(
      (j) =>
        (j.estado === "en cola" || j.estado === "bajando") &&
        j.modo === "seguir" &&
        ((cid && j.id === cid) ||
          (subItem && j.id === subItem.id) ||
          (!cid && nameNorm && normArtistName(j.titulo) === nameNorm))
    ) || null;
  return {
    sub: subItem,
    pendingJob,
    followed: Boolean(subItem),
    downloadingAll: Boolean(pendingJob?.todo),
    pendingFollow: Boolean(pendingJob && !pendingJob.todo),
  };
}

function renderFollowButtonsHTML(state, { primaryFollow = false } = {}) {
  if (state.downloadingAll) {
    return `
      ${
        state.followed
          ? `<button class="btn-sm active" data-follow-action="unfollow" title="Pulsa para dejar de seguir">Siguiendo ✓</button>`
          : `<button class="btn-sm active" disabled>Siguiendo ✓</button>`
      }
      <button class="btn-sm accent" disabled>Bajando todo...</button>
    `;
  }
  if (state.followed) {
    return `
      <button class="btn-sm active" data-follow-action="unfollow" title="Pulsa para dejar de seguir">Siguiendo ✓</button>
      <button class="btn-sm accent" data-follow-action="download-all" title="Descarga el resto de su discografía">Bajar todo</button>
    `;
  }
  if (state.pendingFollow) {
    return `<button class="btn-sm active" disabled>Siguiendo...</button>`;
  }
  return `
    <button class="${primaryFollow ? "btn-primary" : "btn-sm accent"}" data-follow-action="follow-new" title="Sigue al artista para bajar solo nuevos lanzamientos">Seguir (solo novedades)</button>
    <button class="${primaryFollow ? "btn-sm accent" : "btn-sm"}" data-follow-action="follow-all" title="Sigue al artista y descarga toda su discografía">Seguir y bajar todo</button>
  `;
}

function bindFollowControls(container, { getCid, getName, getState, onStateChange, primaryFollow = false }) {
  if (!container) return;
  const draw = () => {
    container.innerHTML = renderFollowButtonsHTML(getState(), { primaryFollow });
    container.querySelectorAll("[data-follow-action]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const action = btn.dataset.followAction;
        const cid = getCid() || "";
        const name = getName() || "";
        const state = getState();
        container.querySelectorAll("button").forEach((b) => (b.disabled = true));
        try {
          if (action === "follow-new") {
            const payload = cid ? { id: cid, titulo: name, todo: false } : { texto: name, titulo: name, todo: false };
            await ytm.seguir(payload);
            toast(`Siguiendo novedades de ${name}`);
            refreshDlBadge();
            onStateChange({ followed: false, downloadingAll: false, pendingFollow: true, sub: state.sub });
            setTimeout(async () => {
              if (!container.isConnected) return;
              const [subsNow, jobsNow] = await Promise.all([
                ytm.suscripciones().catch(() => []),
                ytm.cola().catch(() => []),
              ]);
              onStateChange(findArtistFollowState(subsNow, jobsNow, { cid, name }));
              draw();
            }, 2500);
          } else if (action === "follow-all") {
            const payload = cid ? { id: cid, titulo: name, todo: true } : { texto: name, titulo: name, todo: true };
            await ytm.seguir(payload);
            toast(`Siguiendo y bajando discografía de ${name}`);
            refreshDlBadge();
            onStateChange({ followed: state.followed, downloadingAll: true, pendingFollow: false, sub: state.sub });
          } else if (action === "download-all") {
            const targetId = state.sub?.id || cid;
            const payload = targetId
              ? { id: targetId, titulo: name, todo: true }
              : { texto: name, titulo: name, todo: true };
            await ytm.seguir(payload);
            toast(`Bajando discografía de ${name}`);
            refreshDlBadge();
            onStateChange({ ...state, downloadingAll: true, pendingFollow: false });
          } else if (action === "unfollow") {
            const targetId = state.sub?.id || cid;
            if (!targetId) throw new Error("No se encontró el ID del artista");
            await ytm.dejar(targetId);
            toast(`Dejaste de seguir a ${name}`);
            onStateChange({ sub: null, pendingJob: null, followed: false, downloadingAll: false, pendingFollow: false });
          }
        } catch (err) {
          toast(err.message || "Error al actualizar suscripción");
        }
        draw();
      });
    });
  };
  draw();
}

function bindYTReleaseCards(container, art) {
  const all = [...(art.albumes || []), ...(art.sencillos || [])];
  container.querySelectorAll("[data-yt-rel-dl]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const a = all.find((x) => x.id === btn.dataset.ytRelDl);
      if (!a) return;
      btn.disabled = true;
      btn.textContent = "En cola";
      try {
        await ytm.bajar({ tipo: "album", id: a.id, titulo: a.titulo, artista: art.nombre, portada: a.portada });
        toast(`Encolado: ${a.titulo}`);
        refreshDlBadge();
      } catch (err) {
        toast(err.message || "Error al encolar");
        btn.disabled = false;
        btn.textContent = "Bajar";
      }
    });
  });
  container.querySelectorAll("[data-yt-rel-open]").forEach((el) => {
    el.addEventListener("click", () => {
      const a = all.find((x) => x.id === el.dataset.ytRelOpen);
      if (a) openYTAlbumModal({ ...a, artista: art.nombre });
    });
  });
}

function renderYTDiscographySection(container, ytArt, { showHeaderLink = false, onFallbackSearch = null } = {}) {
  if (!container) return;
  const albums = ytArt.albumes || [];
  const singles = ytArt.sencillos || [];
  const all = [...albums, ...singles];
  const missingCount = all.filter((x) => !x.ya).length;
  const hasMix = missingCount > 0 && missingCount < all.length;
  let onlyMissing = false;

  const draw = () => {
    const fAlbs = onlyMissing ? albums.filter((x) => !x.ya) : albums;
    const fSng = onlyMissing ? singles.filter((x) => !x.ya) : singles;
    const headerHTML = showHeaderLink
      ? `<div class="section-head">
          <h2>En YouTube Music</h2>
          <div class="row gap-xs wrap">
            ${
              hasMix
                ? `<button class="chip ${onlyMissing ? "" : "active"}" data-yt-filter="all">Todo (${all.length})</button>
                   <button class="chip ${onlyMissing ? "active" : ""}" data-yt-filter="missing">Solo lo que falta (${missingCount})</button>`
                : ""
            }
            <button class="btn-sm" id="art-open-yt-page">Ver ficha YT</button>
            ${onFallbackSearch ? `<button class="btn-sm" id="art-yt-fallback">¿Otro artista? Buscar en YT</button>` : ""}
          </div>
        </div>`
      : hasMix
      ? `<div class="sub-sort-bar">
          <button class="chip ${onlyMissing ? "" : "active"}" data-yt-filter="all">Todo (${all.length})</button>
          <button class="chip ${onlyMissing ? "active" : ""}" data-yt-filter="missing">Solo lo que falta (${missingCount})</button>
        </div>`
      : "";

    container.innerHTML = `
      ${headerHTML}
      ${renderYTReleaseGrid("Álbumes" + (showHeaderLink ? " en YT" : ""), fAlbs)}
      ${renderYTReleaseGrid("Sencillos" + (showHeaderLink ? " en YT" : ""), fSng)}
      ${!fAlbs.length && !fSng.length ? `<div class="empty-state">No hay lanzamientos disponibles</div>` : ""}
    `;
    container.querySelectorAll("[data-yt-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        onlyMissing = btn.dataset.ytFilter === "missing";
        draw();
      });
    });
    document.getElementById("art-open-yt-page")?.addEventListener("click", () => {
      navigate(`#yt-artist/${encodeURIComponent(ytArt.id)}`);
    });
    if (onFallbackSearch) {
      document.getElementById("art-yt-fallback")?.addEventListener("click", onFallbackSearch);
    }
    bindYTReleaseCards(container, ytArt);
  };
  draw();
}

async function renderYTArtist(cid) {
  const { signal } = routeController;
  mainEl.innerHTML = `<div class="empty-state">Cargando discografía...</div>`;
  try {
    const [art, subs, jobs] = await Promise.all([
      ytm.artista(cid),
      ytm.suscripciones().catch(() => []),
      ytm.cola().catch(() => []),
    ]);
    if (signal.aborted) return;
    let followState = findArtistFollowState(subs, jobs, { cid, name: art.nombre });

    mainEl.innerHTML = `
      <div class="hero-header hero-banner">
        <img class="hero-backdrop" src="${esc(art.portada || "/static/icon.svg")}" alt="" aria-hidden="true">
        <img class="hero-cover" src="${esc(art.portada || "/static/icon.svg")}" alt="">
        <div>
          <button class="hero-back" type="button" data-back>← Volver</button>
          <h1>${esc(art.nombre)}</h1>
          <div class="muted small section" id="yt-art-substatus">${
            followState.sub?.desde ? `Siguiendo desde ${esc(followState.sub.desde)}` : ""
          }</div>
          <div class="row gap-sm wrap">
            ${gustoArtistaHTML(art.nombre)}
            <span class="row gap-xs wrap follow-actions" id="yt-art-follow-controls"></span>
          </div>
        </div>
      </div>
      <div id="yt-art-discog"></div>
    `;

    bindFollowControls(document.getElementById("yt-art-follow-controls"), {
      getCid: () => cid,
      getName: () => art.nombre,
      getState: () => followState,
      primaryFollow: true,
      onStateChange: (next) => {
        followState = next;
        const stEl = document.getElementById("yt-art-substatus");
        if (stEl) stEl.textContent = followState.sub?.desde ? `Siguiendo desde ${followState.sub.desde}` : "";
      },
    });
    renderYTDiscographySection(document.getElementById("yt-art-discog"), art, { showHeaderLink: false });
  } catch (e) {
    if (!signal.aborted) retry(mainEl, "No se pudo abrir la discografía.", handleRoute);
  }
}

function renderYTReleaseGrid(title, items) {
  if (!items.length) return "";
  return `
    <section class="section">
      <h2>${esc(title)}</h2>
      <div class="grid">
        ${items
          .map(
            (a) => `
          <div class="card">
            <div class="card-cover-wrap" data-yt-rel-open="${esc(a.id)}" style="cursor:pointer">
              <img src="${esc(a.portada || "/static/icon.svg")}" alt="" loading="lazy">
            </div>
            <div class="card-title truncate" data-yt-rel-open="${esc(a.id)}">${esc(a.titulo)}</div>
            <div class="card-actions release-footer">
              <span class="card-sub">${esc(a.anio || "")}</span>
              ${a.ya ? `<span class="owned-release">En biblioteca</span>` : `<button class="btn-sm" data-yt-rel-dl="${esc(a.id)}" title="Bajar ${esc(a.titulo)}">Bajar</button>`}
            </div>
          </div>`
          )
          .join("")}
      </div>
    </section>`;
}

async function openYTAlbumModal(album) {
  modalBody.innerHTML = `<div class="empty-state">Cargando temas...</div>`;
  modalDialog.showModal();
  try {
    const det = await ytm.temas(album.id);
    const temas = det.temas || [];
    const allHave = temas.length > 0 && temas.every((t) => t.ya);
    modalBody.innerHTML = `
      <div class="row gap-md">
        <img src="${esc(det.portada || album.portada || "/static/icon.svg")}" width="64" height="64" style="border-radius:8px" alt="">
        <div style="min-width:0;flex:1">
          <h3 class="truncate">${esc(det.titulo || album.titulo)}</h3>
          <div class="muted small truncate">${esc(conAnio(det.artista || album.artista, det.anio || album.anio))} · ${temas.length} temas</div>
        </div>
        <button class="btn-icon" id="m-close" aria-label="Cerrar">✕</button>
      </div>
      <div class="list" style="max-height:52vh;overflow:auto">
        ${temas
          .map(
            (t, i) => `
          <div class="track-row compact">
            <span class="muted small" style="text-align:center">${i + 1}</span>
            <div class="track-info">
              <div class="track-title truncate">${esc(t.titulo)}</div>
              <div class="track-sub truncate">${esc(conAnio(t.artista, t.anio || album.anio))}${t.duracion ? ` · ${esc(t.duracion)}` : ""}</div>
            </div>
            <div class="track-actions">
              <button class="btn-sm" data-m-prev="${i}" aria-label="Adelanto de ${esc(t.titulo)}">▶</button>
              ${t.ya ? `<span class="badge">Ya</span>` : `<button class="btn-sm accent" data-m-dl="${i}">Bajar</button>`}
            </div>
          </div>`
          )
          .join("")}
      </div>
      <div class="row end gap-sm">
        ${
          allHave
            ? `<span class="badge">Álbum completo en biblioteca</span>`
            : `<button class="btn-primary" id="m-dl-all">Bajar disco entero</button>`
        }
      </div>
    `;
    document.getElementById("m-close").addEventListener("click", () => modalDialog.close());
    document.getElementById("m-dl-all")?.addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = "En cola";
      await ytm.bajar({
        tipo: "album",
        id: album.id,
        titulo: det.titulo || album.titulo,
        artista: det.artista || album.artista,
        portada: det.portada || album.portada,
      });
      toast("Disco encolado");
      modalDialog.close();
      refreshDlBadge();
    });
    modalBody.querySelectorAll("[data-m-prev]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const t = temas[Number(btn.dataset.mPrev)];
        player.playPreview(t.id, t.titulo, t.artista, { cover: t.portada || det.portada, year: t.anio || album.anio });
      });
    });
    modalBody.querySelectorAll("[data-m-dl]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const t = temas[Number(btn.dataset.mDl)];
        btn.disabled = true;
        btn.textContent = "Cola";
        await ytm.bajar({ tipo: "tema", id: t.id, titulo: t.titulo, artista: t.artista, portada: t.portada });
        refreshDlBadge();
      });
    });
  } catch (e) {
    modalBody.innerHTML = `<div class="empty-state">${esc(e.message)}</div><button class="btn-sm" onclick="document.getElementById('modal-dialog').close()">Cerrar</button>`;
  }
}

// --- Vista: BIBLIOTECA ---
function collectionHeader(record, tracks, playlist) {
  let currentTracks = tracks.slice();
  const name = record.name || record.title;
  const prefix = playlist ? "pl" : "alb";
  const cover = esc(coverUrl(record.coverArt || record.id, 300));
  const duration = formatTotalDuration(currentTracks.reduce((acc,s)=>acc + (Number(s.duration)||0),0));
  const meta = [record.year,currentTracks.length+" temas",duration].filter(Boolean).map(esc).join(" · ");
  mainEl.innerHTML = `<button type="button" class="hero-back" data-back>${icon("back",15)} Volver</button>
    <div class="hero-header hero-banner collection">
      <img class="hero-backdrop" src="${cover}" alt="">
      <img class="hero-cover" src="${cover}" alt="">
      <div class="collection-text">
        <span class="overline">${playlist ? "Playlist" : "Álbum"}</span>
        <h1 title="${esc(name)}">${esc(name)}</h1>
        ${record.artistId ? `<button class="link-btn truncate" id="alb-go-artist">${esc(record.artist)}</button>` :
            `<span class="truncate">${esc(record.artist || record.owner)}</span>`}
        <div class="muted small">${meta}</div>
      </div>
      <div class="collection-controls">
        <button class="btn-primary" id="${prefix}-play-all">${icon("play",15)} Reproducir</button>
        <button class="btn-icon" id="${prefix}-shuffle" title="Aleatorio" aria-label="Aleatorio">${icon("shuffle")}</button>
        <button class="btn-icon" id="${prefix}-enqueue" title="A la cola" aria-label="Añadir a la cola">${icon("queue")}</button>
        <button class="btn-icon" id="${prefix}-lyrics" title="Ver letra" aria-label="Mostrar letra">${icon("lyrics")}</button>
        ${playlist ? "" : `<button class="btn-icon" id="alb-star" aria-label="Favorito" title="Favorito" aria-pressed="${Boolean(record.starred)}">${icon("like")}</button>`}
        <button class="btn-icon" id="collection-more" aria-label="Más opciones" title="Más opciones">${icon("more")}</button>
      </div>
    </div>
    <div class="list" id="${prefix}-songs"></div>`;
  const button = action => document.getElementById(prefix + "-" + action);
  const songsEl = button("songs");
  const canReorder = Boolean(playlist && currentTracks.length > 1);
  let applyPlaylistOrder = null;

  const paintSongs = () => {
    if (!currentTracks.length) {
      songsEl.innerHTML = '<div class="empty-state">Todavía no hay temas.</div>';
      return;
    }
    songsEl.innerHTML = "";
    mountSongs(songsEl, currentTracks, {
      playlistId: playlist ? record.id : null,
      reorderable: canReorder,
      onReorder: applyPlaylistOrder,
    });
  };

  if (playlist) {
    applyPlaylistOrder = async (nextTracks, label = "Playlist reordenada", focusIdx = null) => {
      const prev = currentTracks;
      currentTracks = nextTracks.slice();
      paintSongs();
      if (focusIdx !== null) {
        songsEl.querySelector(`[data-drag-handle="${focusIdx}"]`)?.focus();
      }
      try {
        const { reorderPlaylist } = await import("./listening.js");
        await reorderPlaylist(ui, record.id, prev, currentTracks, {
          label,
          onApplied: (applied) => {
            const sameOrder = applied.length === currentTracks.length &&
              applied.every((t, i) => String(t.id) === String(currentTracks[i]?.id));
            currentTracks = applied.slice();
            if (!sameOrder) {
              paintSongs();
              if (focusIdx !== null) {
                songsEl.querySelector(`[data-drag-handle="${focusIdx}"]`)?.focus();
              }
            }
          },
          onRevert: (reverted) => {
            currentTracks = reverted.slice();
            paintSongs();
          },
        });
      } catch (err) {
        currentTracks = prev.slice();
        paintSongs();
        toast(err?.message || "No se pudo reordenar la playlist");
      }
    };
    bindDragReorder(songsEl, {
      rowSelector: ".track-row.reorderable",
      idxAttr: "data-idx",
      canStart: () => currentTracks.length > 1,
      onMove: (from, to) => {
        if (from === to || to < 0 || to >= currentTracks.length) return;
        const keepFocus = songsEl.contains(document.activeElement) && document.activeElement?.matches?.("[data-drag-handle]");
        void applyPlaylistOrder(moveItem(currentTracks, from, to), "Playlist reordenada", keepFocus ? to : null);
      },
    });
  }

  button("play-all").onclick = () => player.playQueue(currentTracks);
  button("shuffle").onclick = () => player.playShuffled(currentTracks);
  button("enqueue").onclick = () => player.addManyToQueue(currentTracks);
  button("lyrics").onclick = toggleLyricsDrawer;
  for (const key of ["play-all","shuffle","enqueue"]) button(key).disabled = !currentTracks.length;
  document.getElementById("collection-more").onclick = () => {
    const sortMenu = canReorder ? `
      <details class="collection-check">
        <summary>Ordenar playlist</summary>
        <div class="stack gap-xs" style="padding-top:8px">
          <button type="button" class="side-action" data-pl-sort="title">Por título (A–Z)</button>
          <button type="button" class="side-action" data-pl-sort="artist">Por artista (A–Z)</button>
          <button type="button" class="side-action" data-pl-sort="album">Por álbum (A–Z)</button>
          <button type="button" class="side-action" data-pl-sort="duration">Por duración (corta → larga)</button>
          <button type="button" class="side-action" data-pl-sort="reverse">Invertir orden actual</button>
        </div>
      </details>` : "";
    modalBody.innerHTML = `<div class="row between"><h3 class="truncate">${esc(name)}</h3>
      <button class="btn-icon" aria-label="Cerrar">${icon("close")}</button></div>
      ${sortMenu}
      ${currentTracks.length ? '<details class="collection-check"><summary>Revisar pistas y formatos</summary><div></div></details>' : ""}
      <button class="side-action danger" id="${prefix}-delete">${icon("delete")} ${playlist?"Eliminar playlist":"Borrar de la biblioteca"}</button>`;
    modalBody.querySelector("button").onclick = () => modalDialog.close();
    modalBody.querySelectorAll("[data-pl-sort]").forEach((btn) => {
      btn.onclick = () => {
        const mode = btn.dataset.plSort;
        const coll = new Intl.Collator("es", { sensitivity: "base", numeric: true });
        let sorted;
        let label;
        if (mode === "reverse") {
          sorted = currentTracks.slice().reverse();
          label = "Orden de la playlist invertido";
        } else if (mode === "duration") {
          sorted = currentTracks.slice().sort((a, b) => (Number(a.duration) || 0) - (Number(b.duration) || 0));
          label = "Playlist ordenada por duración";
        } else {
          sorted = currentTracks.slice().sort((a, b) => coll.compare(a[mode] || "", b[mode] || ""));
          const names = { title: "título", artist: "artista", album: "álbum" };
          label = `Playlist ordenada por ${names[mode] || mode}`;
        }
        modalDialog.close();
        void applyPlaylistOrder?.(sorted, label);
      };
    });
    const report = modalBody.querySelectorAll(".collection-check")[canReorder ? 1 : 0];
    if (report) report.ontoggle = () => {
      if (!report.open) return;
      const { formats, repeats, low, gaps } = inspectCollection(currentTracks,playlist);
      const section = (title, items) => items.length ? `
        <h4>${title} (${items.length})</h4>
        ${items.slice(0,20).map(value=>`<div class="truncate">${esc(value)}</div>`).join("")}
        ${items.length > 20 ? "<small>Se muestran los primeros 20.</small>" : ""}` : "";
      report.querySelector("div").innerHTML = `
        <p>${formats.map(([ext,n])=>esc(ext)+" × "+n).join(" · ")}</p>
        ${section("Pistas repetidas",repeats)}
        ${section("Saltos de numeración",gaps)}
        ${section("Menos de 128 kbps",low)}
        <p class="muted small">Según las etiquetas. El formato y el bitrate no demuestran la calidad del audio.</p>`;
    };
    button("delete").onclick = () => playlist ? confirmDeletePlaylist(record.id,name) : confirmModal({
      title:"Borrar álbum",text:`¿Borrar «${name}» de la biblioteca? Se moverá a la papelera.`,
      action:async()=>{
        await ytm.borrar("album",record.id);
        invalidateCatalog();
        toast("Álbum movido a la papelera");
        navigate("#library");
      },
    });
    modalDialog.showModal();
  };
  paintSongs();
}

async function renderAlbumDetail(id) {
  const { signal } = routeController;
  mainEl.innerHTML = '<div class="empty-state">Cargando álbum…</div>';
  const album = await sub.album(id);
  if (signal.aborted) return;
  collectionHeader(album, album.song || [], false);
  document.getElementById("alb-go-artist")?.addEventListener("click", () => navigate("#artist/" + encodeURIComponent(album.artistId)));
  const star = document.getElementById("alb-star");
  star.onclick = async () => {
    const active = star.getAttribute("aria-pressed") === "true";
    star.disabled = true;
    try {
      await (active ? sub.unstar(id,"album") : sub.star(id,"album"));
      invalidateCatalog();
      star.setAttribute("aria-pressed", String(!active));
      toast(active ? "Quitado de favoritos" : "Álbum guardado en favoritos");
    } catch { toast("No se pudo actualizar el favorito"); }
    finally { star.disabled = false; }
  };
}

async function renderArtistDetail(id) {
  const token = ++artistRenderSeq;
  mainEl.innerHTML = `<div class="empty-state">Cargando artista...</div>`;
  try {
    const [art, subs, jobs] = await Promise.all([
      sub.artist(id),
      ytm.suscripciones().catch(() => []),
      ytm.cola().catch(() => []),
    ]);
    if (token !== artistRenderSeq) return;
    const albums = art.album || [];
    const searchRes = await sub.search(art.name, { artistCount: 0, albumCount: 0, songCount: 60 }).catch(() => ({}));
    if (token !== artistRenderSeq) return;
    const artistNorm = (art.name || "").toLowerCase();
    const artistSongs = (searchRes.song || []).filter(
      (s) => (s.artist || "").toLowerCase().includes(artistNorm) || s.artistId === id
    );

    let resolvedCid = "";
    let followState = findArtistFollowState(subs, jobs, { cid: resolvedCid, name: art.name });
    if (followState.sub?.id) resolvedCid = followState.sub.id;

    const goYTSearch = () => {
      ytState = { q: art.name, data: null, pageAlbums: 0, pageSongs: 0 };
      navigate("#yt");
    };

    const updateSubtitle = () => {
      const subEl = document.getElementById("art-sub-meta");
      if (!subEl) return;
      const followTxt = followState.sub?.desde ? ` · Siguiendo desde ${followState.sub.desde}` : "";
      subEl.textContent = `${albums.length} álbumes · ${artistSongs.length} canciones en biblioteca${followTxt}`;
    };

    mainEl.innerHTML = `
      <div class="hero-header hero-banner">
        <img class="hero-backdrop" src="${esc(coverUrl(art.coverArt || art.id, 300))}" alt="" aria-hidden="true">
        <img class="hero-cover" src="${esc(coverUrl(art.coverArt || art.id, 300))}" alt="">
        <div>
          <button class="hero-back" type="button" data-back>← Volver</button>
          <h1>${esc(art.name)}</h1>
          <div class="muted section" id="art-sub-meta"></div>
          <div class="row gap-sm wrap">
            ${artistSongs.length ? `<button class="btn-primary" id="art-play-all">▶ Reproducir todo</button>` : ""}
            ${artistSongs.length > 1 ? `<button class="btn-sm" id="art-shuffle">⇄ Aleatorio</button>` : ""}
            ${artistSongs.length ? `<button class="btn-sm accent" id="art-radio">📻 Radio del artista</button>` : ""}
            ${gustoArtistaHTML(art.name)}
            <span class="row gap-xs wrap follow-actions" id="art-follow-controls"></span>
            <button class="btn-sm" id="art-yt">Buscar en YT</button>
          </div>
        </div>
      </div>
      ${
        albums.length
          ? `<section class="section">
              <h2>Álbumes en tu biblioteca</h2>
              <div class="grid">${albums.map((a) => albumCardHTML(a)).join("")}</div>
            </section>`
          : ""
      }
      ${
        artistSongs.length
          ? `<section class="section">
              <h2>Canciones en tu biblioteca</h2>
              <div class="list" id="art-songs">${artistSongs.map((s, i) => songRowHTML(s, i)).join("")}</div>
            </section>`
          : ""
      }
      <section class="section" id="art-yt-section">
        <h2>En YouTube Music</h2>
        <div class="empty-state">Cargando discografía de YouTube Music...</div>
      </section>
    `;

    updateSubtitle();
    const followControlsEl = document.getElementById("art-follow-controls");
    const bindFollow = () => {
      bindFollowControls(followControlsEl, {
        getCid: () => resolvedCid,
        getName: () => art.name,
        getState: () => followState,
        primaryFollow: !artistSongs.length,
        onStateChange: (next) => {
          followState = next;
          updateSubtitle();
        },
      });
    };
    bindFollow();

    bindAlbumCards(mainEl);
    if (artistSongs.length) {
      bindSongRows(artistSongs, document.getElementById("art-songs"), { asSingle: false });
      document.getElementById("art-play-all")?.addEventListener("click", () => player.playQueue(artistSongs, 0));
      document.getElementById("art-shuffle")?.addEventListener("click", () => player.playShuffled(artistSongs));
      document.getElementById("art-radio")?.addEventListener("click", () => {
        offerRadio(artistSongs[0]);
      });
    }
    document.getElementById("art-yt")?.addEventListener("click", goYTSearch);

    const ytSectionEl = document.getElementById("art-yt-section");
    (resolvedCid ? ytm.artista(resolvedCid) : ytm.artistaPorNombre(art.name))
      .then((ytArt) => {
        if (token !== artistRenderSeq) return;
        if (ytArt?.id) {
          resolvedCid = ytArt.id;
          followState = findArtistFollowState(subs, jobs, { cid: resolvedCid, name: art.name });
          bindFollow();
          updateSubtitle();
        }
        renderYTDiscographySection(ytSectionEl, ytArt, {
          showHeaderLink: true,
          onFallbackSearch: goYTSearch,
        });
      })
      .catch(() => {
        if (token !== artistRenderSeq || !ytSectionEl) return;
        ytSectionEl.innerHTML = `
          <div class="section-head">
            <h2>En YouTube Music</h2>
          </div>
          <div class="empty-state">
            No se pudo cargar automáticamente la discografía en YouTube Music.
            <div style="margin-top:12px">
              <button class="btn-sm" id="art-yt-retry-search">Buscar "${esc(art.name)}" en YT</button>
            </div>
          </div>`;
        document.getElementById("art-yt-retry-search")?.addEventListener("click", goYTSearch);
      });
  } catch (e) {
    if (token !== artistRenderSeq) return;
    mainEl.innerHTML = `<div class="empty-state">${esc(e.message)}</div>`;
  }
}

async function renderPlaylistDetail(id) {
  const { signal } = routeController;
  mainEl.innerHTML = '<div class="empty-state">Cargando playlist…</div>';
  const list = await sub.playlist(id);
  if (!signal.aborted) collectionHeader(list,list.entry || [],true);
}

// --- Modales ---
async function openSongMenu(song, { playlistId = null, playlistIdx = -1, tracks = [], onReorder = null } = {}) {
  const canMoveInPl = Boolean(playlistId && onReorder && tracks.length > 1 && playlistIdx >= 0);
  const canMoveUp = canMoveInPl && playlistIdx > 0;
  const canMoveDown = canMoveInPl && playlistIdx < tracks.length - 1;
  modalBody.innerHTML = `
    <div class="row between">
      <h3 class="truncate">${esc(song.title)}</h3>
      <button class="btn-icon" id="sm-close" aria-label="Cerrar">${icon("close")}</button>
    </div>
    <div class="muted small truncate">${esc(song.artist || "")}${song.album ? ` · ${esc(song.album)}` : ""}</div>
    <button class="side-action" id="sm-play">${icon("play")} Reproducir ahora</button>
    <button class="side-action" id="sm-radio" ${player.state.remote ? "disabled" : ""}>${icon("radio")} ${player.state.mode === "radio" && player.state.queue[player.state.index]?.id === song.id ? "Ver radio" : "Radio desde este tema"}</button>
    <button class="side-action" id="sm-next">${icon("next")} Reproducir a continuación</button>
    <button class="side-action" id="sm-queue">${icon("queue")} Añadir al final de la cola</button>
    <button class="side-action" id="sm-pl">${icon("playlist")} Añadir a una playlist</button>
    ${song.albumId ? `<button class="side-action" id="sm-alb">${icon("disc")} Ir al álbum</button>` : ""}
    ${song.artistId ? `<button class="side-action" id="sm-art">${icon("artist")} Ir al artista</button>` : ""}
    ${canMoveUp ? `<button class="side-action" id="sm-move-up">${icon("up")} Subir posición</button>` : ""}
    ${canMoveDown ? `<button class="side-action" id="sm-move-down">${icon("moveDown")} Bajar posición</button>` : ""}
    ${canMoveUp ? `<button class="side-action" id="sm-move-top">${icon("up")} Mover al principio</button>` : ""}
    ${canMoveDown ? `<button class="side-action" id="sm-move-bottom">${icon("moveDown")} Mover al final</button>` : ""}
    ${playlistId ? `<button class="side-action" id="sm-rem-pl">${icon("close")} Quitar de esta playlist</button>` : ""}
    <button class="side-action" style="color:var(--danger)" id="sm-del">${icon("delete")} Borrar de biblioteca</button>
  `;
  modalDialog.showModal();
  document.getElementById("sm-close").addEventListener("click", () => modalDialog.close());
  document.getElementById("sm-move-up")?.addEventListener("click", () => {
    modalDialog.close();
    void onReorder(moveItem(tracks, playlistIdx, playlistIdx - 1), "Canción movida arriba");
  });
  document.getElementById("sm-move-down")?.addEventListener("click", () => {
    modalDialog.close();
    void onReorder(moveItem(tracks, playlistIdx, playlistIdx + 1), "Canción movida abajo");
  });
  document.getElementById("sm-move-top")?.addEventListener("click", () => {
    modalDialog.close();
    void onReorder(moveItem(tracks, playlistIdx, 0), "Canción movida al principio");
  });
  document.getElementById("sm-move-bottom")?.addEventListener("click", () => {
    modalDialog.close();
    void onReorder(moveItem(tracks, playlistIdx, tracks.length - 1), "Canción movida al final");
  });
  document.getElementById("sm-play").addEventListener("click", () => {
    modalDialog.close();
    player.playSingle(song);
    openQueueDrawer({ onlyDesktop: true });
  });
  document.getElementById("sm-radio").addEventListener("click", () => offerRadio(song));
  document.getElementById("sm-next").addEventListener("click", () => {
    modalDialog.close();
    player.addToQueue(song, true);
  });
  document.getElementById("sm-queue").addEventListener("click", () => {
    modalDialog.close();
    player.addToQueue(song, false);
  });
  document.getElementById("sm-alb")?.addEventListener("click", () => {
    modalDialog.close();
    navigate(`#album/${encodeURIComponent(song.albumId)}`);
  });
  document.getElementById("sm-art")?.addEventListener("click", () => {
    modalDialog.close();
    navigate(`#artist/${encodeURIComponent(song.artistId)}`);
  });
  document.getElementById("sm-rem-pl")?.addEventListener("click", async e => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const { removeFromPlaylist } = await import("./listening.js");
      if (!btn.isConnected || !modalDialog.open) return;
      modalDialog.close();
      removeFromPlaylist(ui, playlistId, playlistIdx, tracks);
    } catch {
      btn.disabled = false;
      toast("No se pudo preparar el cambio. Inténtalo de nuevo.");
    }
  });
  document.getElementById("sm-pl").addEventListener("click", async () => {
    const opener = document.getElementById("sm-pl");
    let pls;
    try { pls = await sub.playlists(); }
    catch { opener.textContent = "No se pudo abrir. Reintentar"; return; }
    if (!opener.isConnected || !modalDialog.open) return;
    modalBody.innerHTML = `
      <div class="row between"><h3>Elegir playlist</h3><button class="btn-icon" id="plm-c" aria-label="Cerrar">✕</button></div>
      <div class="row gap-xs">
        <input class="input" id="plm-new-name" placeholder="Nueva playlist con este tema...">
        <button class="btn-primary" id="plm-create">Crear</button>
      </div>
      <div class="list" style="max-height:46vh;overflow:auto">
        ${
          pls.length
            ? pls.map((p) => `<button class="side-action" data-add-pl="${esc(p.id)}">${esc(p.name)} <span class="muted small">${p.songCount || 0}</span></button>`).join("")
            : `<div class="empty-state">No tienes playlists todavía</div>`
        }
      </div>`;
    document.getElementById("plm-c").addEventListener("click", () => modalDialog.close());
    document.getElementById("plm-create").addEventListener("click", async () => {
      const name = document.getElementById("plm-new-name").value.trim();
      if (!name) return;
      await sub.createPlaylist(name, [song.id]);
      modalDialog.close();
      toast(`Playlist "${name}" creada`);
      refreshPlaylists();
    });
    modalBody.querySelectorAll("[data-add-pl]").forEach((b) => {
      b.addEventListener("click", async () => {
        await sub.updatePlaylist(b.dataset.addPl, { songIdToAdd: song.id });
        modalDialog.close();
        toast("Añadido a playlist");
      });
    });
  });
  document.getElementById("sm-del").addEventListener("click", () => {
    confirmModal({
      title: "Borrar tema",
      text: `¿Borrar “${song.title}” de la biblioteca? Se moverá a la papelera.`,
      action: async () => {
        await ytm.borrar("tema", song.id);
        invalidateCatalog();
        document.querySelectorAll(`.track-row[data-song-id="${CSS.escape(String(song.id))}"]`).forEach((n) => n.remove());
        toast("Tema movido a papelera");
        handleRoute();
      },
    });
  });
}

// ---------- textos de trabajos (cola / importacion) ----------
const ESTADOS_TRABAJO = { "en cola": "En cola", bajando: "Descargando", listo: "Terminado", error: "Error" };
const CLASE_ESTADO = { "en cola": "wait", bajando: "run", listo: "ok", error: "err" };
function capitalizar(t) {
  t = String(t || "").trim();
  return t ? t.charAt(0).toUpperCase() + t.slice(1) : "";
}
function estadoTrabajo(e) {
  return ESTADOS_TRABAJO[e] || capitalizar(e);
}
function pillEstado(e) {
  return `<span class="job-pill job-pill-${CLASE_ESTADO[e] || "wait"}">${esc(estadoTrabajo(e))}</span>`;
}
function nombreTema(f) {
  return String(f || "")
    .replace(/\s*\[[^\]]*\]\s*$/, "")
    .replace(/\.(opus|m4a|mp3|flac|ogg|webm|aac)$/i, "")
    .replace(/^\d{1,3} - /, "")
    .trim();
}
// Convierte una linea de log de ytm-import en texto para personas.
function lineaLegible(linea) {
  const l = String(linea || "").trim();
  if (!l) return "";
  const reglas = [
    [/^\+\s*(.+)$/, (m) => `Descargado: ${nombreTema(m[1])}`],
    [/^=\s*ya estaba(?: \(mismo tema, otro video\))?:\s*(.+)$/, (m) => `Ya estaba en la biblioteca: ${nombreTema(m[1])}`],
    [/^=\s*saltado[^:]*:\s*(.+)$/, (m) => `Omitido (ya conocido): ${m[1]}`],
    [/^=\s*(.+)$/, (m) => `Ya estaba en la biblioteca: ${nombreTema(m[1])}`],
    [/^~\s*(.+)$/, (m) => `Actualizado: ${nombreTema(m[1])}`],
    [/^\?\s*no encontrado:\s*(.+)$/, (m) => `No encontrado: ${m[1]}`],
    [/^\?\s*dudoso:\s*(.+?)\s+->\s+(.+)$/, (m) => `Dudoso: ${m[1]} → ${m[2]}`],
    [/^!\s*error de red\/API, reintentable:\s*(.+)$/, (m) => `Error de red (reintentable): ${m[1]}`],
    [/^!\s*fallo\s+\S+:\s*(.+)$/, (m) => `Fallo al descargar: ${m[1]}`],
    [/^!\s*busqueda fallida '(.+)':.*$/, (m) => `Búsqueda fallida: ${m[1]}`],
    [/^>>\s*'(.+)':\s*(\d+) temas/, (m) => `Leyendo «${m[1]}»: ${m[2]} temas`],
    [/^===\s*\S+\s+(.+)$/, (m) => `Revisando ${m[1]}`],
    [/^ytm-import salio con codigo (\d+)/, (m) => `El proceso terminó con error (código ${m[1]})`],
  ];
  for (const [re, fmt] of reglas) {
    const m = l.match(re);
    if (m) return fmt(m);
  }
  return capitalizar(l.replace(/^[!?~=+>\-\s]+/, ""));
}
function progresoTrabajo(j) {
  const total = j.total || 0;
  const hechos = j.hechos || 0;
  const pct = total ? Math.min(100, Math.round((hechos * 100) / total)) : null;
  let meta;
  if (j.estado === "en cola") meta = "Esperando turno…";
  else if (total) meta = j.estado === "bajando" ? `${hechos} de ${total} temas · ${pct}%` : `${hechos} de ${total} temas`;
  else meta = hechos ? `${hechos} ${hechos === 1 ? "tema" : "temas"}` : j.estado === "bajando" ? "Preparando…" : "";
  return { pct, meta };
}
function resumenChips(r) {
  if (!r) return "";
  const chip = (n, txt, cls) => (n ? `<span class="imp-chip ${cls}"><b>${n}</b> ${txt}</span>` : "");
  return `<div class="imp-chips">${chip(r.encontrados, "encontrados", "ok")}${chip(r.dudosos, "dudosos", "warn")}${chip(
    r.no_encontrados,
    "no encontrados",
    "err"
  )}${chip(r.errores, "error de red", "err")}${chip(r.fallidos, "fallos", "err")}</div>`;
}

function jobRowInner(j) {
  const { pct, meta } = progresoTrabajo(j);
  const activo = j.estado === "en cola" || j.estado === "bajando";
  const detalle = j.ultima && (activo || j.estado === "error") ? lineaLegible(j.ultima) : "";
  const sub = [j.artista, meta].filter(Boolean).join(" · ");
  return `<img class="track-thumb" src="${esc(j.portada || "/static/icon.svg")}" alt="">
    <div class="track-info job-info">
      <div class="job-head"><span class="track-title truncate">${esc(j.titulo)}</span>${pillEstado(j.estado)}</div>
      ${sub ? `<div class="track-sub truncate">${esc(sub)}</div>` : ""}
      ${activo ? `<div class="imp-bar${pct === null ? " indet" : ""}"><span style="width:${pct ?? 100}%"></span></div>` : ""}
      ${detalle ? `<div class="job-now truncate${j.estado === "error" ? " err" : ""}" title="${esc(detalle)}">${esc(detalle)}</div>` : ""}
      ${!activo && j.resumen ? resumenChips(j.resumen) : ""}
    </div>`;
}

function jobKey(job) {
  return JSON.stringify([job.modo, job.id, job.creado]);
}

function updateDownloadsListInPlace(listEl, jobs) {
  if (!jobs.length) {
    listEl.innerHTML = '<div class="empty-state">Sin descargas recientes</div>';
    return;
  }
  listEl.querySelector(".empty-state")?.remove();
  const rows = new Map(Array.from(listEl.children, el => [el.dataset.jobId, el]));
  jobs.forEach((job, i) => {
    const key = jobKey(job);
    const row = rows.get(key) || document.createElement("div");
    rows.delete(key);
    row.className = "track-row compact job-row";
    row.dataset.jobId = key;
    const html = jobRowInner(job);
    if (row.dataset.sig !== html) {
      row.innerHTML = html;
      row.dataset.sig = html;
    }
    if (listEl.children[i] !== row) listEl.insertBefore(row, listEl.children[i] || null);
  });
  rows.forEach(row => row.remove());
}

function openDownloadsModal() {
  modalBody.innerHTML = `
    <div class="row between">
      <h3>Cola de descargas</h3>
      <button class="btn-icon" id="dl-close" aria-label="Cerrar">✕</button>
    </div>
    <div id="dl-problem" class="hidden"><span>Sin conexión con la cola.</span> <button class="btn-sm">Reintentar</button></div>
    <div class="list" id="dl-modal-list" style="max-height:55vh;overflow:auto"><div class="empty-state">Consultando…</div></div>`;
  modalDialog.showModal();
  document.getElementById("dl-close").onclick = () => modalDialog.close();
  document.querySelector("#dl-problem button").onclick = refreshDlBadge;
  refreshDlBadge();
}

async function openFollowingModal() {
  modalBody.innerHTML = `
    <section class="settings-sheet following-sheet" aria-label="Siguiendo">
      <header class="set-head">
        <h2>Siguiendo <small id="fol-count"></small></h2>
        <button class="btn-icon" id="fol-close" aria-label="Cerrar">✕</button>
      </header>
      <div class="fol-controls">
        <input type="search" class="input" id="fol-filter" placeholder="Filtrar artistas y listas" aria-label="Filtrar artistas y listas">
        <button class="btn-primary" id="fol-toggle" aria-expanded="false" aria-controls="fol-form">+ Seguir</button>
      </div>
      <div class="set-scroll" id="fol-scroll">
        <form id="fol-form" hidden>
          <label for="fol-input">Nombre de artista o enlace de YouTube</label>
          <input class="input" id="fol-input" required>
          <div class="follow-modal-actions">
            <button class="btn-primary" id="fol-add">Seguir novedades</button>
            <button class="btn-sm accent" id="fol-add-all">Seguir y bajar todo</button>
          </div>
        </form>
        <div id="fol-list"></div>
        <div class="empty-state" id="fol-status" role="status">Cargando…</div>
      </div>
    </section>`;
  const get = id => modalBody.querySelector("#fol-" + id);
  const list = get("list"), status = get("status"), filter = get("filter");
  const form = get("form"), toggle = get("toggle"), input = get("input");
  const controller = new AbortController();
  const live = () => modalDialog.open && list.isConnected && !controller.signal.aborted;
  const pending = new Set();
  let active = 0;
  function pump() {
    while (live() && active < 3 && pending.size) {
      const badge = pending.values().next().value;
      pending.delete(badge);
      if (!badge.isConnected || !badge.offsetWidth) continue;
      observer.unobserve(badge);
      active++;
      ytm.retrato(badge.dataset.avatar, controller.signal).then(({avatar}) => {
        if (!avatar || !live() || !badge.isConnected) return;
        const img = new Image();
        img.alt = "";
        img.loading = "lazy";
        img.decoding = "async";
        img.referrerPolicy = "no-referrer";
        img.onerror = () => img.remove();
        badge.append(img);
        img.src = avatar;
      }).catch(() => {}).finally(() => { active--; pump(); });
    }
  }
  const observer = new IntersectionObserver(entries => {
    for (const {target, isIntersecting} of entries) {
      if (isIntersecting) pending.add(target);
      else pending.delete(target);
    }
    pump();
  }, {root:get("scroll"), rootMargin:"100px"});
  function cleanup() {
    observer.disconnect();
    pending.clear();
    controller.abort();
    modalDialog.removeEventListener("close", closed);
  }
  function closed() { if (!live()) cleanup(); }
  modalDialog.addEventListener("close", closed);
  modalDialog.showModal();
  get("close").onclick = () => modalDialog.close();
  function showForm(show) {
    form.hidden = !show;
    toggle.setAttribute("aria-expanded", String(show));
    toggle.textContent = show ? "Cancelar" : "+ Seguir";
    get("scroll").scrollTop = 0;
  }
  toggle.onclick = () => { showForm(form.hidden); if (!form.hidden) input.focus(); };
  form.onsubmit = async event => {
    event.preventDefault();
    const texto = input.value.trim();
    if (!texto || input.disabled) return;
    const todo = event.submitter === get("add-all");
    for (const el of form.elements) el.disabled = true;
    try {
      await ytm.seguir({ texto, todo });
      toast(todo ? "Suscripción y descarga encoladas" : "Suscripción encolada");
      refreshDlBadge();
      if (live()) { cleanup(); openFollowingModal(); }
    } catch (err) {
      for (const el of form.elements) el.disabled = false;
      if (live()) toast(err.message || "Error al seguir");
    }
  };
  filter.disabled = true;
  try {
    const subs = await ytm.suscripciones(controller.signal);
    if (!live()) return;
    list.innerHTML = subs.map((s, i) => {
      const artist = s.tipo === "artista";
      const tag = artist ? "button" : "div";
      const name = s.nombre || s.id;
      const letters = name.trim().split(/\s+/).slice(0,2).map(w => [...w][0]).join("").toUpperCase();
      return `<article class="fol-card">
        <${tag} class="follow-link-btn" ${artist ? `data-fol-open="${esc(s.id)}"` : ""}>
          <span class="fol-photo" aria-hidden="true" style="--hue:${(i*67+212)%360}" ${artist ? `data-avatar="${esc(s.id)}"` : ""}>${artist ? esc(letters) : "♫"}</span>
          <span class="fol-name"><strong>${esc(name)}</strong>
            <small>${artist ? "Artista" : "Lista"}${s.revisado ? " · Revisado " + esc(s.revisado) : ""}</small>
          </span>
        </${tag}>
        <button class="btn-sm" data-unfollow="${esc(s.id)}" aria-label="Dejar de seguir a ${esc(name)}">Dejar</button>
      </article>`;
    }).join("");
    const cards = [...list.children];
    cards.forEach((card, i) => {
      const s = subs[i];
      const open = card.querySelector("[data-fol-open]");
      if (open) {
        observer.observe(open.querySelector(".fol-photo"));
        open.onclick = () => { modalDialog.close(); navigate(`#yt-artist/${encodeURIComponent(s.id)}`); };
      }
      const leave = card.querySelector("[data-unfollow]");
      leave.onclick = () => {
        const panel = document.createElement("div");
        panel.className = "fol-confirm";
        panel.innerHTML = `<strong>¿Dejar de seguir a ${esc(s.nombre || s.id)}?</strong>
          <button class="btn-sm">Cancelar</button><button class="btn-sm danger">Dejar</button>`;
        card.replaceWith(panel);
        observer.unobserve(card.querySelector(".fol-photo"));
        cards[i] = panel;
        const [cancel, ok] = panel.querySelectorAll("button");
        cancel.focus();
        cancel.onclick = () => {
          panel.replaceWith(card);
          cards[i] = card;
          if (open && !card.querySelector("img")) observer.observe(card.querySelector(".fol-photo"));
          leave.focus();
        };
        ok.onclick = async () => {
          cancel.disabled = ok.disabled = true;
          try {
            await ytm.dejar(s.id);
            if (live()) { cleanup(); openFollowingModal(); }
          } catch (err) {
            cancel.disabled = ok.disabled = false;
            if (live()) toast(err.message || "Error al dejar de seguir");
          }
        };
      };
    });
    filter.disabled = !subs.length;
    filter.oninput = () => {
      const q = filter.value.normalize("NFD").replace(/\p{M}/gu,"").toLowerCase().trim();
      let count = 0;
      cards.forEach((card,i) => {
        card.hidden = !(subs[i].nombre || subs[i].id).normalize("NFD").replace(/\p{M}/gu,"").toLowerCase().includes(q);
        if (!card.hidden) count++;
      });
      get("count").textContent = q ? `${count} de ${subs.length}` : String(count);
      status.hidden = count > 0;
      status.textContent = subs.length ? "No hay coincidencias" : "Aún no sigues a ningún artista ni lista.";
    };
    filter.oninput();
    if (!subs.length) showForm(true);
  } catch {
    if (!live()) return;
    status.innerHTML = 'No se pudo cargar la lista. <button class="btn-sm">Reintentar</button>';
    status.querySelector("button").onclick = () => { cleanup(); openFollowingModal(); };
  }
}

function informeImportHtml(inf) {
  if (!inf) return "";
  const lista = (titulo, items, fmt, cls) =>
    items.length
      ? `<details class="imp-det ${cls}"><summary>${esc(titulo)} <span class="imp-det-n">${items.length}</span></summary><ul class="imp-list">${items
          .map((x) => `<li>${fmt(x)}</li>`)
          .join("")}</ul></details>`
      : "";
  const r = {
    encontrados: inf.n_encontrados ?? (inf.encontrados || []).length,
    dudosos: inf.n_dudosos || 0,
    no_encontrados: inf.n_no_encontrados || 0,
    errores: inf.n_errores || 0,
    fallidos: inf.n_fallidos || 0,
  };
  return `<div class="imp-report">
    ${resumenChips(r)}
    ${lista("No encontrados", inf.no_encontrados || [], (x) => esc(x), "err")}
    ${lista("Dudosos: revisa si son los correctos", inf.dudosos || [], (x) => `<span class="muted">${esc(x.pedido)}</span><span class="imp-arrow">→</span>${esc(x.elegido)}`, "warn")}
    ${lista("Error de red o de YouTube: vuelve a importar la lista", inf.errores || [], (x) => esc(x), "err")}
    ${lista("Fallos de descarga", inf.fallidos || [], (x) => esc(x), "err")}
  </div>`;
}

// Tarjeta de una importacion. Se actualiza en sitio para no cortar la animacion de la barra
// ni cerrar los <details> abiertos.
function pintarImportacion(box, st) {
  const fin = st.estado === "listo" || st.estado === "error";
  let card = box.querySelector(`.imp-card[data-imp-id="${CSS.escape(String(st.id))}"]`);
  if (!card) {
    box.insertAdjacentHTML(
      "beforeend",
      `<div class="imp-card" data-imp-id="${esc(st.id)}">
        <div class="imp-card-head"><span class="imp-card-title truncate"></span><span class="imp-card-pill"></span></div>
        <div class="imp-card-body"></div>
      </div>`
    );
    card = box.lastElementChild;
  }
  card.classList.toggle("is-error", st.estado === "error");
  card.classList.toggle("is-done", st.estado === "listo");
  card.querySelector(".imp-card-title").textContent = st.titulo || "Importación";
  const pill = pillEstado(st.estado);
  const pillEl = card.querySelector(".imp-card-pill");
  if (pillEl.innerHTML !== pill) pillEl.innerHTML = pill;
  const body = card.querySelector(".imp-card-body");
  if (fin) {
    if (body.dataset.fin === "1") return;
    body.dataset.fin = "1";
    const err = st.estado === "error" && st.ultima ? `<div class="job-now err">${esc(lineaLegible(st.ultima))}</div>` : "";
    body.innerHTML = `${err}${st.aviso ? `<div class="small imp-aviso">${esc(st.aviso)}</div>` : ""}${
      informeImportHtml(st.informe) || (st.estado === "listo" ? `<div class="small muted">${st.hechos || 0} temas procesados</div>` : "")
    }`;
    return;
  }
  const { pct, meta } = progresoTrabajo(st);
  if (!body.querySelector(".imp-bar")) {
    body.innerHTML = `<div class="imp-bar"><span></span></div><div class="imp-card-meta small muted"></div><div class="job-now truncate"></div>`;
  }
  const bar = body.querySelector(".imp-bar");
  bar.classList.toggle("indet", pct === null);
  bar.firstElementChild.style.width = `${pct ?? 100}%`;
  body.querySelector(".imp-card-meta").textContent = meta;
  const now = body.querySelector(".job-now");
  const txt = lineaLegible(st.ultima);
  now.textContent = txt;
  now.title = txt;
}

let impPoll = null;
function watchImport(id, box) {
  if (impPoll) clearInterval(impPoll);
  box.innerHTML = "";
  const tick = async () => {
    if (!box.isConnected) {
      clearInterval(impPoll);
      return;
    }
    try {
      const st = await ytm.importarEstado(id);
      pintarImportacion(box, st);
      if (st.estado === "listo" || st.estado === "error") {
        clearInterval(impPoll);
        refreshDlBadge();
      }
    } catch (err) {
      box.innerHTML = `<div class="error-text">${esc(err.message || "No se pudo leer el estado")}</div>`;
    }
  };
  impPoll = setInterval(tick, 2500);
  tick();
}

function detectarProveedor(texto) {
  let host = "";
  try {
    host = new URL(texto.trim()).hostname.toLowerCase();
  } catch {
    return null;
  }
  const es = (...hs) => hs.some((h) => host === h || host.endsWith("." + h));
  if (es("youtube.com", "youtu.be")) return { id: "yt", nombre: "YouTube / YouTube Music" };
  if (es("spotify.com", "spotify.link")) return { id: "spotify", nombre: "Spotify" };
  if (es("deezer.com", "deezer.page.link")) return { id: "deezer", nombre: "Deezer" };
  if (es("apple.com", "tidal.com", "amazon.com", "soundcloud.com")) return { id: "otro", nombre: "este servicio" };
  return null;
}

function aviso100Spotify(prov) {
  if (!prov) return "";
  if (prov.id === "spotify")
    return "Spotify solo deja leer los primeros 100 temas de una lista si no tienes Premium. Si la tuya es más larga, usa el paso 2 (Spotify completo).";
  if (prov.id === "otro")
    return "Apple Music, Tidal y otros no se importan por enlace: exporta la lista a CSV con tunemymusic.com y súbela en el paso 2.";
  return "";
}

let ytPoll = null;
function openImportModal() {
  if (impPoll) clearInterval(impPoll);
  if (ytPoll) clearInterval(ytPoll);
  modalBody.innerHTML = `
    <div class="row between">
      <h3>Importar música</h3>
      <button class="btn-icon" id="imp-close" aria-label="Cerrar">✕</button>
    </div>
    <p class="muted small imp-intro">Elige cómo traer tu música. Lo que no esté en la biblioteca se descarga y te avisamos de lo que no hemos encontrado.</p>
    <section class="imp-step">
      <div class="imp-step-title"><span class="imp-num">1</span> Pegar enlace</div>
      <div class="muted small">Una lista o álbum de YouTube, YouTube Music, Spotify o Deezer (tiene que ser pública).</div>
      <input class="input imp-input" id="imp-url" type="url" inputmode="url" autocomplete="off" placeholder="https://…">
      <div class="small imp-prov" id="imp-prov"></div>
      <input class="input imp-input" id="imp-name" maxlength="80" placeholder="Nombre de la playlist (opcional)">
      <label class="row between imp-check">
        <span class="small">Bajar en silencio (sin avisos)</span>
        <input type="checkbox" id="imp-silent">
      </label>
      <button class="btn-primary imp-btn" id="imp-go">Importar enlace</button>
      <button class="btn-sm imp-btn" id="link-list">Vincular sin descargar</button>
      <p class="muted small">Al abrir esta sección se revisa una lista pendiente cada vez, a partir de las 24 horas. Las novedades se guardan en este navegador. Pulsa una canción para buscarla.</p>
      <div id="linked-lists"></div>
    </section>
    <section class="imp-step">
      <div class="imp-step-title"><span class="imp-num">2</span> Spotify completo</div>
      <ol class="small imp-ol">
        <li>Abre <a href="https://exportify.net" target="_blank" rel="noopener noreferrer">exportify.net</a> e inicia sesión con tu cuenta de Spotify.</li>
        <li>Pulsa <b>Export</b> en la lista que quieras (o en todas).</li>
        <li>Sube aquí el fichero <b>.csv</b> que se descarga.</li>
      </ol>
      <label class="btn-sm imp-file" for="imp-file"><span id="imp-file-label">Elegir fichero CSV…</span></label>
      <input id="imp-file" type="file" accept=".csv,text/csv" hidden>
      <button class="btn-primary imp-btn" id="imp-csv-go">Subir CSV</button>
      <div class="muted small">También vale para Apple Music, Tidal y otros: exporta con tunemymusic.com (“Exportar a archivo”).</div>
    </section>
    <section class="imp-step" id="imp-yt-step">
      <div class="imp-step-title"><span class="imp-num">3</span> Conectar YouTube Music</div>
      <div class="muted small" id="imp-yt-info">Trae todas tus playlists y tus “Me gusta” de tu cuenta. Autorizas en google.com/device con un código; no compartimos tu contraseña.</div>
      <div id="imp-yt-code" class="imp-yt-code"></div>
      <button class="btn-primary imp-btn" id="imp-yt-go" disabled>Conectar YouTube Music</button>
      <div class="small muted" id="imp-yt-note"></div>
    </section>
    <div id="imp-status" class="imp-status" aria-live="polite"></div>`;
  modalDialog.showModal();
  const cerrarTodo = () => {
    if (impPoll) clearInterval(impPoll);
    if (ytPoll) clearInterval(ytPoll);
  };
  modalDialog.addEventListener("close", cerrarTodo, { once: true });
  document.getElementById("imp-close").addEventListener("click", () => modalDialog.close());
  setupImportSection();
  setupYtConnect();
}

function setupLinkedLists(url) {
  const root = document.getElementById("linked-lists");
  const add = document.getElementById("link-list");
  const key = userKey("mk-linked");
  const entries = () => {
    const data = read(key, []);
    return Array.isArray(data) ? data.filter(v=>v && typeof v.url === "string" && Array.isArray(v.temas)).slice(0,8) : [];
  };
  let busy = false;
  function save(list) {
    if (!write(key,list)) throw new Error("No hay espacio en este navegador para guardar la lista");
    paint();
  }
  async function check(link, initial=false) {
    if (busy) return;
    busy = add.disabled = true;
    root.setAttribute("aria-busy","true");
    try {
      const result = await apiJson("/api/web/vinculo", {method:"POST",body:JSON.stringify({url:link})});
      if (!root.isConnected) return;
      const all = entries();
      const old = all.find(item=>item.url===result.url);
      if (!initial && !old) return;
      if (!old && all.length>=8) throw new Error("Puedes vincular hasta ocho listas en este navegador");
      const added = old ? newTracks(old.temas,result.temas) : [];
      const pending = newTracks([],added.concat(old?.pending || [])).slice(0,500);
      save([{...result,pending,checked:Date.now()},...all.filter(item=>item.url!==result.url)]);
      if (initial) toast(old ? "Lista actualizada" : "Lista vinculada en este navegador");
    } catch (error) {
      if (!initial && root.isConnected) {
        write(key,entries().map(v=>v.url===link ? {...v,attempted:Date.now()} : v));
      }
      if (root.isConnected) toast(error.message || "No se pudo consultar la lista");
    } finally {
      busy = add.disabled = false;
      root.removeAttribute("aria-busy");
    }
  }
  function paint() {
    const list = entries();
    root.replaceChildren();
    for (const item of list) {
      const details = document.createElement("details");
      const pending = Array.isArray(item.pending) ? item.pending : [];
      details.innerHTML = `<summary>${esc(item.titulo)} · ${pending.length} ${pending.length===1?"novedad":"novedades"}</summary>
        <p class="muted small">${item.temas.length} temas · ${esc(new Date(item.checked).toLocaleDateString("es-ES"))} ${esc(item.aviso)}</p>
        <div class="row"><button class="btn-sm">Actualizar</button>
        <button class="btn-sm">Desvincular</button></div>
        <div class="linked-songs"></div>`;
      const [refresh, unlink] = details.querySelectorAll("button");
      refresh.onclick = ()=>check(item.url);
      unlink.onclick = ()=>{
        if (busy) return;
        try { save(entries().filter(v=>v.url!==item.url)); }
        catch (error) { toast(error.message); }
      };
      const songs = details.querySelector(".linked-songs");
      if (pending.length) {
        const clear = document.createElement("button");
        clear.className="link-btn";
        clear.textContent="Marcar novedades como leídas";
        clear.onclick=()=>{
          if (busy) return;
          try { save(entries().map(v=>v.url===item.url ? {...v,pending:[]} : v)); }
          catch (error) { toast(error.message); }
        };
        songs.append(clear);
      }
      for (const song of pending.length ? pending : item.temas) {
        const button=document.createElement("button");
        button.className="side-action";
        button.textContent=song.titulo+" · "+song.artista;
        button.onclick=()=>{ modalDialog.close(); ui.search(song.titulo+" "+song.artista); };
        songs.append(button);
      }
      root.append(details);
    }
  }
  add.onclick=()=>url.value.trim() ? check(url.value.trim(),true) : toast("Pega un enlace de playlist");
  paint();
  // Una consulta como máximo por apertura, empezando por la lista más antigua.
  const last = v=>v.attempted || v.checked;
  const due = entries().sort((a,b)=>last(a)-last(b)).find(v=>Date.now()-last(v)>86400000);
  if (due) check(due.url);
}

function setupImportSection() {
  const box = document.getElementById("imp-status");
  const url = document.getElementById("imp-url");
  setupLinkedLists(url);
  const file = document.getElementById("imp-file");
  const name = document.getElementById("imp-name");
  const silent = document.getElementById("imp-silent");
  const prov = document.getElementById("imp-prov");
  const fileLabel = document.getElementById("imp-file-label");
  url.addEventListener("input", () => {
    const p = detectarProveedor(url.value);
    const txt = url.value.trim() && !p ? "No reconozco ese enlace." : p ? `Detectado: ${p.nombre}` : "";
    prov.textContent = txt;
    prov.className = "small imp-prov" + (p && p.id === "otro" ? " imp-aviso" : "");
    const av = aviso100Spotify(p);
    if (av) {
      const div = document.createElement("div");
      div.className = "imp-aviso";
      div.textContent = av;
      prov.appendChild(div);
    }
  });
  file.addEventListener("change", () => {
    fileLabel.textContent = file.files[0] ? file.files[0].name : "Elegir fichero CSV…";
  });
  const lanzar = async (btn, accion) => {
    btn.disabled = true;
    const paso = btn.closest(".imp-step");
    if (paso) paso.after(box);
    try {
      const r = await accion();
      toast(r.duplicado ? "Esa lista ya se está importando" : "Importación encolada");
      if (r.aviso) setTimeout(() => toast(r.aviso), 2500);
      refreshDlBadge();
      watchImport(r.id, box);
      box.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (err) {
      box.innerHTML = `<div class="error-text">${esc(err.message || "Error al importar")}</div>`;
    } finally {
      btn.disabled = false;
    }
  };
  document.getElementById("imp-go").addEventListener("click", (ev) => {
    const u = url.value.trim();
    if (!u) {
      toast("Pega el enlace de una lista");
      return;
    }
    lanzar(ev.currentTarget, async () => {
      const r = await ytm.importarUrl(u, name.value.trim(), silent.checked);
      url.value = "";
      prov.textContent = "";
      return r;
    });
  });
  document.getElementById("imp-csv-go").addEventListener("click", (ev) => {
    const f = file.files[0];
    if (!f) {
      toast("Elige primero un fichero .csv");
      return;
    }
    lanzar(ev.currentTarget, async () => {
      const r = await ytm.importarCsv(f, name.value.trim(), silent.checked);
      file.value = "";
      fileLabel.textContent = "Elegir fichero CSV…";
      return r;
    });
  });
}

function watchCuentaJobs(ids, box) {
  if (impPoll) clearInterval(impPoll);
  const paso = document.getElementById("imp-yt-step");
  if (paso) paso.after(box);
  box.innerHTML = "";
  const tick = async () => {
    if (!box.isConnected) {
      clearInterval(impPoll);
      return;
    }
    try {
      const sts = await Promise.all(ids.map((id) => ytm.importarEstado(id)));
      sts.forEach((st) => pintarImportacion(box, st));
      const fin = sts.every((st) => st.estado === "listo" || st.estado === "error");
      if (fin) {
        clearInterval(impPoll);
        if (sts.some(st => st.estado === "listo")) invalidateCatalog();
        box.insertAdjacentHTML("beforeend", `<div class="small muted">Tus listas aparecerán en cuanto termine el escaneo de la biblioteca.</div>`);
        refreshDlBadge();
      }
    } catch (err) {
      box.innerHTML = `<div class="error-text">${esc(err.message || "No se pudo leer el estado")}</div>`;
    }
  };
  impPoll = setInterval(tick, 3000);
  tick();
}

async function setupYtConnect() {
  const btn = document.getElementById("imp-yt-go");
  const note = document.getElementById("imp-yt-note");
  const codeBox = document.getElementById("imp-yt-code");
  const box = document.getElementById("imp-status");
  let est = { configurado: false, conectada: false };
  try {
    est = await ytm.cuentaYtEstado();
  } catch (err) {
    note.textContent = err.message === "NO_AUTH" ? "Inicia sesión para conectar tu cuenta." : err.message;
    return;
  }
  if (!btn.isConnected) return;
  if (est.conectada) {
    btn.textContent = "Importar de nuevo mis listas";
    btn.disabled = false;
    note.innerHTML = est.puede_reemplazar === false
      ? "Tu cuenta ya está conectada."
      : `Tu cuenta ya está conectada. <button class="btn-sm" id="imp-yt-re">Volver a conectar otra cuenta</button>`;
  } else if (!est.configurado) {
    btn.textContent = "Conectar YouTube Music";
    btn.disabled = true;
    note.textContent = "Pendiente de configurar por el administrador";
    return;
  } else {
    btn.disabled = false;
  }
  const empezar = async (reemplazar) => {
    btn.disabled = true;
    codeBox.innerHTML = "";
    try {
      const r = await ytm.cuentaYtIniciar(reemplazar);
      codeBox.innerHTML = `
        <div class="small">1. Abre <a href="${esc(r.verification_url)}" target="_blank" rel="noopener noreferrer">${esc(r.verification_url)}</a></div>
        <div class="small">2. Escribe este código:</div>
        <div class="imp-code" id="imp-code-val">${esc(r.user_code)}</div>
        <div class="small muted" id="imp-yt-wait">Esperando a que autorices…</div>`;
      if (ytPoll) clearInterval(ytPoll);
      ytPoll = setInterval(async () => {
        if (!codeBox.isConnected) {
          clearInterval(ytPoll);
          return;
        }
        try {
          const e = await ytm.cuentaYtEstado();
          const wait = document.getElementById("imp-yt-wait");
          if (e.estado === "conectada") {
            clearInterval(ytPoll);
            est.conectada = true;
            codeBox.innerHTML = `<div class="small"><b>Cuenta conectada.</b> Importando tus listas y tus “Me gusta”…</div>`;
            btn.textContent = "Importar de nuevo mis listas";
            btn.disabled = false;
            if (e.trabajos && e.trabajos.length) watchCuentaJobs(e.trabajos, box);
          } else if (["denegado", "caducado", "error"].includes(e.estado)) {
            clearInterval(ytPoll);
            codeBox.innerHTML = `<div class="error-text">${
              e.estado === "denegado" ? "Has cancelado la autorización." : e.estado === "caducado" ? "El código ha caducado." : esc(e.error || "Error al conectar")
            } Vuelve a intentarlo.</div>`;
            btn.disabled = false;
          } else if (wait) {
            wait.textContent = `Esperando a que autorices… (caduca en ${Math.max(0, e.caduca_en || 0)} s)`;
          }
        } catch (err) {
          clearInterval(ytPoll);
          codeBox.innerHTML = `<div class="error-text">${esc(err.message || "Error")}</div>`;
          btn.disabled = false;
        }
      }, 4000);
    } catch (err) {
      codeBox.innerHTML = `<div class="error-text">${esc(err.message || "No se pudo iniciar")}</div>`;
      btn.disabled = false;
    }
  };
  btn.addEventListener("click", async () => {
    if (est.conectada) {
      btn.disabled = true;
      try {
        const r = await ytm.cuentaYtImportar();
        toast("Importación encolada");
        refreshDlBadge();
        watchCuentaJobs(r.trabajos, box);
      } catch (err) {
        box.innerHTML = `<div class="error-text">${esc(err.message || "Error al importar")}</div>`;
      } finally {
        btn.disabled = false;
      }
    } else {
      empezar(false);
    }
  });
  document.getElementById("imp-yt-re")?.addEventListener("click", () => empezar(true));
}

function openSettingsModal(opts = {}) {
  const usuario = getAuth()?.user || "—";
  const app = atmosphere.getAppearance();
  const tabs = [["apariencia", "Apariencia"], ["reproduccion", "Reproducción"], ["cuenta", "Cuenta"]];
  const colores = { cobalt:"Cobalto", emerald:"Jade", sunset:"Ocaso", aurora:"Índigo", ember:"Rubí",
    ocean:"Océano", neon:"Neón", forest:"Bosque", graphite:"Grafito", lavender:"Lavanda" };
  const escenas = {
    auto:["spark", "Cambia según el género de la canción."],
    artista:["artist", "Muestra fotos del artista de YouTube Music."],
    portada:["disc", "Usa la carátula de la canción como fondo."],
    orbes:["radio", "Combina luces de colores en movimiento."],
    particulas:["party", "Muestra puntos de luz."],
    espectro:["chart", "Dibuja el sonido con barras de colores."],
  };
  const atajos = [
    ["Espacio", "Reproducir o pausar"], ["← →", "Retroceder o avanzar 10 s"], ["Shift ← →", "Tema anterior o siguiente"],
    ["F", "Ahora suena"], ["Q", "Cola"], ["Y", "Letra"], ["L", "Me gusta"], ["M", "Silenciar"], ["/", "Buscar"],
  ];
  const fila = (i, titulo, desc) => `
    <span class="set-symbol">${icon(i,20)}</span>
    <span class="set-row-text"><span class="set-row-title">${titulo}</span><span class="set-row-desc">${desc}</span></span>`;
  const interruptor = (id, i, titulo, desc, on) => `
    <label class="set-row" for="${id}">${fila(i,titulo,desc)}
      <input type="checkbox" class="switch" id="${id}" ${on ? "checked" : ""}>
    </label>`;
  const cfg = player.state.settings;
  const selector = (id, i, titulo, valor, lista) => `
    <label class="set-row" for="${id}">${fila(i, titulo, "")}
      <select class="input" id="${id}">${lista.map(([v,l]) => `<option value="${v}"${v === valor ? " selected" : ""}>${l}</option>`).join("")}</select>
    </label>`;
  const panel = nombre => `class="set-panel" data-set-panel="${nombre}" id="set-panel-${nombre}" role="tabpanel" aria-labelledby="tab-${nombre}" tabindex="0" hidden`;
  modalBody.innerHTML = `
    <div class="settings-sheet">
      <header class="set-head">
        <h2>Ajustes</h2>
        <button class="btn-icon" id="set-close" aria-label="Cerrar ajustes">${icon("close",22)}</button>
      </header>
      <div class="set-tabs" role="tablist" aria-label="Secciones de ajustes">
        ${tabs.map(([key,label]) => `<button class="set-tab" role="tab" id="tab-${key}" data-set-tab="${key}" aria-controls="set-panel-${key}">${label}</button>`).join("")}
      </div>
      <div class="set-scroll">
        <section ${panel("apariencia")}>
          <div class="skin-picker">
            <div class="segmented" id="set-mode" role="group" aria-label="Claro u oscuro">
              ${[["system","Sistema"],["light","Claro"],["dark","Oscuro"]].map(([id,name]) => `<button data-mode-pick="${id}" type="button">${name}</button>`).join("")}
            </div>
            <h3 id="skin-label">Estilo <button class="link-btn" id="skin-undo" hidden>Deshacer</button></h3>
            <div class="skin-grid" role="group" aria-labelledby="skin-label">
              ${Object.entries(SKINS).map(([id,name]) => `
                <button data-look="${id}" type="button">
                  <span class="skin-preview" data-skin="${id}" aria-hidden="true"><i></i><b></b></span>
                  ${name}
                </button>`).join("")}
            </div>
          </div>
          <div class="set-covers">
            <h3 id="set-cover-label">Forma de la carátula</h3>
            <div class="np-pick" id="set-covers" role="group" aria-labelledby="set-cover-label">${coverButtons()}</div>
            <p class="set-hint" id="set-cover-hint"></p>
          </div>
          <div class="set-covers">
            ${selector("set-share", "sync", "Compartir ajustes", "", [])}
            <p class="set-hint" id="set-share-hint"></p>
          </div>
          <details class="skin-custom">
            <summary>Programar y guardar estilos</summary>
            <div class="skin-fields">
              <label>Estilo alternativo<select id="skin-night" class="input">
                <option value="">Desactivado</option>
                ${Object.entries(SKINS).map(([id,name])=>`<option value="${id}">${name}</option>`).join("")}
              </select></label>
              ${[["start","Desde"],["end","Hasta"]].map(([key,title])=>`<label>${title}<select class="input" id="skin-${key}">
                ${Array.from({length:24},(_,i)=>`<option value="${i}">${String(i).padStart(2,"0")}:00</option>`).join("")}
              </select></label>`).join("")}
            </div>
            <p class="muted small" id="skin-status"></p>
            <div class="skin-fields">
              <input class="input" id="skin-name" maxlength="32" aria-label="Nombre del estilo" placeholder="Mi combinación">
              <button class="btn-sm" id="skin-save">Guardar combinación</button>
            </div>
            <div id="skin-favorites"></div>
          </details>
          <details class="skin-custom">
            <summary>Organizar Inicio</summary>
            <div id="home-order"></div>
          </details>
          <div class="set-palette">
            <h3 id="set-color-label">Color <span id="set-color-name"></span></h3>
            <div class="theme-swatches" id="set-presets" role="group" aria-labelledby="set-color-label">
              <button class="set-auto" data-preset="auto">
                <span>${icon("spark",18)} Automático</span>
                <small>Según tus gustos y la portada</small>
                <i class="set-vinyl" aria-hidden="true"></i>
              </button>
              ${THEME_PRESETS.filter(p => p.id !== "auto").map(p => `
                <button class="theme-swatch" data-preset="${p.id}" title="${esc(p.label)} · ${esc(p.hint)}">
                  <span class="swatch-dot" style="--tone:hsl(${p.h1} ${p.s1}% ${p.l1}%);--shine:hsl(${p.h2} ${p.s2}% ${p.l2}%);--tint:hsl(${p.accentH} ${p.accentS}% ${p.accentL}%)">${icon("check",17)}</span>
                  <span>${esc(colores[p.id] || p.label)}</span>
                </button>`).join("")}
            </div>
          </div>
          <div class="set-landscape">
            <h3 id="set-scene-label">Fondo</h3>
            <div id="set-scene" role="group" aria-labelledby="set-scene-label" aria-describedby="set-scene-hint">
              ${SCENES.map(sc => `<button data-scene="${sc.id}">${icon(escenas[sc.id][0],21)}${esc(sc.label)}</button>`).join("")}
            </div>
            <p class="set-hint" id="set-scene-hint" role="status"></p>
          </div>
          <div class="set-motion">
            <h3 id="set-motion-label">Movimiento</h3>
            <div class="segmented" id="set-bgmode" role="group" aria-labelledby="set-motion-label">
              ${[["interactive","Interactivo"],["soft","Suave"],["off","Apagado"]].map(([key,l]) =>
                `<button data-bgmode="${key}">${l}</button>`).join("")}
            </div>
            ${interruptor("set-audioreact", "chart", "Al ritmo de la música", "El fondo reacciona al sonido.", app.audioReactive)}
            ${interruptor("set-eco", "moon", "Bajo consumo", "Pausa el movimiento, las fotos y la precarga de audio.", app.eco)}
          </div>
        </section>

        <section ${panel("reproduccion")}>
          <h3>Colas y radio</h3>
          ${interruptor("set-autoradio", "radio", "Radio automática", "Tras un tema suelto, sigue con canciones parecidas.", cfg.autoRadio)}
          ${selector("set-radio-length", "clock", "Duración de la radio", cfg.radioLength, player.RADIO_LENGTHS.map(n => [n, n ? n + " canciones" : "Sin fin"]))}
          ${selector("set-radio-save", "playlist", "Guardar radios", cfg.radioSave, [["manual","Solo si pulso guardar"],["auto","Todas"]])}
          ${selector("set-mix-length", "shuffle", "Canciones por mezcla", cfg.mixLength, player.MIX_LENGTHS.map(n => [n, n + " canciones"]))}
          ${selector("set-kept", "queue", "Recordar colas", cfg.keptQueues, player.KEPT_QUEUES.map(n => [n, n ? "Últimas " + n : "Ninguna"]))}
          ${selector("set-at-end", "next", "Al terminar una lista", cfg.atEnd, [["ask","Preguntar"],["go","Seguir sola"],["stop","Parar"]])}
          ${"Notification" in window ? interruptor("set-end-notice", "clock", "Avisar fuera de esta pestaña", "Notificación sin sonido al terminar la lista.", finishNotices()) : ""}
          <button class="set-row" data-queues>${fila("clock","Historial de colas","Retoma una cola anterior o guárdala como lista.")}${icon("arrow")}</button>
          <h3>Al escuchar</h3>
          ${interruptor("set-prefetch", "next", "Precargar el siguiente tema", "Hasta 12 MB por canción. Se pausa en aleatorio y con ahorro de datos.", player.state.settings.prefetch ?? matchMedia("(pointer:fine)").matches)}
          <div id="imp-section">
            <h3>Tu biblioteca</h3>
            <button class="set-row imp-open" id="imp-open">${fila("down","Importar música","Trae tus listas de YouTube Music, Spotify o Deezer.")}${icon("arrow")}</button>
          </div>
          <details class="set-atajos">
            <summary>Atajos de teclado</summary>
            <dl class="kbd-list">
              ${atajos.map(([k,d]) => `<dt>${k.split(" ").map(x => `<kbd>${esc(x)}</kbd>`).join(" ")}</dt><dd>${esc(d)}</dd>`).join("")}
            </dl>
          </details>
        </section>

        <section ${panel("cuenta")}>
          <div class="set-cuenta">
            <span class="set-avatar" aria-hidden="true">${esc(Array.from(usuario)[0].toUpperCase())}</span>
            <div><h3>${esc(usuario)}</h3><span>Sesión en este navegador</span></div>
          </div>
          <h3>Tu actividad</h3>
          <button class="set-row" data-activity="history">${fila("clock","Historial","Vuelve a lo último que has escuchado.")}${icon("arrow")}</button>
          <button class="set-row" data-activity="stats">${fila("chart","Mis cifras","Tus artistas y temas más escuchados.")}${icon("arrow")}</button>
          <h3>Ayuda</h3>
          <button class="set-row" id="set-guide">${fila("spark","Guía rápida","Vistas, estilos, radio e historial.")}${icon("arrow")}</button>
          <div id="set-version" hidden></div>
          <h3>Sesión</h3>
          <p class="set-hint">Dura hasta 7 días o hasta que se reinicie el servidor. Al salir, tu cola, historial y listas inteligentes se conservan en este navegador.</p>
          <button id="set-logout">Cerrar sesión</button>
        </section>
      </div>
    </div>`;
  const get = id => document.getElementById(id);
  const tabButtons = [...modalBody.querySelectorAll("[data-set-tab]")];
  const verPestana = (nombre) => {
    for (const t of tabButtons) {
      const on = t.dataset.setTab === nombre;
      t.tabIndex = on ? 0 : -1;
      t.setAttribute("aria-selected", String(on));
      get(t.getAttribute("aria-controls")).hidden = !on;
    }
    modalBody.querySelector(".set-scroll").scrollTop = 0;
  };
  tabButtons.forEach((t,i) => {
    t.onclick = () => verPestana(t.dataset.setTab);
    t.onkeydown = e => {
      const n = tabButtons.length;
      const j = {Home:0, End:n-1, ArrowRight:(i+1)%n, ArrowLeft:(i+n-1)%n}[e.key];
      if (!Number.isInteger(j)) return;
      e.preventDefault();
      tabButtons[j].click();
      tabButtons[j].focus();
    };
  });
  const appearanceKey = userKey("mk-styles");
  const collect = ({skin,mode,night,start,end,preset,scene,bgMode,audioReactive}) =>
    ({skin,mode,night,start,end,preset,scene,bgMode,audioReactive});
  editHome(get("home-order"));
  import("./updates.js").then(({ mountUpdates }) => mountUpdates(get("set-version"))).catch(() => {});
  const initialSkin = collect(app);
  const saved = read(appearanceKey,[]);
  let favorites = Array.isArray(saved) ? saved.filter(f=>f && typeof f.name==="string" &&
    Object.keys(SKINS).includes(f.skin) && (!f.night || Object.keys(SKINS).includes(f.night)) &&
    SCENES.some(s=>s.id===f.scene) && THEME_PRESETS.some(s=>s.id===f.preset) &&
    ["interactive","soft","off"].includes(f.bgMode) && [f.start,f.end].every(v=>Number.isInteger(v)&&v>=0&&v<24)).slice(0,8) : [];
  const campos = [["look","skin"],["mode-pick","mode"],["preset","preset"],["scene","scene"],["bgmode","bgMode"]];
  const pintar = () => {
    for (const [field,key] of campos) {
      for (const b of modalBody.querySelectorAll(`[data-${field}]`)) {
        const on = b.getAttribute("data-"+field) === app[key];
        b.classList.toggle("active", on);
        b.setAttribute("aria-pressed", String(on));
      }
    }
    get("skin-undo").hidden = JSON.stringify(collect(app)) === JSON.stringify(initialSkin);
    for (const key of ["night","start","end"]) get("skin-"+key).value = String(app[key]);
    get("skin-status").textContent = "Ahora se usa " + SKINS[scheduledSkin(app)] + ". Horario local del dispositivo.";
    get("set-audioreact").checked = app.audioReactive;
    get("set-color-name").textContent = THEME_PRESETS.find(p => p.id === app.preset)?.label || "";
    get("set-scene-hint").textContent = plainSkin(scheduledSkin(app)) ? "Este estilo usa un fondo liso. Tu elección se conserva." : app.eco ? "Fondo en pausa por bajo consumo." :
      app.bgMode === "off" ? "Activa el movimiento para ver el fondo." : escenas[app.scene][1];
    const hint = (id, text) => {
      const el = get(id).closest("label").querySelector(".set-row-desc");
      el.dataset.original ||= el.textContent;
      el.textContent = text || el.dataset.original;
    };
    hint("set-prefetch", app.eco && "En pausa mientras esté activo el bajo consumo.");
    hint("set-audioreact", plainSkin(scheduledSkin(app)) ? "Este estilo desactiva la reacción al sonido." : app.eco || app.bgMode !== "interactive" ? "Funciona en modo interactivo sin bajo consumo." : "");
  };
  const aplicar = patch => {
    Object.assign(app, atmosphere.setAppearance(patch));
    pintar();
  };
  for (const [field,key] of campos) {
    modalBody.querySelectorAll(`[data-${field}]`).forEach(b => b.onclick = () => aplicar({ [key]: b.getAttribute("data-"+field) }));
  }
  get("skin-undo").onclick = () => aplicar(initialSkin);
  for (const key of ["night","start","end"]) get("skin-"+key).onchange = e => {
    const next = {...app,[key]:key==="night" ? e.target.value : Number(e.target.value)};
    if (next.start===next.end) { toast("Elige dos horas distintas"); pintar(); return; }
    aplicar(collect(next));
  };
  function showFavorites() {
    const root = get("skin-favorites");
    root.innerHTML = favorites.map(f=>`<div class="row"><button class="btn-sm truncate">${esc(f.name)}</button>
      <button class="btn-icon" aria-label="Quitar ${esc(f.name)}">×</button></div>`).join("");
    [...root.children].forEach((row,i)=>{
      row.firstElementChild.onclick = ()=>aplicar(collect({mode:app.mode,...favorites[i]}));
      row.lastElementChild.onclick = ()=>saveStyles(favorites.filter((_,index)=>index!==i));
    });
  }
  function saveStyles(list) {
    if (!write(appearanceKey,list)) return toast("No se pudo guardar en este navegador");
    favorites = list;
    showFavorites();
    get("skin-name").value = "";
  }
  get("skin-save").onclick = ()=>{
    const name = get("skin-name").value.trim();
    if (!name) return toast("Ponle nombre a la combinación");
    if (favorites.length >= 8) return toast("Ya tienes ocho combinaciones");
    if (favorites.some(f=>f.name===name)) return toast("Ese nombre ya está en uso");
    saveStyles([...favorites,{name,...collect(app)}]);
  };
  showFavorites();
  pintar();
  verPestana(opts.scrollTo === "import" ? "reproduccion" : opts.tab || "apariencia");
  if (!modalDialog.open) modalDialog.showModal();
  get("set-close").onclick = () => modalDialog.close();
  if (opts.scrollTo === "import") get("imp-open").focus();
  get("imp-open").onclick = () => openImportModal();
  modalBody.querySelectorAll("[data-activity]").forEach(b => b.onclick = () => navigate("#" + b.dataset.activity));
  get("set-prefetch").onchange = e => player.setPrefetch(e.target.checked);
  get("set-eco").onchange = e => {
    document.body.classList.toggle("eco",e.target.checked);
    aplicar({ eco:e.target.checked });
    player.refresh();
  };
  get("set-audioreact").onchange = e => aplicar({ audioReactive:e.target.checked });
  const colaHints = () => {
    const poner = (id, text) => { get(id).closest("label").querySelector(".set-row-desc").textContent = text; };
    const horas = Math.round(cfg.radioLength * 3.5 / 30) / 2;
    poner("set-radio-length", cfg.radioLength ? `Unas ${String(horas).replace(".",",")} h y después para.` : "Añade canciones parecidas mientras sigas escuchando.");
    poner("set-radio-save", cfg.radioSave === "auto" ? "Cada radio se convierte en una lista al llegar a la segunda canción." : "El botón de guardar está en la cola.");
    poner("set-mix-length", "Al empezar una mezcla por género o rápida. Sigue sola al acabarse.");
    poner("set-kept", cfg.keptQueues ? "Las colas que sustituyes o vacías pasan al historial." : "Las colas nuevas no se guardan. Las anteriores siguen en el historial.");
    poner("set-at-end", { ask:"Un aviso pequeño te ofrece seguir con música parecida.", go:"Añade música parecida durante la última canción.", stop:"La música se detiene sin avisar." }[cfg.atEnd]);
  };
  for (const [id, key] of [["set-radio-length","radioLength"],["set-radio-save","radioSave"],["set-mix-length","mixLength"],["set-kept","keptQueues"],["set-at-end","atEnd"]]) {
    get(id).onchange = e => {
      player.setQueueOptions({ [key]: ["radioSave","atEnd"].includes(key) ? e.target.value : Number(e.target.value) });
      colaHints();
    };
  }
  colaHints();
  get("set-end-notice")?.addEventListener("change", async e => {
    const box = e.target, wanted = box.checked;
    box.checked = await setFinishNotices(box.checked);
    if (wanted && !box.checked && Notification.permission === "denied") toast("El navegador tiene bloqueadas las notificaciones de esta web");
  });
  const pintarForma = ({ view, cover }) => {
    for (const b of get("set-covers").children) b.setAttribute("aria-pressed", String(b.value === cover));
    get("set-cover-hint").textContent = view === "minimal" ? "Ahora usas la vista Anillo, que tiene su propia forma." : "También en Ahora suena, en el botón Vista.";
  };
  get("set-covers").onclick = e => {
    const option = e.target.closest("[data-np-pick]");
    if (option) pintarForma(setLook({ cover: option.value }));
  };
  pintarForma(currentLook());
  import("./shared-settings.js").then(share => {
    const select = get("set-share");
    if (!select) return;
    const hints = {
      all: "Estilo, carátula, colas y radio son los mismos en la app y en tus navegadores.",
      listening: "Este navegador tiene su propio estilo y carátula.",
      none: "Lo que cambies aquí no afecta a tus otros aparatos.",
    };
    const show = () => { get("set-share-hint").textContent = hints[select.value]; };
    select.innerHTML = Object.entries(share.SCOPES).map(([id,name]) => `<option value="${id}">${name}</option>`).join("");
    select.value = share.shareScope();
    show();
    select.onchange = () => { show(); void share.setShareScope(select.value); };
    // Si cambian desde otro aparato con esta hoja abierta, se vuelve a pintar.
    share.onApplied(() => {
      if (!modalDialog.open || !select.isConnected) return;
      const top = modalBody.querySelector(".set-scroll").scrollTop;
      openSettingsModal({ tab: tabButtons.find(t => t.getAttribute("aria-selected") === "true")?.dataset.setTab });
      modalBody.querySelector(".set-scroll").scrollTop = top;
    });
    modalBody.querySelector(".settings-sheet").addEventListener("click", share.shareSoon);
    modalBody.querySelector(".settings-sheet").addEventListener("change", share.shareSoon);
  }).catch(() => {});
  modalBody.querySelector("[data-queues]").onclick = () => navigate("#history");
  get("set-guide").onclick = () => openGuide(ui);
  get("set-autoradio").onchange = e => player.setAutoRadio(e.target.checked);
  document.getElementById("set-logout").addEventListener("click", async (e) => {
    discoverCache = null;
    const button = e.currentTarget;
    button.disabled = true;
    try {
      player.saveQueueState({ passive:true });
      await clearAuth();
      location.reload();
    } catch {
      button.disabled = false;
      button.textContent = "No se pudo salir. Reintentar";
    }
  });
}

let dlTimer, dlBusy = false, dlAgain = false;
let prevJobs = new Map();
async function refreshDlBadge() {
  clearTimeout(dlTimer);
  if (!getAuth() || document.hidden) return;
  if (dlBusy) { dlAgain = true; return; }
  dlBusy = true;
  let delay = 30000;
  try {
    const jobs = await ytm.cola();
    if (!Array.isArray(jobs)) throw new Error();
    const active = jobs.filter(j => ["bajando", "en cola"].includes(j.estado));
    const finished = jobs.filter(j => prevJobs.has(jobKey(j)));
    if (finished.some(j => j.estado === "listo")) invalidateCatalog();
    if (finished.some(j => j.estado === "error")) toast("Ha fallado una descarga. Revisa Descargas.");
    else if (finished.some(j => j.estado === "listo")) toast("Descarga completada");
    prevJobs = new Map(active.map(j => [jobKey(j), true]));
    for (const id of ["dl-badge", "dl-badge-mob"]) {
      const badge = document.getElementById(id);
      if (!badge) continue;
      badge.textContent = String(active.length);
      badge.classList.toggle("hidden", !active.length);
    }
    const list = modalDialog.open && document.getElementById("dl-modal-list");
    if (list) {
      document.getElementById("dl-problem").classList.add("hidden");
      updateDownloadsListInPlace(list, jobs);
    }
    delay = list ? 2500 : active.length ? 4000 : 60000;
  } catch {
    document.getElementById("dl-problem")?.classList.remove("hidden");
    if (modalDialog.open) delay = 8000;
  } finally {
    dlBusy = false;
    if (!document.hidden) dlTimer = setTimeout(refreshDlBadge, dlAgain ? 100 : delay);
    dlAgain = false;
  }
}
document.addEventListener("visibilitychange", refreshDlBadge);
window.addEventListener("online", refreshDlBadge);

// --- Login ---
let booted = false;
loginDialog.addEventListener("cancel", e => e.preventDefault());
function showLogin(message = "") {
  const err = document.getElementById("login-err");
  err.textContent = message;
  err.classList.toggle("hidden", !message);
  if (!loginDialog.open) loginDialog.showModal();
}
document.getElementById("login-form").addEventListener("submit", async e => {
  e.preventDefault();
  const button = e.currentTarget.querySelector("button");
  const user = document.getElementById("login-user").value.trim();
  const input = document.getElementById("login-pass");
  button.disabled = true;
  try {
    await setAuth(user, input.value);
    input.value = "";
    discoverCache = null;
    loginDialog.close();
    await boot().catch(connectionError);
  } catch (err) {
    showLogin(err instanceof TypeError ? "Sin conexión con MusiKita" : err.message);
  } finally {
    button.disabled = false;
  }
});

async function preloadAccountTaste() {
  try {
    const [frequent, starred] = await Promise.all([
      sub.albumList("frequent", 12).catch(() => []),
      sub.starred().catch(() => ({})),
    ]);
    atmosphere.applyUserTaste({ albums: frequent, starredSongs: starred.song || [] });
    updateUserBadgeUI();
  } catch { /* ignore */ }
}

async function boot() {
  if (booted) return;
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  if (location.hash.startsWith("#fiesta/")) {
    takeLegacyAccount();
    const { joinParty } = await import("./party.js");
    return joinParty(location.hash.slice(8));
  }
  const auth = getAuth() || await restoreAuth();
  if (!auth) return showLogin();
  player.setQueueKey(userKey("musiquita_web_queue"));
  const [effects, { initListening }] = await Promise.all([import("./atmosphere.js"), import("./listening.js")]);
  if (booted) return;
  booted = true;
  ({ atmosphere, THEME_PRESETS, SCENES, SKINS, plainSkin, scheduledSkin } = effects);
  const { setApiAuth } = effects;
  setApiAuth(conAuth);
  atmosphere.init(document.getElementById("ambient-bg"), audioMainEl);
  atmosphere.setUser(auth.user);
  setupLayout();
  updateUserBadgeUI();
  player.loadGustos();
  loadArtistTaste();
  initListening(ui);
  initFinish();
  player.restoreQueueState();
  if (localStorage.getItem("musikita_np_media") === "video") {
    import("./videoclip.js").then(({ initVideoclip }) => initVideoclip({ toast }))
      .catch(() => {});
  }
  import("./sync.js").then(({ initSync }) => initSync({ toast, onTick: updateActiveLyricLine }))
    .catch(() => toast("No se pudo conectar con otros dispositivos"));
  import("./shared-settings.js").then(({ initShare }) => initShare()).catch(() => {});
  import("./updates.js").then(({ initUpdates }) => initUpdates({ toast })).catch(() => {});
  refreshDlBadge();
  refreshSidebarPlaylists();
  handleRoute();
  if ((location.hash || "#home") !== "#home") {
    preloadAccountTaste();
  }
}

// Click en carátula/título del player -> abre vista Ahora suena
document.querySelector(".player-track")?.addEventListener("click", toggleNowPlaying);

// Atajos de teclado
window.addEventListener("keydown", (e) => {
  const tag = (e.target?.tagName || "").toLowerCase();
  if (!getAuth() || e.ctrlKey || e.metaKey || e.altKey || e.target?.isContentEditable) return;
  if (e.defaultPrevented || (e.code === "Space" && tag === "button")) return;
  if (modalDialog.open || loginDialog.open || document.getElementById("videoclip-dialog")?.open) return;
  if (tag === "input" || tag === "textarea" || tag === "select") {
    if (e.key === "Escape" && npView.classList.contains("hidden")) queueDrawer.classList.add("hidden");
    return;
  }
  if (e.code === "Space") {
    e.preventDefault();
    player.togglePlay();
  } else if (e.key === "ArrowRight" && e.shiftKey) {
    player.nextTrack();
  } else if (e.key === "ArrowLeft" && e.shiftKey) {
    player.prevTrack();
  } else if (e.key === "ArrowRight") {
    e.preventDefault();
    player.seekRelative(10);
  } else if (e.key === "ArrowLeft") {
    e.preventDefault();
    player.seekRelative(-10);
  } else if (e.key === "q" || e.key === "Q") {
    const opening = queueDrawer.classList.contains("hidden");
    if (opening) {
      lyricsDrawer.classList.add("hidden");
      document.getElementById("btn-lyrics")?.classList.remove("active");
    }
    queueDrawer.classList.toggle("hidden");
    if (opening) renderQueueDrawer(player.state, { scrollToActive: true });
  } else if (e.key === "y" || e.key === "Y") {
    toggleLyricsDrawer();
  } else if (e.key === "f" || e.key === "F") {
    toggleNowPlaying();
  } else if (e.key === "l" || e.key === "L") {
    player.toggleLikeCurrent();
  } else if (e.key === "m" || e.key === "M") {
    player.toggleMute();
  } else if (e.key === "/") {
    e.preventDefault();
    quickSearch();
  } else if (e.key === "Escape") {
    closeNowPlaying();
    queueDrawer.classList.add("hidden");
    lyricsDrawer.classList.add("hidden");
    document.getElementById("btn-lyrics")?.classList.remove("active");
  }
});

function connectionError() {
  const root = document.querySelector(".guest-page") || mainEl;
  retry(root, "No se pudo conectar con MusiKita. Comprueba tu conexión.", () => location.reload());
  window.addEventListener("online", () => location.reload(), { once:true });
}
boot().catch(connectionError);
