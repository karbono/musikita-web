// Vista de Ahora suena: disposición, forma de la carátula y sus piezas móviles.
import { userKey } from "./api.js";
import { read, write } from "./widgets.js";
import * as player from "./player.js";

export const VIEWS = { classic:"Clásica", immersive:"Inmersiva", minimal:"Anillo", car:"Coche" };
export const COVERS = {
  skin:"La del estilo", classic:"Clásica", full:"Completa", vinyl:"Vinilo",
  cassette:"Casete", cd:"CD", polaroid:"Polaroid",
};
// Forma que trae cada estilo cuando se deja «La del estilo».
const SKIN_COVER = { hifi:"vinyl" };

const own = (list, id) => Object.prototype.hasOwnProperty.call(list, id);
export function cleanLook(raw) {
  return {
    view: own(VIEWS, raw?.view) ? raw.view : "classic",
    cover: own(COVERS, raw?.cover) ? raw.cover : "skin",
  };
}
export function coverFor(look, skin) {
  if (look.view === "minimal") return "ring";
  return look.cover === "skin" ? SKIN_COVER[skin] || "skin" : look.cover;
}
// La cinta pasa de un carrete a otro: lo que se conserva es el área, no el radio.
export function reels(fraction) {
  const p = Math.max(0, Math.min(1, Number(fraction) || 0));
  const size = part => Math.round(Math.sqrt(0.16 + 0.84 * part) * 1000) / 1000;
  return [size(1 - p), size(p)];
}
// Ángulo desde las doce, en el sentido del reloj, como fracción de la canción.
export function ringFraction(x, y, box) {
  const angle = Math.atan2(x - box.left - box.width / 2, box.top + box.height / 2 - y);
  return (angle / (2 * Math.PI) + 1) % 1;
}

let view, form, panel, button, look;
const storeKey = () => userKey("np-look");

export const coverButtons = () => Object.entries(COVERS).map(([id, name]) =>
  `<button type="button" data-np-pick="cover" value="${id}"><i class="np-pick-${id}" aria-hidden="true"></i>${name}</button>`).join("");
export const currentLook = () => cleanLook(read(storeKey(), {}));
export function setLook(patch) {
  look = cleanLook({ ...currentLook(), ...patch });
  write(storeKey(), look);
  if (view) paint();
  return look;
}

function paint() {
  view.dataset.view = look.view;
  view.dataset.cover = coverFor(look, document.documentElement.dataset.skin);
  for (const option of panel.querySelectorAll("[data-np-pick]")) {
    option.setAttribute("aria-pressed", String(look[option.dataset.npPick] === option.value));
  }
  panel.querySelector("#np-look-covers").hidden = look.view === "minimal";
  const label = "Vista: " + VIEWS[look.view];
  button.title = label;
  button.setAttribute("aria-label", label);
}

function progress() {
  const seek = document.getElementById("np-seek-bar");
  const fraction = (Number(seek.value) || 0) / 1000;
  const [left, right] = reels(fraction);
  form.style.setProperty("--p", String(fraction));
  form.style.setProperty("--reel-a", String(left));
  form.style.setProperty("--reel-b", String(right));
}

export function refreshStage() {
  if (!view) {
    view = document.getElementById("now-playing-view");
    form = document.getElementById("np-form");
    panel = document.getElementById("np-look");
    button = document.getElementById("btn-np-look");
    if (!view || !form || !panel || !button) { view = null; return; }
    const options = (kind, list) => Object.entries(list).map(([id, name]) =>
      `<button type="button" data-np-pick="${kind}" value="${id}"><i class="np-pick-${id}" aria-hidden="true"></i>${name}</button>`).join("");
    document.getElementById("np-look-views").innerHTML = options("view", VIEWS);
    document.getElementById("np-look-list").innerHTML = coverButtons();
    panel.addEventListener("click", e => {
      const option = e.target.closest("[data-np-pick]");
      if (!option) return;
      setLook({ [option.dataset.npPick]: option.value });
    });
    panel.addEventListener("toggle", e => button.setAttribute("aria-expanded", String(e.newState === "open")));
    // Esc cierra primero este menú, no Ahora suena.
    window.addEventListener("keydown", e => {
      if (e.key !== "Escape" || button.getAttribute("aria-expanded") !== "true") return;
      e.preventDefault();
      panel.hidePopover();
      button.focus();
    }, true);
    document.getElementById("np-ring").addEventListener("click", e => {
      player.seekFraction(ringFraction(e.clientX, e.clientY, e.currentTarget.getBoundingClientRect()));
    });
    new MutationObserver(paint).observe(document.documentElement, { attributes:true, attributeFilter:["data-skin"] });
    new MutationObserver(progress).observe(document.getElementById("np-seek-bar"), { attributes:true, attributeFilter:["style"] });
  }
  look = currentLook();
  paint();
  progress();
}
export function closeLook() {
  if (button?.getAttribute("aria-expanded") === "true") panel.hidePopover();
}
