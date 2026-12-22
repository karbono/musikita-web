// Desde la raíz del proyecto, con Playwright y Firefox, sin servidor ni credenciales.
const { firefox } = require("playwright");
const assert = require("node:assert/strict");

(async () => {
  const browser = await firefox.launch({executablePath:process.env.FIREFOX_BIN});
  try {
    for (const width of [360,1280]) {
      const page = await browser.newPage({viewport:{width,height:800},serviceWorkers:"block"});
      page.setDefaultTimeout(7000);
      const asked = [], saves = [], errors = [];
      page.on("pageerror",error=>errors.push(error.message));
      await page.route("**/*",route=>{
        const url = new URL(route.request().url());
        const file = url.pathname === "/" ? "index.html" :
          url.pathname.match(/^\/static\/v\d+\/([a-z-]+\.(?:css|js))$/)?.[1];
        if (file) return route.fulfill({path:"static/"+file});
        if (url.pathname === "/api/web/catalogo") return route.fulfill({json:{items:[],total:0,years:[],
          genres:["clasica","electronica","flamenco","otros","pop","rap","rock"],
          genreCounts:{clasica:120,electronica:20,flamenco:91,otros:900,pop:155,rap:723,rock:88}}});
        if (url.pathname === "/api/web/sesion") {
          asked.push(url.searchParams.getAll("genre"));
          return route.fulfill({json:{seconds:600,discovery:1,items:["rap","rock","rap"].map((genre,i)=>
            ({id:"s"+i,title:"Demo "+i,artist:"Artista "+i,duration:200,genre}))}});
        }
        if (url.pathname === "/api/web/playlist/guardar") {
          saves.push(route.request().postDataJSON());
          return route.fulfill({json:{ok:true}});
        }
        return route.fulfill({json:url.pathname === "/sesion" ? {user:"demo",view:"test"} :
          {"subsonic-response":{status:"ok"}}});
      });
      await page.goto("https://test.invalid/");
      await page.waitForFunction(()=>document.documentElement.style.getPropertyValue("--accent"));
      // Preferencia guardada por la versión anterior, con un solo género.
      await page.evaluate(()=>{
        localStorage.setItem("mk-session:demo",JSON.stringify({minutes:"60",genre:"pop",mood:"",discovery:"40"}));
        location.hash="session";
      });
      const chips = page.locator(".genre-picker .chip");
      await chips.first().waitFor();
      const order = await page.locator("[name=genre]").evaluateAll(els=>els.map(e=>e.value));
      assert.deepEqual(order,["rap","pop","clasica","flamenco","rock","electronica","otros"]);
      const checked = () => page.locator("[name=genre]:checked").evaluateAll(els=>els.map(e=>e.value));
      assert.deepEqual(await checked(),["pop"]);
      await page.click("#genre-clear");
      assert.deepEqual(await checked(),[]);
      assert(await page.locator("#genre-clear").isHidden());
      await chips.filter({hasText:"Rock"}).click();
      await page.locator("[name=genre][value=rap]").focus();
      await page.keyboard.press("Space");
      assert.match(await page.textContent("#genre-status"),/^2 géneros/);
      if (process.env.SHOTS) await page.screenshot({path:`${process.env.SHOTS}/form-${width}.png`});
      await page.click("#make-session [type=submit]");
      await page.waitForSelector("#sel-save");
      assert.deepEqual(asked,[["rap","rock"]]);
      assert.equal(await page.textContent(".session-detail"),"Rap 2 · Rock 1");
      if (process.env.SHOTS) await page.screenshot({path:`${process.env.SHOTS}/result-${width}.png`});
      await page.click("#sel-save");
      assert.equal(await page.inputValue("#modal-body input"),"Sesión Rap + Rock");
      await page.click("#modal-body [type=submit]");
      await page.waitForSelector("dialog[open]",{state:"hidden"});
      assert.deepEqual(saves,[{name:"Sesión Rap + Rock",ids:["s0","s1","s2"]}]);
      assert(await page.locator(".main").evaluate(el=>el.scrollWidth<=el.clientWidth));
      // La selección múltiple se recuerda al volver.
      await page.evaluate(()=>{ location.hash="home"; });
      await page.waitForSelector("#home-links");
      await page.evaluate(()=>{ location.hash="session"; });
      await chips.first().waitFor();
      assert.deepEqual(await checked(),["rap","rock"]);
      assert.deepEqual(errors,[]);
      console.log(width,"OK");
      await page.close();
    }
  } finally { await browser.close(); }
})().catch(error=>{ console.error(error); process.exitCode=1; });
