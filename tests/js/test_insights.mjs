import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const code = readFileSync(new URL("../../static/insights.js",import.meta.url));
const { inspectCollection, recapPages } = await import("data:text/javascript;base64,"+code.toString("base64"));

test("separar discos, formatos desconocidos y repeticiones por id", () => {
  const songs = [
    {id:"1",title:"A",track:1,suffix:"FLAC",bitRate:96},
    {id:"2",title:"A",track:3,suffix:"mp3",bitRate:96},
    {id:"3",title:"B",track:8,discNumber:2,suffix:"mp3"},
    {id:"3",title:"B",track:8,discNumber:2},
  ];
  assert.deepEqual(inspectCollection(songs,false),{
    formats:[["FLAC",1],["MP3",2],["Sin formato",1]],repeats:["B"],
    low:["A · 96 kbps"],gaps:["Disco 1 · 2"]
  });
  assert.deepEqual(inspectCollection(songs,true).gaps,[]);
});

test("resumen sin páginas vacías, con tres entradas y sin datos de cuenta", () => {
  const pages = recapPages({plays:10,distinct:5,minutes:20,artists:[],tracks:[],
    user:"private",genres:[["a",4],["b",3],["c",2],["d",1]]},s=>s.toUpperCase());
  assert.equal(pages.length,2);
  assert.deepEqual(pages[1][1],[["A",4],["B",3],["C",2]]);
  assert.ok(!JSON.stringify(pages).includes("private"));
});

test("una reordenación no es una novedad, ni una repetición",async()=>{
  const {newTracks}=await import("data:text/javascript;base64,"+code.toString("base64"));
  const one={titulo:"Sol",artista:"A"}, two={titulo:"Sol",artista:"B"};
  assert.deepEqual(newTracks([one],[two,{...one,titulo:"sol"},two]),[two]);
});
