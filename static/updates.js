// Versión de MusiKita: aviso de novedades y, si el servidor lo permite, actualización.
import { apiJson, userKey } from "./api.js";
import { esc, icon, read, write } from "./widgets.js";

const FAST = 4000, LIMIT = 20 * 60 * 1000;
let state = null, timer = 0, started = 0, listeners = new Set(), notify = () => {};

// «distinta» puede ser una copia con cambios propios: se ofrece en Ajustes, pero no se insiste.
export const pending = s => Boolean(s?.visible && s.estado === "nueva");
const offered = s => pending(s) || Boolean(s?.visible && s.estado === "distinta");
export function describe(s) {
  if (s.instalando) return ["Actualizando…", "MusiKita se reiniciará sola en unos minutos. La música puede cortarse un momento."];
  if (s.error) return ["No se pudo actualizar", s.error];
  switch (s.estado) {
    case "al_dia": return ["MusiKita está al día", ""];
    case "nueva": return ["Hay una versión nueva", s.cambios.length === 1 ? "1 cambio desde la tuya." : `${s.cambios.length} cambios desde la tuya.`];
    case "distinta": return ["Tu versión no es la publicada", "Es bastante antigua o tiene cambios propios. Esto es lo último del repositorio:"];
    case "desactivada": return ["Aviso de versiones desactivado", "Se activa en la configuración del servidor."];
    case "comprobando": return ["Buscando novedades…", ""];
    default: return ["No se pudo comprobar", "Revisa la conexión del servidor e inténtalo más tarde."];
  }
}

function publish(next) {
  state = next;
  const on = pending(state);
  for (const id of ["btn-settings", "btn-settings-mob"]) document.getElementById(id)?.classList.toggle("has-update", on);
  for (const listener of listeners) listener();
}

async function load(now = false) {
  publish(await apiJson("/api/actualizacion" + (now ? "?ahora=1" : "")));
  return state;
}

// Mientras se instala, el servidor desaparece un rato: los fallos aquí son lo esperado.
function follow() {
  clearTimeout(timer);
  started ||= Date.now();
  timer = setTimeout(async () => {
    try {
      const before = state;
      await load();
      if (!state.instalando) {
        started = 0;
        if (state.error) return notify("No se pudo actualizar MusiKita");
        if (before?.instalando && !offered(state)) {
          notify("MusiKita actualizada");
          setTimeout(() => location.reload(), 1500);
        }
        return;
      }
    } catch { /* Reiniciando. */ }
    if (Date.now() - started < LIMIT) follow();
    else { started = 0; publish({ ...state, instalando:false, error:"Tarda más de lo normal. Mira el registro del servidor." }); }
  }, FAST);
}

export async function initUpdates({ toast }) {
  notify = toast;
  await load();
  if (state.instalando) return follow();
  if (!pending(state)) return;
  // Un aviso por versión; el punto de Ajustes se queda hasta actualizar.
  const key = userKey("mk-update"), latest = state.cambios[0]?.id || "";
  if (latest && read(key, "") !== latest) {
    write(key, latest);
    toast("Hay una versión nueva de MusiKita. La tienes en Ajustes, Cuenta.");
  }
}

export function mountUpdates(root) {
  const paint = () => {
    if (!root.isConnected) { listeners.delete(paint); return; }
    root.hidden = !state?.visible;
    if (root.hidden) return;
    const [title, text] = describe(state), news = offered(state) && !state.instalando;
    const when = state.comprobado ? new Date(state.comprobado * 1000).toLocaleString("es", { dateStyle:"medium", timeStyle:"short" }) : "";
    root.innerHTML = `<h3>Versión</h3>
      <div class="upd ${news ? "upd-new" : ""}">
        <div role="status"><b>${esc(title)}</b>${text ? `<p>${esc(text)}</p>` : ""}</div>
        ${news ? `<ul>${state.cambios.slice(0, 6).map(c => `<li>${esc(c.titulo)}<small>${esc(c.fecha)}</small></li>`).join("")}</ul>` : ""}
        ${news && !state.automatica ? `<p>Para actualizar, ejecuta esto en el servidor, en la carpeta de MusiKita:</p>
          <div class="upd-cmd"><code>${esc(state.orden)}</code><button class="btn-sm" data-upd="copy">Copiar</button></div>` : ""}
        <div class="upd-actions">
          ${news && state.automatica ? `<button class="btn-primary" data-upd="install">Actualizar</button>` : ""}
          ${state.instalando || state.estado === "desactivada" ? "" : `<button class="btn-sm" data-upd="check">${icon("clock",16)} Buscar novedades</button>`}
          ${news ? `<a class="btn-sm" href="${esc(state.url)}" target="_blank" rel="noopener">Ver cambios</a>` : ""}
        </div>
        ${when ? `<small class="muted">Comprobado el ${esc(when)}${state.fallo ? ". El último intento falló." : ""}</small>` : ""}
      </div>`;
  };
  root.onclick = async e => {
    const button = e.target.closest("[data-upd]");
    if (!button) return;
    button.disabled = true;
    try {
      if (button.dataset.upd === "copy") {
        await navigator.clipboard.writeText(state.orden);
        notify("Orden copiada");
      } else if (button.dataset.upd === "check") {
        await load(true);
        if (state.instalando) follow();
      } else {
        await apiJson("/api/actualizacion", { method:"POST" });
        publish({ ...state, instalando:true, error:"" });
        follow();
      }
    } catch (error) {
      notify(button.dataset.upd === "copy" ? "No se pudo copiar" : error.message || "No se pudo conectar con el servidor");
    } finally { button.disabled = false; }
  };
  listeners.add(paint);
  paint();
  if (!state) load().catch(() => {});
}
