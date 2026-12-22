import { recapPages } from "./insights.js";
import { apiJson, userKey } from "./api.js";
import * as player from "./player.js";
import { filterFields } from "./library.js";
import { saveHistoryEntry } from "./listening.js";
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

function drawSelection(ui, root, songs, { label, detail, saveAs } = {}) {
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
      ${saveAs ? `<button id="sel-save" class="btn-sm">${icon("playlist",17)} Guardar lista</button>` : ""}
    </div></div>
    ${detail ? `<p class="muted small session-detail">${esc(detail)}</p>` : ""}
    <div class="list"></div>`;
  root.querySelector("#sel-play").onclick = () => player.playQueue(songs);
  root.querySelector("#sel-add").onclick = () => player.addManyToQueue(songs);
  const save = root.querySelector("#sel-save");
  if (save) save.onclick = () => saveHistoryEntry(ui,{ name:saveAs, index:0, tracks:songs },save);
  ui.mountSongs(root.querySelector(".list"),songs);
}

function header(title, description) {
  return `<section class="section intro">
    <button class="hero-back" data-back>${icon("back",15)} Volver</button>
    <h1>${esc(title)}</h1><p class="muted">${esc(description)}</p>
  </section>`;
}

// De más a menos temas; «Otros» va al final porque no describe ningún estilo.
function genreChips({ genres, genreCounts = {} }, selected, genreName) {
  const count = g => Number(genreCounts[g]) || 0;
  return [...genres].sort((a,b) => (a === "otros") - (b === "otros") || count(b)-count(a) || genreName(a).localeCompare(genreName(b),"es"))
    .map(g => `<label class="chip"><input type="checkbox" name="genre" value="${esc(g)}"${selected.includes(g) ? " checked" : ""}>
      <span>${esc(genreName(g))}</span>${count(g) ? `<small aria-label="${count(g)} temas">${count(g)}</small>` : ""}</label>`).join("");
}

function genreSummary(songs, genreName) {
  const counts = new Map();
  for (const { genre } of songs) counts.set(genre,(counts.get(genre) || 0)+1);
  return [...counts].sort((a,b)=>b[1]-a[1]).map(([g,n])=>genreName(g)+" "+n).join(" · ");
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
  // Antes se guardaba un solo género, en `genre`.
  const selected = [previous.genres ?? previous.genre ?? []].flat();
  main.lastElementChild.outerHTML = `<form class="panel section stack" id="make-session">
    <div class="fields">
      <label>Duración<select name="minutes">${options([15,30,45,60,90,120,180].map(v=>[v,v+" min"]),previous.minutes || 45)}</select></label>
      <label>Ambiente<select name="mood">${options([["","Variado"],["calma","En calma"],["energia","Energía"],["baile","Para bailar"]],previous.mood)}</select></label>
    </div>
    <fieldset class="genre-picker">
      <legend>Géneros</legend>
      <div class="row between gap-sm"><span class="muted small" id="genre-status" role="status"></span>
        <button type="button" class="link-btn" id="genre-clear">Quitar selección</button></div>
      <div class="chips">${genreChips(meta,selected,ui.genreName)}</div>
    </fieldset>
    <label class="discovery-slider">Descubrimiento <output></output>
      <input type="range" min="0" max="100" step="10" name="discovery" value="${Number(previous.discovery ?? 40)}">
    </label>
    <small class="muted">La duración y la proporción son aproximadas. El ambiente da prioridad al ritmo o al género cuando están disponibles.</small>
    <button type="submit" class="btn-primary">${icon("spark")} Preparar sesión</button>
  </form><div id="session-result"></div>`;
  const form = main.querySelector("#make-session"), result = main.querySelector("#session-result");
  const slider = form.elements.discovery;
  slider.oninput = () => form.querySelector("output").textContent = slider.value + " %";
  slider.oninput();
  const submit = form.querySelector("[type=submit]"), clear = form.querySelector("#genre-clear");
  const boxes = [...form.querySelectorAll("[name=genre]")];
  const picked = () => boxes.filter(b => b.checked).map(b => b.value);
  function genreStatus() {
    const n = picked().length;
    clear.hidden = !n;
    form.querySelector("#genre-status").textContent = !n ? "Todos. Marca uno o varios para mezclarlos." :
      n === 1 ? "1 género elegido" : n + " géneros, a partes iguales";
  }
  boxes.forEach(b => b.onchange = genreStatus);
  clear.onclick = () => {
    boxes.forEach(b => b.checked = false);
    genreStatus();
    boxes[0]?.focus();
  };
  genreStatus();
  form.onsubmit = async e => {
    e.preventDefault();
    const params = new URLSearchParams(new FormData(form));
    const genres = picked();
    const { genre, ...settings } = Object.fromEntries(params);
    write(userKey("mk-session"),{ ...settings, genres });
    submit.disabled = true;
    result.innerHTML = '<div class="empty-state" role="status">Buscando canciones…</div>';
    try {
      const data = await apiJson("/api/web/sesion?" + params, { signal });
      if (signal.aborted) return;
      const names = genres.map(ui.genreName);
      drawSelection(ui,result,data.items,{
        label: data.discovery + " por descubrir",
        detail: genres.length === 1 ? "" : genreSummary(data.items,ui.genreName),
        saveAs: "Sesión" + (names.length ? " " + names.slice(0,3).join(" + ") + (names.length > 3 ? " y más" : "") : " a medida"),
      });
      result.scrollIntoView({block:"start",behavior:"instant"});
      submit.innerHTML = icon("shuffle") + " Otra combinación";
    } catch {
      if (!signal.aborted) retry(result,"No se pudo preparar la sesión.", () => form.requestSubmit());
    } finally { submit.disabled = false; }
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
      `<button class="chip" data-days="${d}">${label}</button>`).join("")}</div><details class="collection-check"><summary>Estado de mi biblioteca</summary><div id="health-result"></div></details><div id="stats-view"></div>`;
  const report = main.querySelector("#health-result");
  report.parentElement.ontoggle = async () => {
    if (!report.parentElement.open || report.dataset.busy) return;
    report.dataset.busy="1";
    report.textContent = "Consultando el índice…";
    try {
      const data = await apiJson("/api/web/salud",{signal});
      if (signal.aborted) return;
      report.innerHTML = `<div class="stats-strip">${[[data.total,"Pistas"],[data.lossless,"Formato sin pérdida"],
        [data.low,"Con pérdida por debajo de 128 kbps"],[data.incomplete,"Datos incompletos"]].map(([n,label])=>
        `<div class="stat-card"><strong class="stat-val">${Number(n)}</strong><span class="stat-lbl">${label}</span></div>`).join("")}</div>
        <p class="muted small">Estimación por etiquetas. No se analiza el audio ni se modifican archivos.</p>
        ${data.duplicates.length ? "<h3>Posibles duplicados</h3><p class='small muted'>Hasta 20 coincidencias por artista, título y duración.</p>" : ""}
        ${data.duplicates.map(([artist,title,count])=>`<button class="side-action">${esc(title)} · ${esc(artist)} × ${Number(count)}</button>`).join("")}`;
      report.querySelectorAll("button").forEach((b,i)=>b.onclick=()=>ui.goLibrary("songs",{},data.duplicates[i][1]));
    } catch (error) {
      delete report.dataset.busy;
      if (!signal.aborted) report.textContent=error.message || "No se pudo consultar la biblioteca.";
    }
  };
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
        <button id="open-recap" class="btn-sm section">Ver resumen en tarjetas</button>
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
      root.querySelector("#open-recap").onclick = () => openRecap(ui,data,days);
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

function openRecap({ modal, box, genreName, toast }, data, days) {
  const pages = recapPages(data, genreName);
  const period = "Últimos " + days + " días";
  box.innerHTML = `<div class="row between"><h3>Mi resumen</h3>
    <button class="btn-icon" aria-label="Cerrar">${icon("close")}</button></div>
    <canvas class="recap" width="900" height="1200" role="img"></canvas>
    <div class="recap-nav">
      <button class="btn-sm" id="recap-back" aria-label="Anterior">←</button>
      <span aria-live="polite"></span>
      <button class="btn-sm" id="recap-next" aria-label="Siguiente">→</button>
    </div>
    <button class="btn-primary" id="recap-save">Guardar tarjeta</button>`;
  box.querySelector("button").onclick = () => modal.close();
  const canvas = box.querySelector("canvas");
  const ctx = canvas.getContext("2d");
  const back = box.querySelector("#recap-back"), next = box.querySelector("#recap-next");
  let page = 0;
  function show(index) {
    page = index;
    const [heading, rows] = pages[index];
    const tone = [267,203,342,165][index];
    const background = ctx.createLinearGradient(0,0,900,1200);
    background.addColorStop(0,`hsl(${tone},65%,29%)`);
    background.addColorStop(1,"#070b17");
    ctx.fillStyle = background;
    ctx.fillRect(0,0,900,1200);
    ctx.strokeStyle = `hsla(${tone},90%,80%,0.22)`;
    ctx.lineWidth = 3;
    for (let r=50; r<440; r+=14) {
      ctx.beginPath(); ctx.arc(824,80,r,0,Math.PI*2); ctx.stroke();
    }
    function line(text,y,size,weight=600,color="#fff") {
      ctx.font = weight+" "+size+"px system-ui, sans-serif";
      ctx.fillStyle = color;
      const chars = Array.from(String(text)).slice(0,100);
      let shortened = chars.length < Array.from(String(text)).length;
      while (chars.length && ctx.measureText(chars.join("")+"…").width>760) {
        chars.pop(); shortened = true;
      }
      ctx.fillText(chars.join("")+(shortened?"…":""),64,y);
    }
    line(period,100,36);
    line(heading,258,84,800);
    rows.forEach(([name,n],i)=>{
      const top = 427 + i * 207;
      line(index ? "0"+(i+1)+"   /   "+n+" reproducciones" : n,top,33,500,"#ddd9f7");
      line(name,top+83,62,750);
    });
    line("MusiKita",1120,40,800);
    const description = [period,heading,...rows.map(row=>row.join(" "))].join(". ");
    canvas.setAttribute("aria-label",description);
    box.querySelector(".recap-nav span").textContent = (index+1)+" / "+pages.length;
    back.disabled = index === 0;
    next.disabled = index === pages.length-1;
  }
  back.onclick = () => show(page-1);
  next.onclick = () => show(page+1);
  box.querySelector("#recap-save").onclick = () => {
    const index = page;
    canvas.toBlob(blob=>{
      if (!blob) return toast("No se pudo guardar la tarjeta");
      const link = document.createElement("a");
      link.download = "musikita-"+days+"d-"+(index+1)+".png";
      link.href = URL.createObjectURL(blob);
      link.click();
      setTimeout(()=>URL.revokeObjectURL(link.href),30000);
    });
  };
  show(0);
  modal.showModal();
}
