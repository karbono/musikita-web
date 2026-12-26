import { apiJson, sub, coverUrl, userKey } from "./api.js";
import * as player from "./player.js";
import { esc, icon, options, retry, read, write, gustoArtistaHTML } from "./widgets.js";

const tabs = [["albums", "Álbumes"], ["songs", "Canciones"], ["artists", "Artistas"], ["playlists", "Listas"], ["starred", "Favoritos"]];
const rules = [["", "Todas"], ["starred", "Mis favoritas"], ["new", "Añadidas en 30 días"],
  ["recent", "Ya escuchadas"], ["unplayed", "Sin estrenar"], ["rediscover", "Redescubrir"]];
const quality = [["", "Todos"], ["lossless", "Sin pérdida"], ["compressed", "Con pérdida"], ["high", "192 kbps o más"]];
const defaults = { genre: "", year: "", quality: "", rule: "" };
const state = { tab: "albums", q: "", sort: "newest", filters: { ...defaults }, open: false, scroll: 0 };
let cache, lastRequest, timeout, smartName = "", revision = 0;
let metadata = { genres: [], years: [] };
const key = () => userKey("mk-smart");
const smartLists = () => read(key(), []);
const activeCount = () => Object.values(state.filters).filter(Boolean).length;

export function resetLibrary(tab = "albums", filters = {}, q = "") {
  Object.assign(state, { tab, q, filters: { ...defaults, ...filters }, open: false, scroll: 0,
    sort: filters.rule === "rediscover" ? "frequent" : filters.rule === "recent" ? "recent" : "newest" });
  cache = null;
  smartName = "";
}

export function leaveLibrary(main) {
  clearTimeout(timeout);
  lastRequest?.abort();
  if (main.querySelector("#lib-body")) state.scroll = main.scrollTop;
}

export function renderLocal(root, data, ui, compact = false) {
  const songs = data.song || [], artists = data.artist || [], albums = data.album || [];
  const visible = compact ? songs.slice(0, 3) : songs;
  root.innerHTML = `
    ${artists.length ? `<div class="chips section">${(compact ? artists.slice(0,4) : artists).map(a =>
      `<button class="chip" data-artist="${esc(a.id)}">${esc(a.name)}</button>`).join("")}</div>` : ""}
    ${visible.length ? `<section class="section">${compact ? "" : "<h2>Canciones</h2>"}<div class="list local-songs"></div></section>` : ""}
    ${albums.length && (!compact || !songs.length) ? `<section class="section"><h2>Álbumes</h2><div class="${compact ? "rail" : "grid"}">
      ${albums.map(a => ui.albumCardHTML(a)).join("")}</div></section>` : ""}
    ${!songs.length && !albums.length && !artists.length ? `<p class="muted">Sin coincidencias en tu biblioteca</p>` : ""}`;
  root.querySelectorAll("[data-artist]").forEach(b => b.onclick = () => ui.navigate("#artist/" + encodeURIComponent(b.dataset.artist)));
  if (visible.length) ui.mountSongs(root.querySelector(".local-songs"), visible, { asSingle: true });
  ui.bindAlbumCards(root);
}

export function filterFields(settings, meta, genreName, includeRule = true) {
  // Mantener la selección aunque aún falten las opciones del catálogo.
  const available = (values, value) =>
    value != null && value !== "" && !values.some(v => String(v) === String(value)) ? [value, ...values] : values;
  const fields = [
    ["genre", "Género", [["", "Todos"], ...available(meta.genres, settings.genre).map(g => [g, genreName(g)])]],
    ["year", "Año", [["", "Todos"], ...available(meta.years, settings.year).map(y => [y, String(y) === "0" ? "Sin año" : y])]],
    ["quality", "Calidad", quality],
  ];
  if (includeRule) fields.push(["rule", "Escuchas", rules]);
  return fields.map(([name, label, values]) => `<label>${label}
    <select name="${name}">${options(values, settings[name])}</select></label>`).join("");
}

export async function renderLibrary(ui) {
  const { main, toast } = ui;
  let display = read(userKey("mk-layout"), { list: false, size: "medium" });
  if (!["small", "medium", "large"].includes(display?.size)) display = { list:false, size:"medium" };
  main.innerHTML = `
    <div class="section-head lib-head"><h1>Biblioteca</h1>
      <button id="lib-import" class="btn-sm">${icon("down",16)} Importar</button></div>
    <div class="search-bar"><input class="input" type="search" autocomplete="off" enterkeyhint="search" id="lib-search"
      placeholder="Buscar en tu biblioteca" aria-label="Buscar en tu biblioteca" value="${esc(state.q)}"></div>
    <div class="lib-tabs" id="lib-tabs">${tabs.map(([k,label]) =>
      `<button class="chip" data-ltab="${k}">${label}</button>`).join("")}</div>
    <div id="lib-options"></div>
    <div id="lib-body" class="catalog"></div>`;
  const $ = sel => main.querySelector(sel);
  const input = $("#lib-search"), body = $("#lib-body"), toolbar = $("#lib-options");
  $("#lib-import").onclick = ui.openImportModal;
  const savedScroll = state.scroll;

  function layout() {
    body.classList.toggle("as-list", display.list);
    body.dataset.size = display.size;
  }
  function rerun() {
    cache = null;
    smartName = "";
    main.scrollTop = 0;
    run();
  }
  function tab(k) {
    lastRequest?.abort();
    clearTimeout(timeout);
    input.value = state.q = "";
    if (!["albums", "songs"].includes(k) || !["albums", "songs"].includes(state.tab)) {
      state.filters = { ...defaults };
      state.open = false;
    }
    state.tab = k;
    rerun();
  }
  main.querySelectorAll("[data-ltab]").forEach(b => b.onclick = () => tab(b.dataset.ltab));
  function controls(draft = null, typing = false) {
    layout();
    main.querySelectorAll("[data-ltab]").forEach(b => {
      b.disabled = typing;
      const current = !state.q && state.tab === b.dataset.ltab;
      b.classList.toggle("active", current);
      b.setAttribute("aria-pressed", String(current));
      if (current) {
        const bar = $("#lib-tabs");
        if (b.offsetLeft + b.offsetWidth > bar.clientWidth + bar.scrollLeft || b.offsetLeft < bar.scrollLeft)
          bar.scrollLeft = b.offsetLeft - 8;
      }
    });
    if (state.q) {
      toolbar.innerHTML = `<button class="btn-sm section" id="lib-everywhere">Buscar también en YouTube Music ${icon("arrow",16)}</button>`;
      $("#lib-everywhere").onclick = () => ui.search(state.q);
      return;
    }
    const filters = ["albums", "songs"].includes(state.tab);
    const count = activeCount();
    toolbar.innerHTML = `
      <div class="lib-tools">
        ${filters ? `<select id="lib-sort" aria-label="Ordenar por">${options(ui.sorts.map(s => [s.key, s.label]),state.sort)}</select>
          <button class="btn-sm ${count ? "active" : ""}" id="lib-filter" aria-expanded="${state.open}" title="Filtros" aria-label="Filtros">${icon("filter")}${count || ""}</button>` : ""}
        <span class="flex-gap"></span>
        ${state.tab !== "songs" ? `<button id="lib-layout" class="btn-icon" aria-label="${display.list ? "Ver cuadrícula" : "Ver lista"}" title="${display.list ? "Cuadrícula" : "Lista"}">${icon(display.list ? "grid" : "list")}</button>` : ""}
        <button id="lib-smart" class="btn-sm" title="Crear lista inteligente" aria-label="Crear lista inteligente">${icon("spark",16)}<span>Lista</span></button>
      </div>
      ${filters && state.open ? `<form id="filters" class="panel section">
        <div class="fields">${filterFields(draft || state.filters, metadata, ui.genreName)}
          ${state.tab === "albums" && !display.list ? `<label>Portadas<select name="size">${options([["small","Pequeñas"],["medium","Medianas"],["large","Grandes"]],draft?.size || display.size)}</select></label>` : ""}
        </div>
        <div class="row gap-sm wrap"><button type="reset" class="btn-sm">Limpiar</button>
          <button type="submit" class="btn-primary">Aplicar</button>
        </div></form>` : ""}`;
    $("#lib-smart").onclick = () => ui.openSmart({ ...state.filters, sort: state.sort }, metadata);
    if ($("#lib-layout")) $("#lib-layout").onclick = () => {
      display.list = !display.list;
      write(userKey("mk-layout"), display);
      controls();
      $("#lib-layout").focus();
    };
    if (!filters) return;
    $("#lib-sort").onchange = e => { state.sort = e.target.value; rerun(); };
    $("#lib-filter").onclick = () => {
      state.open = !state.open;
      controls();
      $("#lib-filter").focus();
    };
    const form = $("#filters");
    if (form) {
      form.onsubmit = e => {
        e.preventDefault();
        const { size, ...filters } = Object.fromEntries(new FormData(form));
        state.filters = filters;
        if (size) {
          display.size = size;
          write(userKey("mk-layout"), display);
        }
        state.open = false;
        rerun();
      };
      form.onreset = e => {
        e.preventDefault();
        state.filters = { ...defaults };
        state.open = false;
        rerun();
      };
    }
  }

  function paintPage(page, signal) {
    const { items, total } = page;
    const songs = state.tab === "songs";
    page.nextOffset ??= items.length;
    const end = page.nextOffset >= total;
    body.innerHTML = `
      <div class="section-head results-head">
        <span class="muted small">${smartName ? esc(smartName) + " · " : ""}${total} ${songs ? "canciones" : "álbumes"}</span>
        ${songs && items.length ? `<button id="lib-play" class="btn-sm">${icon("play",14)} Reproducir ${items.length}</button>` : ""}
      </div>
      ${!items.length ? `<div class="empty-state">${activeCount() ? "Ningún resultado con estos filtros" : "Todavía no hay música"}</div>` :
        songs ? `<div class="list" id="lib-songs"></div>` :
        `<div class="grid" id="lib-alb-grid">${items.map(a => ui.albumCardHTML(a)).join("")}</div>`}
      ${end ? "" : `<button class="btn-sm load-more" id="lib-more">Cargar más</button>`}`;
    if (items.length && songs) {
      ui.mountSongs($("#lib-songs"), items, { asSingle: true });
      $("#lib-play").onclick = () => player.playQueue(items);
    } else ui.bindAlbumCards(body);
    if (!end) $("#lib-more").onclick = async e => {
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = "Cargando…";
      try {
        const more = await fetchPage(page.nextOffset, signal);
        if (signal.aborted || !btn.isConnected) return;
        const seen = new Set(items.map(x => x.id));
        const batch = more.items.filter(x => !seen.has(x.id) && seen.add(x.id));
        if (!more.items.length) { btn.remove(); return; }
        page.nextOffset += more.items.length;
        items.push(...batch);
        page.total = more.total;
        if (songs) {
          ui.mountSongs($("#lib-songs"), items, { asSingle: true });
          $("#lib-play").innerHTML = icon("play",14) + " Reproducir " + items.length;
        } else {
          const grid = $("#lib-alb-grid");
          grid.insertAdjacentHTML("beforeend", batch.map(a => ui.albumCardHTML(a)).join(""));
          ui.bindAlbumCards(grid);
        }
        if (page.nextOffset >= more.total) btn.remove();
        btn.textContent = "Cargar más";
      } catch {
        if (!signal.aborted) btn.textContent = "Reintentar";
      } finally { btn.disabled = false; }
    };
  }
  function fetchPage(offset, signal) {
    const params = new URLSearchParams({ kind:state.tab, sort:state.sort, ...state.filters,
      offset, meta:offset ? 0 : 1, limit:state.tab === "songs" ? 100 : 60 });
    return apiJson("/api/web/catalogo?" + params, { signal });
  }
  function paintLists(pls) {
    const lists = smartLists();
    body.innerHTML = `
      <div class="section-head"><h2>Inteligentes</h2><button class="btn-sm" id="new-smart">Crear</button></div>
      <div class="smart-list section">${lists.length ? lists.map((l,i) => `<div class="row gap-xs panel">
        <button class="smart-item truncate" data-smart="${i}">${icon("spark")} ${esc(l.name)}</button>
        <button class="btn-icon" data-edit="${i}" aria-label="Editar ${esc(l.name)}">${icon("more")}</button></div>`).join("") :
        `<p class="muted small">Se actualizan al abrirlas según tus filtros y escuchas.</p>`}</div>
      <div class="section-head"><h2>Playlists</h2><button class="btn-sm" id="new-pl-btn">Nueva playlist</button></div>
      <div class="grid">${pls.map(p => `
        <div class="card">
          <button class="card-del" data-del-pl="${esc(p.id)}" title="Borrar playlist" aria-label="Borrar ${esc(p.name)}">${icon("close",16)}</button>
          <button class="card-cover-wrap" data-open-pl="${esc(p.id)}" aria-label="Abrir ${esc(p.name)}">
            <img src="${esc(coverUrl(p.coverArt || p.id,300))}" alt="" loading="lazy"></button>
          <div class="card-title truncate" title="${esc(p.name)}">${esc(p.name)}</div>
          <div class="card-sub">${Number(p.songCount) || 0} temas</div>
        </div>`).join("")}</div>`;
    $("#new-pl-btn").onclick = () => document.getElementById("btn-sb-new-pl").click();
    $("#new-smart").onclick = () => ui.openSmart({},metadata);
    body.querySelectorAll("[data-edit]").forEach(b => b.onclick = () => ui.openSmart(lists[b.dataset.edit], metadata));
    body.querySelectorAll("[data-smart]").forEach(b => b.onclick = () => {
      const l = lists[b.dataset.smart];
      ui.navigate("#smart/" + encodeURIComponent(l.id));
    });
    body.querySelectorAll("[data-open-pl]").forEach(b => b.onclick = () => ui.navigate("#playlist/" + encodeURIComponent(b.dataset.openPl)));
    body.querySelectorAll("[data-del-pl]").forEach((b,i) => b.onclick = () => ui.confirmDeletePlaylist(b.dataset.delPl, pls[i].name));
  }

  async function run(restore = false) {
    if (!input.isConnected) return;
    lastRequest?.abort();
    lastRequest = new AbortController();
    const { signal } = lastRequest;
    const fresh = () => !signal.aborted && body.isConnected;
    const owner = key(), version = revision;
    const saved = cache?.owner === owner && performance.now() < cache.until ? cache.data : null;
    function remember(data) {
      if (!saved && version === revision) cache = { owner, data, until:performance.now() + 60000 };
    }
    const q = state.q;
    controls();
    body.innerHTML = `<div class="empty-state" role="status">${q ? "Buscando…" : "Cargando biblioteca…"}</div>`;
    try {
      if (q) {
        const data = saved || await sub.search(q, { signal, songCount:100, artistCount:100 });
        if (!fresh()) return;
        remember(data);
        renderLocal(body, data, ui);
      } else if (["albums","songs"].includes(state.tab)) {
        const page = saved || await fetchPage(0, signal);
        if (!fresh()) return;
        remember(page);
        metadata = { years:page.years, genres:page.genres };
        if (state.open) {
          const form = $("#filters");
          const field = form?.contains(document.activeElement) && document.activeElement.name;
          controls(form ? Object.fromEntries(new FormData(form)) : null);
          if (field) $("#filters")?.elements.namedItem(field)?.focus({ preventScroll:true });
        }
        paintPage(page,signal);
      } else if (state.tab === "artists") {
        const artists = saved || await sub.artists();
        if (!fresh()) return;
        remember(artists);
        body.innerHTML = `<div class="grid">${artists.map(a => `<div class="artist-cell"><button class="card" data-open-artist="${esc(a.id)}">
          <span class="card-cover-wrap round"><img src="${esc(coverUrl(a.coverArt || a.id,300))}" alt="" loading="lazy"></span>
          <span class="card-title truncate" title="${esc(a.name)}">${esc(a.name)}</span><span class="card-sub">${Number(a.albumCount)||0} álbumes</span>
        </button>${gustoArtistaHTML(a.name)}</div>`).join("")}</div>`;
        body.querySelectorAll("[data-open-artist]").forEach(b => b.onclick = () => ui.navigate("#artist/" + encodeURIComponent(b.dataset.openArtist)));
      } else if (state.tab === "playlists") {
        const pls = await sub.playlists();
        if (fresh()) paintLists(pls);
      } else {
        const starred = await sub.starred();
        if (fresh()) renderLocal(body,starred,ui);
      }
      if (restore && fresh()) main.scrollTop = savedScroll;
    } catch {
      if (fresh()) retry(body, q ? "No se pudo completar la búsqueda." : "No se pudo abrir la biblioteca.", rerun);
    }
  }
  input.onkeydown = e => {
    if (e.key === "Enter" && !e.isComposing && matchMedia("(pointer:coarse)").matches) input.blur();
  };
  input.oninput = () => {
    clearTimeout(timeout);
    lastRequest?.abort();
    state.q = input.value.trim();
    cache = null;
    main.scrollTop = 0;
    controls(null, Boolean(state.q));
    body.innerHTML = '<div class="empty-state" role="status">Buscando…</div>';
    timeout = setTimeout(() => run(), state.q ? 250 : 0);
  };
  await run(true);
}

export function invalidate() { revision++; cache = null; }
export function viewingPlaylists() { return state.tab === "playlists" && !state.q; }
