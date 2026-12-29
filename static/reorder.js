/**
 * Reordenación compartida con Pointer Events (ratón y táctil) y teclado.
 * Funciona tanto en listas de playlist como en la cola de reproducción.
 */

export function moveItem(list, from, to) {
  if (!Array.isArray(list)) return [];
  const next = list.slice();
  if (from < 0 || from >= next.length || to < 0 || to >= next.length || from === to) {
    return next;
  }
  const [item] = next.splice(from, 1);
  next.splice(to, 0, item);
  return next;
}

const GRIP_SVG = `<svg width="14" height="14" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><circle cx="5.5" cy="3.5" r="1.3"/><circle cx="10.5" cy="3.5" r="1.3"/><circle cx="5.5" cy="8" r="1.3"/><circle cx="10.5" cy="8" r="1.3"/><circle cx="5.5" cy="12.5" r="1.3"/><circle cx="10.5" cy="12.5" r="1.3"/></svg>`;

function escAttr(s) {
  return String(s || "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  }[c]));
}

export function dragHandleHTML(index, title = "") {
  const safe = escAttr(title);
  const label = safe
    ? `Reordenar ${safe}. Arrastra o usa las flechas arriba y abajo.`
    : "Reordenar. Arrastra o usa las flechas arriba y abajo.";
  return `<button type="button" class="drag-handle" data-drag-handle="${index}" aria-label="${label}" title="Arrastrar para reordenar (o flechas ↑/↓)">${GRIP_SVG}</button>`;
}

function defaultScrollParent(el) {
  let node = el;
  while (node && node !== document.body && node !== document.documentElement) {
    const style = getComputedStyle(node);
    if (/(auto|scroll)/.test(style.overflowY) && node.scrollHeight > node.clientHeight + 2) {
      return node;
    }
    node = node.parentElement;
  }
  return document.scrollingElement || document.documentElement;
}

/**
 * Engancha drag & drop y teclado en un contenedor con filas reordenables.
 * Usa delegación de eventos para sobrevivir a re-renderizados o listas virtuales.
 */
export function bindDragReorder(
  container,
  {
    rowSelector = ".track-row",
    idxAttr = "data-idx",
    getScrollParent = defaultScrollParent,
    canStart = () => true,
    onMove,
  } = {}
) {
  if (!container || container.dataset.reorderBound || typeof onMove !== "function") return;
  container.dataset.reorderBound = "1";

  let drag = null;

  const clearIndicators = () => {
    container.querySelectorAll(".drop-before, .drop-after, .is-dragging").forEach((el) => {
      el.classList.remove("drop-before", "drop-after", "is-dragging");
    });
  };

  const stopAutoScroll = () => {
    if (drag?.raf) {
      cancelAnimationFrame(drag.raf);
      drag.raf = 0;
    }
  };

  const finish = (commit) => {
    if (!drag) return;
    stopAutoScroll();
    const active = drag;
    drag = null;
    document.removeEventListener("keydown", onKeyCancel, true);
    container.classList.remove("is-reordering");
    clearIndicators();
    if (commit && active.targetIdx !== null && active.targetIdx !== active.from) {
      onMove(active.from, active.targetIdx);
    }
  };

  const onKeyCancel = (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      finish(false);
    }
  };

  const computeTarget = (clientY) => {
    const rows = Array.from(container.querySelectorAll(rowSelector));
    if (!rows.length) return null;
    let bestRow = null;
    let after = false;
    for (const row of rows) {
      const rect = row.getBoundingClientRect();
      const mid = rect.top + rect.height / 2;
      if (clientY < mid) {
        bestRow = row;
        after = false;
        break;
      }
      bestRow = row;
      after = true;
    }
    if (!bestRow) return null;
    const idx = Number(bestRow.getAttribute(idxAttr));
    if (!Number.isInteger(idx)) return null;
    return { row: bestRow, idx, after };
  };

  const updateDropTarget = (clientY) => {
    if (!drag) return;
    container.querySelectorAll(".drop-before, .drop-after").forEach((el) => {
      el.classList.remove("drop-before", "drop-after");
    });
    const hit = computeTarget(clientY);
    if (!hit) {
      drag.targetIdx = null;
      return;
    }
    const rawPos = hit.after ? hit.idx + 1 : hit.idx;
    const targetIdx = rawPos > drag.from ? rawPos - 1 : rawPos;
    drag.targetIdx = targetIdx;
    if (targetIdx !== drag.from) {
      hit.row.classList.add(hit.after ? "drop-after" : "drop-before");
    }
  };

  const autoScrollTick = () => {
    if (!drag) return;
    if (!container.isConnected) {
      finish(false);
      return;
    }
    const scroller = drag.scroller;
    const isDoc = scroller === document.scrollingElement || scroller === document.documentElement;
    const rect = isDoc
      ? { top: 0, bottom: window.innerHeight }
      : scroller.getBoundingClientRect();
    const edge = 56;
    let delta = 0;
    if (drag.lastY < rect.top + edge) {
      delta = -Math.ceil(((rect.top + edge - drag.lastY) / edge) * 14);
    } else if (drag.lastY > rect.bottom - edge) {
      delta = Math.ceil(((drag.lastY - (rect.bottom - edge)) / edge) * 14);
    }
    if (delta) {
      scroller.scrollTop += delta;
      updateDropTarget(drag.lastY);
    }
    drag.raf = requestAnimationFrame(autoScrollTick);
  };

  container.addEventListener("pointerdown", (e) => {
    if (drag) return;
    const handle = e.target.closest("[data-drag-handle]");
    if (!handle || !container.contains(handle)) return;
    if (e.pointerType === "mouse" && e.button !== 0) return;
    if (!canStart()) return;
    const row = handle.closest(rowSelector);
    if (!row) return;
    const from = Number(row.getAttribute(idxAttr));
    if (!Number.isInteger(from) || from < 0) return;

    e.preventDefault();
    e.stopPropagation();
    try {
      container.setPointerCapture(e.pointerId);
    } catch { /* navegadores sintéticos sin pointer activo */ }

    drag = {
      pointerId: e.pointerId,
      from,
      targetIdx: from,
      lastY: e.clientY,
      scroller: getScrollParent(container),
      raf: 0,
    };
    row.classList.add("is-dragging");
    container.classList.add("is-reordering");
    document.addEventListener("keydown", onKeyCancel, true);
    drag.raf = requestAnimationFrame(autoScrollTick);
  });

  container.addEventListener("pointermove", (e) => {
    if (!drag || e.pointerId !== drag.pointerId) return;
    e.preventDefault();
    drag.lastY = e.clientY;
    updateDropTarget(e.clientY);
  });

  const endPointer = (commit) => (e) => {
    if (!drag || e.pointerId !== drag.pointerId) return;
    finish(commit);
  };
  container.addEventListener("pointerup", endPointer(true));
  container.addEventListener("pointercancel", endPointer(false));
  container.addEventListener("lostpointercapture", endPointer(false));

  container.addEventListener("keydown", (e) => {
    const handle = e.target.closest("[data-drag-handle]");
    if (!handle || !container.contains(handle)) return;
    if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
    if (!canStart()) return;
    const row = handle.closest(rowSelector);
    if (!row) return;
    const from = Number(row.getAttribute(idxAttr));
    if (!Number.isInteger(from)) return;
    const to = e.key === "ArrowUp" ? from - 1 : from + 1;
    if (to < 0) return;
    e.preventDefault();
    e.stopPropagation();
    onMove(from, to);
  });
}
