// Desde la raíz del proyecto, con Playwright y Firefox, sin servidor ni credenciales.
const { firefox } = require("playwright");
const assert = require("node:assert/strict");

(async () => {
  const browser = await firefox.launch({executablePath:process.env.FIREFOX_BIN});
  try {
    for (const width of [360,1280]) {
      const page = await browser.newPage({viewport:{width,height:800},serviceWorkers:"block"});
      page.setDefaultTimeout(7000);
      const saves = [];
      const errors = [];
      page.on("pageerror",error=>errors.push(error.message));
      await page.route("**/*",route=>{
        const url = new URL(route.request().url());
        const file = url.pathname === "/" ? "index.html" :
          url.pathname.match(/^\/static\/v\d+\/([a-z-]+\.(?:css|js))$/)?.[1];
        if (file) return route.fulfill({path:"static/"+file});
        if (url.pathname === "/api/web/playlist/guardar") {
          const {name,ids} = route.request().postDataJSON();
          saves.push([name,ids]);
          if (saves.length === 1) return route.fulfill({status:503,body:""});
        }
        return route.fulfill({json:url.pathname === "/sesion" ? {user:"demo",view:"test"} :
          {"subsonic-response":{status:"ok"}}});
      });
      await page.goto("https://test.invalid/");
      await page.waitForFunction(()=>document.documentElement.style.getPropertyValue("--accent"));
      await page.evaluate(async ()=>{
        const db = await new Promise(resolve=>{
          const open = indexedDB.open("musikita-queues",1);
          open.onupgradeneeded = ()=>open.result.createObjectStore("history",{autoIncrement:true}).createIndex("user","user");
          open.onsuccess = ()=>resolve(open.result);
        });
        const tx = db.transaction("history","readwrite");
        tx.objectStore("history").add({user:"queues:demo",time:Date.now(),seconds:15,index:1,
          tracks:["a","b","a"].map(id=>({id,title:"Demo "+id}))});
        await new Promise(resolve=>tx.oncomplete=resolve);
        db.close();
        location.hash="history";
      });
      const save = page.locator(".history-actions [data-save]");
      await save.click();
      await page.click('#modal-body [type=button]');
      assert.equal(saves.length,0);
      await save.click();
      await page.fill("#modal-body input","  Prueba  ");
      await page.click("#modal-body [type=submit]");
      await page.waitForSelector("#modal-body [role=alert]:has-text('503')");
      await page.click("#modal-body [type=submit]");
      await page.waitForSelector("dialog[open]",{state:"hidden"});
      assert.deepEqual(saves,Array(2).fill(["Prueba",["a","b","a"]]));
      assert.equal(await page.locator("#history-rows details[open]").count(),0);
      assert(await page.evaluate(()=>document.querySelector("#audio-main").paused && !document.querySelector("#audio-main").currentSrc));
      assert(await page.locator(".history-entry").evaluate(el=>el.scrollWidth<=el.clientWidth));
      assert.deepEqual(errors,[]);
      console.log(width,"OK");
      await page.close();
    }
  } finally { await browser.close(); }
})();
