import test from "node:test";
import assert from "node:assert/strict";
import { moveItem, dragHandleHTML } from "../../static/reorder.js";
import { readFileSync, writeFileSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));

test("moveItem mueve elementos sin mutar el array original", () => {
  const src = ["a", "b", "c", "d"];
  const movedDown = moveItem(src, 0, 2);
  assert.deepEqual(movedDown, ["b", "c", "a", "d"]);
  assert.deepEqual(src, ["a", "b", "c", "d"]);

  const movedUp = moveItem(src, 3, 1);
  assert.deepEqual(movedUp, ["a", "d", "b", "c"]);
  assert.deepEqual(src, ["a", "b", "c", "d"]);
});

test("moveItem respeta extremos, índices iguales y fuera de rango", () => {
  const src = ["a", "b", "c"];
  assert.deepEqual(moveItem(src, 0, 2), ["b", "c", "a"]);
  assert.deepEqual(moveItem(src, 2, 0), ["c", "a", "b"]);
  assert.deepEqual(moveItem(src, 1, 1), ["a", "b", "c"]);
  assert.deepEqual(moveItem(src, -1, 1), ["a", "b", "c"]);
  assert.deepEqual(moveItem(src, 1, 5), ["a", "b", "c"]);
  assert.deepEqual(moveItem(null, 0, 1), []);
});

test("moveItem conserva duplicados correctamente", () => {
  const src = ["x", "a", "x", "b"];
  assert.deepEqual(moveItem(src, 2, 0), ["x", "x", "a", "b"]);
  assert.deepEqual(moveItem(src, 0, 3), ["a", "x", "b", "x"]);
});

test("dragHandleHTML escapa atributos peligrosos", () => {
  const html = dragHandleHTML(3, 'Song "A" <script>&\'x\'');
  assert.match(html, /data-drag-handle="3"/);
  assert.ok(!html.includes("<script>"));
  assert.ok(html.includes("&quot;A&quot;"));
  assert.ok(html.includes("&lt;script&gt;"));
  assert.ok(html.includes("&amp;"));
  assert.ok(html.includes("&#39;x&#39;"));
});

test("undoMoveIndex calcula la inversa exacta de moveQueueItem", async () => {
  const dir = mkdtempSync(join(tmpdir(), "mk-undo-"));
  try {
    writeFileSync(join(dir, "package.json"), '{"type":"module"}');
    writeFileSync(join(dir, "api.js"), "export const sub={};export const ytm={};export const streamUrl=()=>'';export const coverUrl=()=>'';");
    writeFileSync(join(dir, "player.mjs"), readFileSync(join(here, "..", "..", "static", "player.js"), "utf8"));
    const { undoMoveIndex } = await import(pathToFileURL(join(dir, "player.mjs")).href);
    // [A, B, C] suena B (1). Mover A (0) al final (2) -> [B, C, A], state.index=0. Undo -> 1 (B)
    assert.equal(undoMoveIndex(0, 0, 2), 1);
    // [A, B, C] suena B (1). Mover C (2) al inicio (0) -> [C, A, B], state.index=2. Undo -> 1 (B)
    assert.equal(undoMoveIndex(2, 2, 0), 1);
    // [A, B, C] suena A (0). Mover A (0) al final (2) -> [B, C, A], state.index=2. Undo -> 0 (A)
    assert.equal(undoMoveIndex(2, 0, 2), 0);
    // [A, B, C] suena C (2). Mover C (2) al inicio (0) -> [C, A, B], state.index=0. Undo -> 2 (C)
    assert.equal(undoMoveIndex(0, 2, 0), 2);
    // Sin cambio cuando el movimiento no afecta al índice
    assert.equal(undoMoveIndex(0, 1, 2), 0);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
