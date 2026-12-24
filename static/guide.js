// Guía breve: las mismas explicaciones que la app, en Ajustes y una vez en Inicio.
import { userKey } from "./api.js";
import { icon, read, write } from "./widgets.js";

const VERSION = 4;
export const STEPS = [
  ["disc", "Un reproductor a tu gusto", "En Ahora suena, pulsa <b>Vista</b> para cambiar la disposición o convertir la carátula en vinilo, casete o CD. Los estilos están en Ajustes → Apariencia."],
  ["radio", "Colas y radio", "En Ajustes → Reproducción eliges cuánto dura una radio, si las radios se guardan solas y cuántas colas anteriores se recuerdan."],
  ["clock", "Vuelve a una cola anterior", "Al poner otra música, la cola que sonaba pasa al Historial de colas: puedes retomarla donde estaba o guardarla como lista."],
  ["next", "Cuando se acaba una lista", "Un aviso te ofrece seguir con música parecida. En Ajustes → Reproducción puedes hacer que siga sola o que pare."],
  ["sync", "Los mismos ajustes en todas partes", "El estilo, la carátula, la radio y las colas se comparten con la app. Si quieres otro estilo aquí, cámbialo en Ajustes → Apariencia → Compartir ajustes."],
  ["down", "Trae tu música", "Importa tus listas de YouTube Music, Spotify o Deezer desde Ajustes → Reproducción."],
];
const key = () => userKey("mk-guide");
export const guidePending = () => read(key(), 0) !== VERSION;
export const guideSeen = () => write(key(), VERSION);

export function openGuide({ box, modal }) {
  guideSeen();
  box.innerHTML = `<div class="row between"><h2>Guía rápida</h2>
    <button class="btn-icon" aria-label="Cerrar guía">${icon("close")}</button></div>
    <ol class="guide-steps">${STEPS.map(([symbol,title,text]) =>
      `<li><span class="set-symbol">${icon(symbol,20)}</span><div><h3>${title}</h3><p class="muted">${text}</p></div></li>`).join("")}</ol>
    <button class="btn-primary" data-close>Entendido</button>`;
  box.querySelectorAll("button").forEach(b => b.onclick = () => modal.close());
  if (!modal.open) modal.showModal();
}
