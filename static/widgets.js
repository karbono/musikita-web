// Iconos lineales compartidos. El nombre accesible va siempre en el control.
const paths = {
  check: "M4 12l5 5L20 6",
  play: "M7 4v16l13-8Z",
  pause: "M8 5v14M16 5v14",
  prev: "M5 5v14M19 5 8 12l11 7Z",
  next: "M19 5v14M5 5l11 7-11 7Z",
  like: "M20.5 5.7a5.35 5.35 0 0 0-7.6 0L12 6.6l-.9-.9a5.35 5.35 0 1 0-7.6 7.6L12 21l8.5-7.7a5.35 5.35 0 0 0 0-7.6Z",
  dislike: "M17 4v10h4V4h-4Zm0 1-3-2H6a2 2 0 0 0-2 1.6l-1.6 7A2 2 0 0 0 4.3 14h5L8 19a2 2 0 0 0 3.7 1.4L17 14",
  shuffle: "M3 6h2c6 0 7 12 13 12h3m-3-3 3 3-3 3M3 18h2c2 0 3-1 5-4m4-5c1-2 2-3 4-3h3m-3-3 3 3-3 3",
  add: "M4 12h16M12 4v16",
  queue: "M3 5h17M3 11h10M3 17h8m7-5v9m-4.5-4.5h9",
  radio: "M9 8a5 5 0 0 0 0 8m6-8a5 5 0 0 1 0 8M6 4a10 10 0 0 0 0 16M18 4a10 10 0 0 1 0 16M12 11a1 1 0 1 0 .1 0Z",
  party: "m3 21 5-14 9 9Zm5-13 8 8m-7 3-4-4M14 4l1-2m4 8 3-1m-6-2 4-4M4 4h.3M20 17h.3",
  chart: "M4 20V10m5 10V4m6 16V8m5 12V6",
  clock: "M21.5 12a9.5 9.5 0 1 1-19 0 9.5 9.5 0 1 1 19 0ZM12 6v6l4 2",
  moon: "M21 13A9 9 0 1 1 11 3a7 7 0 0 0 10 10Z",
  playlist: "M4 6h16M4 12h9M4 18h7m6 0V9l4 1m-4 8a2 2 0 1 1-4 0 2 2 0 1 1 4 0Z",
  lyrics: "M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2zM8 9h8M8 13h5",
  up: "M12 19V5m-6 6 6-6 6 6",
  moveDown: "M12 5v14m-6-6 6 6 6-6",
  grid: "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z",
  list: "M4 5h1m4 0h11M4 12h1m4 0h11M4 19h1m4 0h11",
  filter: "M3 7h5m5 0h8M3 17h9m5 0h4M8 7a2.5 2.5 0 1 1 5 0 2.5 2.5 0 1 1-5 0Zm4 10a2.5 2.5 0 1 1 5 0 2.5 2.5 0 1 1-5 0Z",
  more: "M4 12h.2M12 12h.2M20 12h.2",
  close: "M6 6l12 12M6 18 18 6",
  down: "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
  follow: "M2 20v-1a6 6 0 0 1 6-6h2a6 6 0 0 1 6 6v1M9 10a4 4 0 1 1 0-8 4 4 0 1 1 0 8Zm7-1 2 2 4-4",
  fold: "M3 4h18v16H3zM10 4v16",
  pip: "M21 10V4H3v16h6m3-8h9v8h-9z",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  back: "M20 12H4m6-6-6 6 6 6",
  delete: "M4 6h16m-14 0 1 15h10l1-15M9 6V3h6v3m-5 4v7m4-7v7",
  disc: "M12 22a10 10 0 1 0 0-20 10 10 0 1 0 0 20Zm0-7a3 3 0 1 0 0-6 3 3 0 1 0 0 6ZM6 12a6 6 0 0 1 6-6",
  artist: "M12 12a5 5 0 1 0 0-10 5 5 0 1 0 0 10ZM4 21a8 7 0 0 1 16 0",
  sync: "M20 11a8 8 0 0 0-14-5L3 9m0-5v5h5M4 13a8 8 0 0 0 14 5l3-3m0 5v-5h-5",
  spark: "m10 3 2.2 6.8L19 12l-6.8 2.2L10 21l-2.2-6.8L1 12l6.8-2.2zM19 2v6m-3-3h6",
};

export function icon(name, size = 19) {
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="${name === "play" ? "currentColor" : "none"}" stroke="currentColor" stroke-width="${name === "more" ? 3.6 : 1.8}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[name]}"/></svg>`;
}

export function esc(s) {
  return String(s ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#39;");
}

// Corazón / no me gusta de un artista. El estado vive aquí; app.js atiende los clics.
export const claveArtista = (s) => String(s ?? "").normalize("NFKD").toLowerCase().replace(/[^a-z0-9]+/g, "");
export const gustosArtistas = new Map();

export function gustoArtistaHTML(nombre) {
  const actual = gustosArtistas.get(claveArtista(nombre));
  return `<span class="artist-taste">${[["like", "Me gusta"], ["dislike", "No me gusta"]].map(([g, texto]) =>
    `<button type="button" class="btn-icon${actual === g ? " active" : ""}" data-taste="${g}" data-artist-name="${esc(nombre)}" aria-pressed="${actual === g}" title="${texto}" aria-label="${texto}: ${esc(nombre)}">${icon(g, 17)}</button>`).join("")}</span>`;
}

export function paintArtistTaste(root = document) {
  root.querySelectorAll("[data-taste]").forEach((b) => {
    const on = gustosArtistas.get(claveArtista(b.dataset.artistName)) === b.dataset.taste;
    b.classList.toggle("active", on);
    b.setAttribute("aria-pressed", String(on));
  });
}

export function retry(root, message, action) {
  root.innerHTML = `<div class="empty-state" role="status">${esc(message)} <button class="btn-sm">Reintentar</button></div>`;
  root.querySelector("button").onclick = action;
}

export function read(key, fallback) {
  try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; }
}

export function write(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
    return true;
  } catch { return false; }
}

export function options(items, selected) {
  return items.map(([k, label]) => `<option value="${esc(k)}"${String(k) === String(selected) ? " selected" : ""}>${esc(label)}</option>`).join("");
}

// Mantiene solo las filas visibles más un margen. Un único observador
// libera las suscripciones al cambiar de vista o de pestaña.
const activeLists = new Map();
const cleanup = new MutationObserver(() => {
  for (const [root, list] of activeLists) {
    if (!root.isConnected || !root.contains(list.container)) list.destroy();
  }
});
cleanup.observe(document.body, { childList: true, subtree: true });

export function mountRows(root, items, render, bind, { index = -1, height = 64 } = {}) {
  activeLists.get(root)?.destroy();
  const view = root.closest(".queue-list, #np-queue-list, .main");
  if (items.length <= 120 || !view || !window.ResizeObserver) {
    root.innerHTML = items.map(render).join("");
    bind(root);
    if (index >= 0) scrollToRow(root, index);
    return;
  }
  const container = document.createElement("div");
  container.className = "virtual-list";
  container.style.setProperty("--row-h", height + "px");
  root.replaceChildren(container);
  container.style.height = items.length * height + "px";
  let start = -1, end = -1, frame;
  function paint() {
    frame = null;
    const top = view.getBoundingClientRect().top - container.getBoundingClientRect().top;
    const first = Math.max(0, Math.min(items.length - 1, Math.floor(top / height)));
    const from = Math.max(0, first - 8);
    const to = Math.min(items.length, first + Math.ceil(view.clientHeight / height) + 10);
    if (start === from && end === to) return;
    const oldFocus = container.contains(document.activeElement) ? document.activeElement : null;
    const focused = oldFocus?.closest(".track-row");
    const focusIndex = focused ? start + [...container.children].indexOf(focused) : -1;
    const part = focused && [...focused.querySelectorAll("button,[tabindex]")].indexOf(oldFocus);
    start = from; end = to;
    container.style.paddingTop = start * height + "px";
    container.innerHTML = items.slice(start, end).map((s, i) => render(s, start+i)).join("");
    bind(container);
    if (focusIndex >= start && focusIndex < end) {
      container.children[focusIndex-start]?.querySelectorAll("button,[tabindex]")[part]?.focus({ preventScroll: true });
    }
  }
  function schedule() { if (frame == null) frame = requestAnimationFrame(paint); }
  const observer = new ResizeObserver(schedule);
  observer.observe(view);
  if (view !== root) observer.observe(root);
  view.addEventListener("scroll", schedule, { passive: true });
  function go(i) {
    const top = container.getBoundingClientRect().top - view.getBoundingClientRect().top;
    view.scrollTop += top + i * height - view.clientHeight / 2;
    paint();
  }
  activeLists.set(root, { container, go, destroy() {
    view.removeEventListener("scroll", schedule);
    observer.disconnect();
    cancelAnimationFrame(frame);
    activeLists.delete(root);
  } });
  if (index >= 0) go(index);
  else paint();
}

export function scrollToRow(root, index) {
  if (index < 0) return;
  const list = activeLists.get(root);
  if (list) list.go(index);
  else root.children[index]?.scrollIntoView({block:"nearest"});
}
