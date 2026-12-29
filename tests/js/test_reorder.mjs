import test from "node:test";
import assert from "node:assert/strict";
import { moveItem, dragHandleHTML } from "../../static/reorder.js";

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
