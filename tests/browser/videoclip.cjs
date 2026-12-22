// Videoclip con vídeo real y fallos provocados. CLIP = webm mudo de ~60 s; SONG = audio de ~60 s.
const { firefox } = require("playwright");
const assert = require("node:assert/strict");
const { createServer } = require("node:http");
const { readFileSync } = require("node:fs");
const clip = readFileSync(process.env.CLIP), song = readFileSync(process.env.SONG);

(async () => {
  let fails = 0, stall = false, asked = [];
  const server = createServer((req,res)=>{
    const url = new URL(req.url,"http://localhost");
    const file = url.pathname === "/" ? "index.html" : url.pathname.match(/^\/static\/v\d+\/([a-z-]+\.(?:css|js))$/)?.[1];
    if (file) {
      res.setHeader("Content-Type",file.endsWith("js") ? "text/javascript" : file.endsWith("css") ? "text/css" : "text/html");
      return res.end(readFileSync("static/"+file));
    }
    const video = url.pathname.startsWith("/api/ver/");
    if (video || url.pathname.includes("stream")) {
      const data = video ? clip : song;
      if (video) {
        asked.push(url.searchParams.get("codec"));
        if (fails > 0) { fails--; res.statusCode = 502; return res.end(); }
      }
      const start = Number(/bytes=(\d+)-/.exec(req.headers.range || "")?.[1] || 0);
      res.writeHead(206,{"Content-Type":video ? "video/webm" : "audio/ogg","Accept-Ranges":"bytes",
        "Content-Length":data.length-start,"Content-Range":`bytes ${start}-${data.length-1}/${data.length}`});
      if (video && stall) return res.write(data.subarray(start,start+2000));
      return res.end(data.subarray(start));
    }
    res.setHeader("Content-Type","application/json");
    res.end(JSON.stringify(url.pathname === "/sesion" ? {user:"demo",view:"test"} :
      url.pathname === "/api/videoclip" ? {estado:"ok",video:"ddddddddddd",desfase:5} :
      url.pathname.startsWith("/api/web/") ? {items:[],total:0,genres:[],years:[]} : {"subsonic-response":{status:"ok"}}));
  }).listen(0);
  const browser = await firefox.launch({executablePath:process.env.FIREFOX_BIN,
    firefoxUserPrefs:{"media.autoplay.default":0,"media.autoplay.blocking_policy":0}});
  const base = `http://localhost:${server.address().port}/`;
  async function run(name,setup,limit,check) {
    asked = []; fails = 0; stall = false;
    setup();
    const page = await browser.newPage({viewport:{width:1280,height:800},serviceWorkers:"block"});
    const errors = [];
    page.on("pageerror",e=>errors.push(e.message));
    await page.addInitScript(()=>localStorage.setItem("musikita_np_media","video"));
    await page.goto(base);
    await page.waitForFunction(()=>document.documentElement.style.getPropertyValue("--accent"));
    await page.evaluate(async ()=>{
      const src = document.querySelector("script[type=module]").src;
      const player = await import(new URL("player.js",src).href);
      window.shown = [];
      const wrap = document.getElementById("np-video-wrap"), v = document.getElementById("np-video");
      const a = document.getElementById("audio-main");
      window.t0 = performance.now();
      new MutationObserver(()=>{ if (!wrap.classList.contains("hidden")) window.shown.push({ready:v.readyState,
        drift:v.currentTime-a.currentTime-5,at:performance.now()-window.t0}); }).observe(wrap,{attributes:true});
      document.getElementById("now-playing-view").classList.remove("hidden");
      player.playQueue([{id:"t1",title:"Demo",artist:"A",duration:60}]);
    });
    await page.waitForFunction(()=>!document.getElementById("np-video-wrap").classList.contains("hidden"),null,{timeout:limit});
    const first = await page.evaluate(()=>window.shown[0]);
    assert(first.ready >= 2,name+": se enseña con imagen");
    assert(Math.abs(first.drift) < 0.6,name+": en su sitio, "+first.drift);
    if (check) await check(page);
    assert.deepEqual(errors,[]);
    console.log(name,"OK",Math.round(first.at)+" ms, desvío "+first.drift.toFixed(2)+" s",asked.join(","));
    await page.close();
  }
  try {
    await Promise.resolve();
    await run("normal",()=>{},8000,async page=>{
      await page.waitForTimeout(3000);
      const s = await page.evaluate(()=>({drift:document.getElementById("np-video").currentTime-document.getElementById("audio-main").currentTime-5,
        n:document.getElementById("np-video").readyState}));
      assert(Math.abs(s.drift) < 0.25 && s.n >= 3,JSON.stringify(s));
    });
    await run("dos 502 seguidos",()=>{ fails = 2; },15000,async ()=>assert.equal(new Set(asked).size,1));
    await run("sin datos y recarga",()=>{ stall = true; setTimeout(()=>{ stall = false; },6000); },40000);
  } finally { await browser.close(); server.closeAllConnections(); server.close(); }
})().catch(error=>{ console.error(error); process.exit(1); });
