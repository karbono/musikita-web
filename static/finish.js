// Fin de la cola: aviso pequeño para seguir con música parecida y, si se quiere, notificación.
import * as player from "./player.js";
import { read, write } from "./widgets.js";

const NOTICE = "mk-end-notice";
const TAG = "mk-fin";

export const finishNotices = () => "Notification" in window && Notification.permission === "granted" && read(NOTICE, false) === true;

/** Pide permiso solo cuando se activa. Devuelve cómo ha quedado. */
export async function setFinishNotices(on) {
  if (on && await Notification.requestPermission() !== "granted") on = false;
  write(NOTICE, on);
  return on;
}

const registration = async () => navigator.serviceWorker?.getRegistration();

async function announce(track) {
  if (!document.hidden || !finishNotices()) return;
  const reg = await registration();
  await reg?.showNotification("Se acabó la lista", {
    body: `¿Seguir con música parecida a «${track.title}»?`, tag: TAG, silent: true, icon: "/static/icon-192.png",
    actions: [{ action: "seguir", title: "Seguir" }],
  });
}

async function withdraw() {
  const reg = await registration();
  for (const notice of await reg?.getNotifications?.({ tag: TAG }) || []) notice.close();
}

export function initFinish() {
  const get = id => document.getElementById(id);
  const bar = get("finish-bar");
  let phase = null;
  get("finish-go").onclick = () => player.continueList();
  get("finish-close").onclick = () => player.dismissFinish();
  player.subscribe(({ finish }) => {
    const now = finish?.phase || null;
    if (now === phase) return;
    const before = phase;
    phase = now;
    bar.hidden = !now;
    if (now) {
      const loading = now === "loading";
      get("finish-title").textContent = loading ? "Buscando música parecida…" : "Se acabó la lista";
      get("finish-sub").textContent = loading ? "Empieza sola en cuanto esté" : "¿Seguir con música parecida?";
      get("finish-go").hidden = loading;
    }
    if (now === "ask" && !before) announce(finish.track).catch(() => {});
    else if (before === "ask") withdraw().catch(() => {});
  });
  navigator.serviceWorker?.addEventListener("message", e => {
    if (e.data?.type === "mk-seguir" && player.state.finish) player.continueList();
  });
}
