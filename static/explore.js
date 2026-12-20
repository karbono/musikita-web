import { apiJson, userKey } from "./api.js";
import * as player from "./player.js";
import { filterFields } from "./library.js";
import { icon, esc, options, retry, read, write } from "./widgets.js";

const key = () => userKey("mk-smart");
const catalog = (params, signal) =>
  apiJson("/api/web/catalogo?" + new URLSearchParams({ kind:"songs", ...params }), { signal });

export async function smartForm(ui, settings = {}, meta = {}) {
  const { modal, box, toast } = ui;
  box.innerHTML = `<div class="row between"><h2>Lista inteligente</h2>
    <button class="btn-icon" id="smart-x" aria-label="Cerrar">${icon("close")}</button></div>
    <div id="smart-edit" class="empty-state">Cargando filtros…</div>`;
  modal.showModal();
  box.querySelector("#smart-x").onclick = () => modal.close();
  const target = box.querySelector("#smart-edit");
  try {
    if (!meta.genres?.length) meta = await catalog({limit:1});
  } catch {
    retry(target, "No se pudieron cargar los filtros.", () => smartForm(ui,settings));
    return;
  }
  if (!target.isConnected || !modal.open) return;
  target.className = "";
  target.innerHTML = `<form class="stack">
    <label class="field">Nombre<input class="input" name="name" required pattern=".*\\S.*" maxlength="60"
      value="${esc(settings.name)}" placeholder="Mis favoritas de rock"></label>
    <div class="fields">
      ${filterFields(settings,meta,ui.genreName)}
      <label>Orden<select name="sort">${options(ui.sorts.map(s => [s.key,s.label]),settings.sort)}</select></label>
      <label>Máximo de canciones<select name="limit">${options([20,50,100,200,300].map(n => [n,n]),settings.limit || 50)}</select></label>
    </div>
    <p class="muted small">Se guarda en este navegador para tu cuenta. Cada vez que la abras se actualizará con tu biblioteca y tus escuchas.</p>
    <div class="error-text" id="smart-error" role="alert"></div>
    <div class="row gap-sm wrap end">
      ${settings.id ? '<button type="button" class="btn-sm danger" id="smart-delete">Eliminar lista</button>' : ""}
      <button class="btn-primary">Guardar lista</button>
    </div></form>`;
  target.querySelector("input").focus();
  target.querySelector("form").onsubmit = e => {
    e.preventDefault();
    const values = Object.fromEntries(new FormData(e.target));
    values.name = values.name.trim();
    if (!values.name) return;
    // getRandomValues también existe en navegadores anteriores a randomUUID.
    const id = settings.id || Array.from(crypto.getRandomValues(new Uint8Array(16)),
      byte => byte.toString(16).padStart(2, "0")).join("");
    const lists = read(key(), []).filter(l => l.id !== id);
    if (!write(key(), [{ id, ...values }, ...lists])) {
      target.querySelector("#smart-error").textContent = "No queda espacio para guardar la lista.";
      return;
    }
    toast("Lista inteligente guardada");
    ui.navigate("#smart/" + id);
  };
  target.querySelector("#smart-delete")?.addEventListener("click", () => ui.confirmModal({
    title: "Eliminar lista inteligente", text:"Las canciones seguirán en tu biblioteca.",
    action: async () => {
      if (!write(key(), read(key(), []).filter(s => s.id !== settings.id))) throw new Error("No se pudo eliminar");
      ui.goLibrary("playlists");
    },
  }));
}

function drawSelection(ui, root, songs, label) {
  if (!songs.length) {
    root.innerHTML = `<div class="empty-state">Aún no hay canciones que cumplan estas reglas.</div>`;
    return;
  }
  const time = ui.formatTotalDuration(songs.reduce((n,s) => n + (Number(s.duration) || 0), 0));
  root.innerHTML = `<div class="section-head">
    <span class="muted">${songs.length} temas · ${esc(time)}${label ? " · " + esc(label) : ""}</span>
    <div class="row gap-xs wrap">
      <button id="sel-play" class="btn-primary">${icon("play",15)} Reproducir</button>
      <button id="sel-add" class="btn-sm">${icon("queue",17)} A la cola</button>
    </div></div>
    <div class="list"></div>`;
  root.querySelector("#sel-play").onclick = () => player.playQueue(songs);
  root.querySelector("#sel-add").onclick = () => player.addManyToQueue(songs);
  ui.mountSongs(root.querySelector(".list"),songs);
}

function header(title, description) {
  return `<section class="section intro">
    <button class="hero-back" data-back>${icon("back",15)} Volver</button>
    <h1>${esc(title)}</h1><p class="muted">${esc(description)}</p>
  </section>`;
}

async function mix(ui, signal) {
  const main = ui.main;
  main.innerHTML = header("Sesión a medida", "Combina temas conocidos y canciones que aún no has escuchado.") +
    '<div class="empty-state">Consultando géneros…</div>';
  let meta;
  try { meta = await catalog({ limit:1 }, signal); }
  catch {
    if (!signal.aborted) retry(main.lastElementChild, "No se pudieron consultar los géneros.", () => mix(ui,signal));
    return;
  }
  if (signal.aborted) return;
  const previous = read(userKey("mk-session"),{});
  main.lastElementChild.outerHTML = `<form class="panel section stack" id="make-session">
    <div class="fields">
      <label>Duración<select name="minutes">${options([15,30,45,60,90,120,180].map(v=>[v,v+" min"]),previous.minutes || 45)}</select></label>
      <label>Género<select name="genre">${options([["","Todos"],...meta.genres.map(g=>[g,ui.genreName(g)])],previous.genre)}</select></label>
      <label>Ambiente<select name="mood">${options([["","Variado"],["calma","En calma"],["energia","Energía"],["baile","Para bailar"]],previous.mood)}</select></label>
    </div>
    <label class="discovery-slider">Descubrimiento <output></output>
      <input type="range" min="0" max="100" step="10" name="discovery" value="${Number(previous.discovery ?? 40)}">
    </label>
    <small class="muted">La duración y la proporción son aproximadas. El ambiente da prioridad al ritmo o al género cuando están disponibles.</small>
    <button class="btn-primary">${icon("spark")} Preparar sesión</button>
  </form><div id="session-result"></div>`;
  const form = main.querySelector("#make-session"), result = main.querySelector("#session-result");
  const slider = form.elements.discovery;
  slider.oninput = () => form.querySelector("output").textContent = slider.value + " %";
  slider.oninput();
  form.onsubmit = async e => {
    e.preventDefault();
    const params = new URLSearchParams(new FormData(form));
    write(userKey("mk-session"),Object.fromEntries(params));
    form.querySelector("button").disabled = true;
    result.innerHTML = '<div class="empty-state" role="status">Buscando canciones…</div>';
    try {
      const data = await apiJson("/api/web/sesion?" + params, { signal });
      if (signal.aborted) return;
      drawSelection(ui,result,data.items,data.discovery + " por descubrir");
      result.scrollIntoView({block:"start",behavior:"instant"});
      form.querySelector("button").innerHTML = icon("shuffle") + " Otra combinación";
    } catch {
      if (!signal.aborted) retry(result,"No se pudo preparar la sesión.", () => form.requestSubmit());
    } finally { form.querySelector("button").disabled = false; }
  };
}

function ranking(title, items, button) {
  const peak = Math.max(1,...items.map(i=>i[1]));
  return `<section class="panel rank"><h2>${esc(title)}</h2>${items.map(([name,n]) =>
    `<button type="button" class="rank-line" data-${button}="${esc(name)}">
      <span class="truncate">${esc(name)}</span><strong>${Number(n)}</strong>
      <i style="width:${100*n/peak}%"></i></button>`).join("")}</section>`;
}

function stats(ui, signal) {
  const { main } = ui;
  main.innerHTML = header("Tu música en cifras", "Tus escuchas registradas en Navidrome.") +
    `<div class="lib-tabs" id="stats-period">${[["7","Semana"],["30","30 días"],["365","Un año"]].map(([d,label]) =>
      `<button class="chip" data-days="${d}">${label}</button>`).join("")}</div><div id="stats-view"></div>`;
  const root = main.querySelector("#stats-view");
  let generation = 0;
  async function load(days) {
    const current = ++generation;
    main.querySelectorAll("[data-days]").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.days === days)));
    root.innerHTML = '<div class="empty-state">Calculando…</div>';
    try {
      const data = await apiJson("/api/web/estadisticas?days=" + days, { signal });
      if (signal.aborted || current !== generation) return;
      if (!data.plays) {
        root.innerHTML = '<div class="empty-state">Sin escuchas en este periodo. Prueba otro intervalo.</div>';
        return;
      }
      const peak = Math.max(1,...data.months.map(m=>m[1]));
      const month = m => new Date(m+"-15").toLocaleString("es-ES",{month:"short",year:"2-digit"});
      root.innerHTML = `
        <div class="stats-strip">${[[data.plays,"Reproducciones"],[data.minutes,"Minutos estimados"],[data.distinct,"Artistas"]].map(([n,l]) =>
          `<div class="stat-card"><strong class="stat-val">${Number(n).toLocaleString("es-ES")}</strong><span class="stat-lbl">${l}</span></div>`).join("")}</div>
        <p class="muted small section">Estimación según la duración de ${Number(data.matched)} de las ${Number(data.plays)} reproducciones. No se registran los segundos escuchados.</p>
        <div class="rank-grid">${ranking("Artistas",data.artists,"who")}
          ${ranking("Géneros",data.genres.map(([g,n])=>[ui.genreName(g),n]),"style")}
          ${ranking("Canciones",data.tracks.map(([a,t,n])=>[t+" · "+a,n]),"what")}
          <section class="panel rank"><h2>Escuchas por mes</h2><div class="bars">
            ${data.months.map(([m,n])=>`<div><b>${Number(n)}</b><i style="height:${n*75/peak}%"></i><span>${esc(month(m))}</span></div>`).join("")}
          </div></section>
        </div>`;
      root.querySelectorAll("[data-who]").forEach(b=>b.onclick=()=>ui.search(b.dataset.who));
      root.querySelectorAll("[data-what]").forEach((b,i)=>b.onclick=()=>ui.search(data.tracks[i][1]+" "+data.tracks[i][0]));
      root.querySelectorAll("[data-style]").forEach((b,i)=>b.onclick=()=>ui.goLibrary("songs",{genre:data.genres[i][0]}));
    } catch {
      if (!signal.aborted && current === generation) retry(root,"No se pudieron leer las escuchas.", () => load(days));
    }
  }
  main.querySelectorAll("[data-days]").forEach(b=>b.onclick=()=>load(b.dataset.days));
  return load("365");
}

export async function explore(ui, route, arg, signal) {
  const { main } = ui;
  if (route === "session") return mix(ui,signal);
  if (route === "stats") return stats(ui,signal);
  const smart = route === "smart";
  const list = smart ? read(key(),[]).find(l=>l.id === arg) :
    { name:"Redescubrir", rule:"rediscover", sort:"frequent", limit:80 };
  if (!list) {
    main.innerHTML = header("Lista no disponible","Esta lista está guardada en otro navegador o se ha eliminado.");
    return;
  }
  const { id, name, ...params } = list;
  main.innerHTML = header(name,smart ? "Lista inteligente · Se actualiza al abrirla" :
    "Canciones que has escuchado al menos dos veces y llevan más de 60 días sin sonar.") +
    `${smart ? '<button class="btn-sm section" id="edit-smart">Editar reglas</button>' : ""}<div id="selection" class="section">Cargando…</div>`;
  let data;
  if (smart) main.querySelector("#edit-smart").onclick = () => smartForm(ui,list,data);
  try {
    data = await catalog(params, signal);
    if (!Array.isArray(data?.items)) throw new Error();
  }
  catch {
    if (!signal.aborted) retry(main.querySelector("#selection"), "No se pudo abrir la lista.", () => explore(ui,route,arg,signal));
    return;
  }
  if (signal.aborted) return;
  drawSelection(ui,main.querySelector("#selection"),data.items);
}
