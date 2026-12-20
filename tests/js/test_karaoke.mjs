import { readFileSync } from "node:fs";
import test from "node:test";
import assert from "node:assert/strict";
const code=readFileSync(new URL("../../static/karaoke.js",import.meta.url));
const { parseLrc, prepareLine }=await import("data:text/javascript;base64,"+code.toString("base64"));

test("marcas reales, voces, tiempos múltiples y desfase",()=>{
  const lines=parseLrc("[ar:Prueba]\n[00:01.5][00:04.25]v2: <00:01.50>Uno <00:02.701>dos<00:03.12>");
  assert.deepEqual(lines.map(l=>l.t),[1500,4250]);
  assert.deepEqual(prepareLine(lines[0],100),{voice:"v2", text:"Uno dos",
    words:[{time:1600,text:"Uno "},{time:2801,text:"dos"}]});
  assert.equal(prepareLine(lines[1],100).words[0].time,4350);
  const inverse=parseLrc("[00:04.25][00:01.5]<00:01.50>Uno");
  assert.deepEqual(inverse.map(l=>prepareLine(l).words[0].time),[1500,4250]);
  assert.equal(prepareLine({texto:"bg: Eco"}).voice,"bg");
  assert.deepEqual(prepareLine({texto:"Sin marcas"}).words,[]);
  assert.throws(()=>parseLrc("Sin tiempos"));
  assert.throws(()=>parseLrc("[00:00]".repeat(1501)));
});
