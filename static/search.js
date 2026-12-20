import { sub, ytm, userKey } from "./api.js";
import { renderLocal } from "./library.js";
import { esc, icon, read, write, retry } from "./widgets.js";

export function renderSearch(ui, state, routeSignal) {
  const { main, toast } = ui;
  const key = userKey("musiquita_yt_hist");
  let history = read(key, []);
  let controller, timer;
  main.innerHTML = `
    <h1>Buscar</h1>
    <form class="search-bar search-all">
      <input class="input" type="search" id="yt-input" enterkeyhint="search" placeholder="Canción, artista, álbum o enlace" aria-label="Buscar música" autocomplete="off" value="${esc(state.q)}">
      <button class="btn-primary" id="yt-btn" type="submit">Buscar</button>
    </form>
    <div class="lib-tabs" id="sources">${[["all","Todo"],["local","Biblioteca"],["yt","YouTube Music"]].map(([k,t]) =>
      `<button class="chip" data-source="${k}">${t}</button>`).join("")}</div>
    <div id="search-out"></div>`;
  const input = main.querySelector("#yt-input");
  const out = main.querySelector("#search-out");
  const submit = main.querySelector("#yt-btn");
  const isLink = q => /^https?:\/\//i.test(q);
  const scope = () => state.scope || "all";
  function mark() {
    main.querySelectorAll("[data-source]").forEach(b => {
      b.setAttribute("aria-pressed", String(b.dataset.source === scope()));
      b.classList.toggle("active", b.dataset.source === scope());
    });
    submit.textContent = isLink(input.value.trim()) ? "Bajar enlace" : "Buscar";
  }
  function stop() {
    clearTimeout(timer);
    controller?.abort();
  }
  routeSignal.addEventListener("abort", stop, { once:true });
  function suggestions() {
    out.innerHTML = `<section class="section">
      <div class="section-head"><h2>${history.length ? "Últimas búsquedas" : "Tu música, en un solo sitio"}</h2>
      ${history.length ? `<button id="clear-history" class="btn-sm">Limpiar</button>` : ""}</div>
      <div class="chips">${history.map(h => `<button class="chip" data-yhist="${esc(h)}">${esc(h)}</button>`).join("")}</div>
      <p class="muted small">Busca en tu biblioteca y en YouTube Music. También puedes pegar un enlace para descargarlo.</p>
    </section>`;
    out.querySelectorAll("[data-yhist]").forEach(b => b.onclick = () => {
      input.value = b.dataset.yhist;
      run(false, true);
    });
    out.querySelector("#clear-history")?.addEventListener("click", () => {
      history = [];
      write(key, history);
      suggestions();
    });
  }
  async function run(restore = false, explicit = false) {
    stop();
    mark();
    const q = input.value.trim();
    if (explicit || state.stale || q !== state.q) {
      Object.assign(state, { q, data:null, local:null, pageAlbums:0, pageSongs:0, scroll:0, stale:false });
    }
    if (!q) return suggestions();
    if (isLink(q)) {
      out.innerHTML = '<div class="empty-state">Pulsa «Bajar enlace» para ponerlo en la cola de descargas.</div>';
      return;
    }
    if (q.length > 160) {
      out.innerHTML = '<div class="empty-state" role="status">Usa hasta 160 caracteres para buscar canciones, artistas o álbumes.</div>';
      return;
    }
    controller = new AbortController();
    const { signal } = controller;
    const valid = () => !signal.aborted && out.isConnected && q === input.value.trim();
    const local = scope() !== "yt", online = scope() !== "local";
    const pending = '<div class="empty-state" role="status">Buscando…</div>';
    out.innerHTML = `
      ${local ? `<section class="source-block"><div class="section-head"><h2 class="source-name">Biblioteca</h2>
        <button id="in-library" class="btn-sm">Ver todo ${icon("arrow",14)}</button></div><div id="local-results">${pending}</div></section>` : ""}
      ${online ? `<section class="source-block"><h2 class="source-name">YouTube Music</h2><div id="yt-results">${pending}</div></section>` : ""}`;
    out.querySelector("#in-library")?.addEventListener("click", () => ui.goLibrary("songs", {}, q));
    function record() {
      if (!valid() || history[0] === q) return;
      history = [q, ...history.filter(x => x !== q)].slice(0,10);
      write(key, history);
    }
    // Las pausas mientras se escribe no llenan el historial con prefijos.
    if (explicit) record();
    out.addEventListener("click", e => {
      if (e.target.closest(".track-row,.card,[data-artist],[data-open-artist],#in-library")) record();
    }, { capture:true, signal });
    async function fromLibrary() {
      const area = out.querySelector("#local-results");
      try {
        const data = state.local || await sub.search(q, { signal, songCount: 40 });
        if (!valid()) return;
        state.local = data;
        renderLocal(area, data, ui, online);
      } catch {
        if (valid()) retry(area, "La biblioteca no responde.", () => run());
      }
    }
    async function fromYT() {
      try {
        const data = state.data || await ytm.buscar(q, "", 0, signal);
        if (!valid()) return;
        state.data = data;
        ui.drawYTResults(signal);
      } catch {
        if (valid()) retry(out.querySelector("#yt-results"), "No se pudo consultar YouTube Music.", () => run());
      }
    }
    await Promise.all([local && fromLibrary(), online && fromYT()]);
    if (restore && valid()) main.scrollTop = state.scroll || 0;
  }
  input.oninput = () => {
    stop();
    mark();
    Object.assign(state, { q:input.value.trim(), data:null, local:null, pageSongs:0, pageAlbums:0, scroll:0 });
    out.innerHTML = '<div class="empty-state" role="status">Buscando…</div>';
    if (!state.q || isLink(state.q)) run();
    else timer = setTimeout(() => run(), 460);
  };
  main.querySelector("form").onsubmit = async e => {
    e.preventDefault();
    if (matchMedia("(pointer:coarse)").matches) input.blur();
    const text = input.value.trim();
    if (!isLink(text)) return run(false, true);
    submit.disabled = true;
    try {
      await ytm.bajarUrl(text);
      toast("Enlace en la cola de descargas");
      ui.refreshDlBadge();
    } catch { toast("No se pudo añadir el enlace"); }
    finally { submit.disabled = false; }
  };
  main.querySelectorAll("[data-source]").forEach(b => b.onclick = () => {
    state.scope = b.dataset.source;
    run();
  });
  const ready = run(true);
  if (!state.q || state.focus) {
    input.focus({ preventScroll:true });
    input.select();
    state.focus = false;
  }
  return ready;
}
