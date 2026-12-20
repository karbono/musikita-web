import { apiJson, webFetch } from "./api.js";
import { esc, icon } from "./widgets.js";

function renderVotes(root, items, host) {
  const html = items.length ? items.map(item =>
    `<div class="proposal" data-proposal="${esc(item.id)}">
      <span>${esc(item.text)}</span>
      ${host ? `<b>${item.votes} ♡</b>
        <button class="btn-sm" data-search="${esc(item.text)}">Buscar</button>
        <button class="btn-icon" data-remove="${esc(item.id)}" aria-label="Retirar propuesta">${icon("close")}</button>` :
        `<button class="btn-sm" data-vote="${esc(item.id)}" aria-pressed="${item.mine}" aria-label="${item.mine ? "Retirar voto" : "Votar"} · ${item.votes}">${icon("like",16)} ${item.votes}</button>`}
    </div>`).join("") : '<p class="muted">Aún no hay propuestas.</p>';
  if (root.dataset.content !== html) {
    const active = document.activeElement;
    const row = root.contains(active) && active.closest("[data-proposal]");
    const index = row && [...row.querySelectorAll("button")].indexOf(active);
    root.innerHTML = html;
    root.dataset.content = html;
    if (row) {
      const current = [...root.children].find(r => r.dataset.proposal === row.dataset.proposal);
      current?.querySelectorAll("button")[index]?.focus({ preventScroll:true });
    }
  }
}

// Una consulta en vuelo. Al abandonar la vista o pasar a segundo plano se deja de sondear.
function poll(signal, action) {
  let timer, busy = false;
  const pending = [];
  async function run(body) {
    if (signal.aborted) return;
    if (busy) {
      if (!body) return;
      const same = pending.find(({ body:b }) => b.room === body.room && b.id === body.id && b.action === body.action);
      if (same) { same.body = body; return same.promise; }
      if (pending.length >= 60 && body.id) return;
      // El diálogo de cierre espera también cuando hay un sondeo en curso.
      const task = { body };
      task.promise = new Promise(resolve => { task.done = resolve; });
      pending.push(task);
      return task.promise;
    }
    clearTimeout(timer);
    busy = true;
    try { return await action(body || { action:"read" }); }
    finally {
      busy = false;
      if (!signal.aborted) {
        const next = pending.shift();
        if (next) next.done(run(next.body));
        else if (!document.hidden) timer = setTimeout(() => run(), 6000);
      }
    }
  }
  signal.addEventListener("abort", () => {
    clearTimeout(timer);
    for (const task of pending.splice(0)) task.done(false);
  }, { once:true });
  document.addEventListener("visibilitychange", () => {
    clearTimeout(timer);
    if (!document.hidden) run();
  }, { signal });
  return run;
}

export async function hostParty(ui, signal) {
  const { main } = ui;
  let key, page;
  main.innerHTML = `<section class="intro section"><button class="hero-back" data-back>${icon("back",15)} Volver</button>
    <h1>Modo fiesta</h1>
    <p class="muted">Comparte un QR con quien tenga acceso a MusiKita por la red local o la VPN. Las visitas solo verán las propuestas. Tú eliges qué se reproduce.</p></section>
    <div id="room"></div><p role="status" id="party-status"></p>`;
  const room = main.querySelector("#room"), status = main.querySelector("#party-status");
  const run = poll(signal, async body => {
    try {
      const current = await apiJson("/api/web/fiesta",{method:"POST",body:JSON.stringify(body),signal});
      if (signal.aborted) return;
      status.textContent = "";
      if (!current.open) {
        key = null;
        if (!room.querySelector("#start-party")) {
          room.innerHTML = `<button id="start-party" class="btn-primary">${icon("party")} Crear sala de 4 horas</button>`;
          room.querySelector("button").onclick = () => run({action:"start"});
        }
        return true;
      }
      if (current.room !== key || !page?.isConnected) {
        const { renderSVG } = await import("./qr.js");
        if (signal.aborted) return;
        key = current.room;
        // También al confirmar después de un sondeo, la acción pertenece
        // a la sala que se estaba viendo al abrir el diálogo.
        const opened = current.room;
        const url = location.origin + "/#fiesta/" + opened;
        room.innerHTML = `<div class="party-layout">
          <div class="panel stack">
            <div class="qr" role="img" aria-label="Código QR de la sala">${renderSVG(url,{border:4,ecc:"M"})}</div>
            <span class="muted small" id="party-end"></span>
            <input class="input" readonly aria-label="Enlace de invitación" value="${esc(url)}">
            <button id="party-copy" class="btn-primary">Copiar invitación</button>
            <button id="party-end-btn" class="btn-sm danger">Cerrar sala</button>
          </div>
          <div class="stack"><h2>Propuestas</h2><div class="panel" id="proposals"></div></div>
        </div>`;
        page = room.querySelector("#proposals");
        room.querySelector("#party-copy").onclick = async () => {
          try {
            await navigator.clipboard.writeText(url);
            ui.toast("Enlace copiado");
          } catch {
            room.querySelector("input").select();
            ui.toast("Copia el enlace seleccionado");
          }
        };
        room.querySelector("#party-end-btn").onclick = () => ui.confirmModal({
          title:"Cerrar sala", text:"Se cerrará la votación y dejará de funcionar el enlace.",
          okLabel:"Cerrar sala", action:async () => {
            if (!await run({action:"close",room:opened})) throw new Error("No se pudo confirmar el cierre. Comprueba la sala y vuelve a intentarlo.");
          },
        });
        page.onclick = e => {
          const btn = e.target.closest("button");
          if (btn?.dataset.search) ui.search(btn.dataset.search);
          if (btn?.dataset.remove) run({ action:"remove", id:btn.dataset.remove, room:opened });
        };
      }
      room.querySelector("#party-end").textContent = "Sala abierta · " + Math.ceil(current.remaining/60) + " min restantes";
      renderVotes(page,current.items,true);
    } catch {
      status.textContent = body.action === "read" ? "No se pudo actualizar la sala. Volveremos a intentarlo." :
        "No se pudo confirmar el cambio. Comprueba el estado de la sala e inténtalo de nuevo.";
    }
  });
  return run();
}

export async function joinParty(key) {
  // La invitación viaja en el fragmento y en cuerpos POST, nunca en el log de URLs.
  const controller = new AbortController();
  const { signal } = controller;
  document.body.className = "guest";
  document.body.innerHTML = `<main class="guest-page">
    <div class="brand"><img src="/static/icon.svg" width="32" height="32" alt=""> MusiKita</div>
    <h1>¿Qué te apetece escuchar?</h1>
    <p class="muted">Propón un tema o vota por tus favoritos. Quien organiza la fiesta elige qué poner.</p>
    <form class="row gap-sm wrap"><input required type="text" class="input" minlength="2" maxlength="100" placeholder="Canción y artista" aria-label="Canción y artista">
      <button class="btn-primary" disabled>Proponer</button></form>
    <p id="party-message" role="status"></p><div id="votes" class="panel"></div>
    <a href="/" class="link-btn">Ir a MusiKita</a></main>`;
  window.addEventListener("hashchange", () => location.reload(), { once:true });
  const form = document.querySelector("form"), input = form.querySelector("input");
  const message = document.getElementById("party-message"), votes = document.getElementById("votes");
  const submit = form.querySelector("button");
  function closed() {
    controller.abort();
    form.remove();
    votes.remove();
    message.textContent = "Esta sala está cerrada o el enlace no es válido.";
  }
  if (!/^[a-zA-Z0-9_-]{32}$/.test(key)) return closed();
  let ready = false, sending = false;
  let actionMessage = "";
  function notice(text) {
    actionMessage = text;
    message.textContent = text;
  }
  input.addEventListener("input", () => {
    if (actionMessage) notice("");
  });
  const run = poll(signal, async body => {
    try {
      const res = await webFetch("/fiesta/votar",{
        method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({ ...body, room:key }),signal,
      });
      if (res.status === 410) return closed();
      if (!res.ok && body.action === "read") throw new Error();
      if (res.status === 428) {
        notice("Permite las cookies de MusiKita y vuelve a intentarlo para participar.");
        return;
      }
      if (res.status === 400) {
        notice("Revisa la propuesta. Escribe entre 2 y 100 caracteres.");
        return;
      }
      if (res.status === 429) {
        notice("Has alcanzado el límite de la sala. Espera un poco o vota por otro tema.");
        return;
      }
      if (!res.ok) throw new Error();
      const data = await res.json();
      ready = true;
      renderVotes(votes,data.items,false);
      if (body.action === "propose" && input.value.trim() === body.text) input.value = "";
      if (body.action !== "read") actionMessage = "";
      message.textContent = actionMessage || ("Quedan " + Math.ceil(data.remaining/60) + " min de votación");
    } catch {
      message.textContent = "No se pudo actualizar la sala. Comprueba tu conexión.";
    } finally {
      if (body.action === "propose") sending = false;
      submit.disabled = !ready || sending;
    }
  });
  form.onsubmit = e => {
    e.preventDefault();
    if (!ready || sending) return;
    const text = input.value.trim();
    if (Array.from(text).length < 2) { notice("Escribe el nombre de una canción."); return; }
    sending = submit.disabled = true;
    run({ action:"propose",text });
  };
  votes.onclick = e => {
    const b = e.target.closest("[data-vote]");
    if (b) run({ action:"vote", id:b.dataset.vote, yes:b.getAttribute("aria-pressed") !== "true" });
  };
  return run();
}
