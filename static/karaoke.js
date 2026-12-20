const stamp = (m,s,f="") => (+m*60 + +s)*1000 + Number(f.padEnd(3,"0"));

export function parseLrc(text) {
  const lines = [];
  for (const raw of text.split(/\r?\n/)) {
    const pattern = /\[(\d{1,3}):([0-5]\d)(?:[.:](\d{1,3}))?\]/g;
    const body = raw.replace(pattern,"").trim();
    const stamps = Array.from(raw.matchAll(pattern), ([,m,s,f])=>stamp(m,s,f));
    if (stamps.length > 1500) throw new Error("Demasiadas marcas en la línea");
    const reference = Math.min(...stamps);
    for (const t of stamps) {
      if (lines.length >= 1500 || body.length > 2000) throw new Error("Letra demasiado larga");
      lines.push({t,texto:body,wordShift:t-reference});
    }
  }
  if (!lines.length) throw new Error("Faltan tiempos [mm:ss] en el archivo LRC");
  return lines.sort((a,b)=>a.t-b.t);
}

export function prepareLine(line, shift=0) {
  const raw = String(line.texto || "");
  const voice = raw.match(/^(v1|v2|bg):\s*/i);
  const text = raw.slice(voice?.[0].length || 0);
  const marks = [...text.matchAll(/<(\d{1,3}):([0-5]\d)(?:[.:](\d{1,3}))?>/g)];
  const words = [];
  let start = 0, time = line.t;
  for (const mark of marks) {
    if (mark.index > start) words.push({time, text:text.slice(start,mark.index)});
    start = mark.index + mark[0].length;
    time = Math.max(0,stamp(...mark.slice(1))+shift+(line.wordShift || 0));
  }
  if (start < text.length) words.push({time,text:text.slice(start)});
  return { voice:voice?.[1].toLowerCase() || "", text:words.map(w=>w.text).join(""), words:marks.length ? words : [] };
}

export function renderLine(line, shift, esc) {
  const part = prepareLine(line,shift);
  const html = part.words.length ? part.words.map(w =>
    `<span data-word-ms="${w.time}">${esc(w.text)}</span>`).join("") : esc(part.text || "♪");
  return `<span class="voice-${part.voice}">${html}</span>`;
}

export function paintWords(containers, ms) {
  for (const box of containers) {
    for (const word of box.querySelectorAll(".lyric-line.active [data-word-ms]")) {
      word.classList.toggle("sung", Number(word.dataset.wordMs) <= ms);
    }
  }
}

export function bindTools(box, { source, change, file, toast, hasMetadata }) {
  box.insertAdjacentHTML("afterbegin", `<details class="lyric-tools">
    <summary>Opciones de letra</summary>
    <div>
      <select aria-label="Fuente de la letra" class="input">
        <option value="auto">Automática</option><option value="navidrome">Biblioteca</option>
        <option value="ytmusic">YouTube Music</option><option value="lrclib">LRCLIB</option>
        ${source === "local" ? '<option value="local">Archivo local</option>' : ""}
      </select>
      <label class="btn-sm">Abrir LRC<input type="file" accept=".lrc,text/plain" aria-label="Abrir letra LRC"></label>
      <button class="btn-sm expand">Karaoke</button>
    </div>
    <small>El archivo solo se usa en esta pestaña. Vuelve a Automática para descartarlo.</small>
  </details>`);
  const tools=box.querySelector(".lyric-tools");
  translationTools(box,tools,toast);
  const select=tools.querySelector("select");
  if (!hasMetadata) {
    for (const option of select.options) {
      if (["lrclib","ytmusic"].includes(option.value)) option.disabled=true;
    }
  }
  select.value=source;
  select.onchange=()=>change(select.value);
  tools.querySelector("input").onchange=async e=>{
    const f=e.target.files[0];
    if (!f) return;
    try {
      if (f.size>262144) throw new Error("El LRC supera los 256 KB");
      const lines=parseLrc(await f.text());
      if (tools.isConnected) file(lines);
    } catch (error) { toast(error.message); }
    e.target.value="";
  };
  const button=tools.querySelector(".expand");
  if (!box.requestFullscreen || !document.fullscreenEnabled) button.hidden=true;
  button.onclick=async()=>{
    try {
      if (document.fullscreenElement === box) await document.exitFullscreen();
      else await box.requestFullscreen();
    } catch { toast("No se pudo abrir la pantalla completa"); }
  };
}

// El motor del navegador solo se activa a petición del usuario.
function translationTools(box, tools, toast) {
  if (!globalThis.Translator?.create || !box.querySelector(".lyric-line")) return;
  const container = document.createElement("div");
  container.innerHTML = `<select class="input" aria-label="Idioma original">
    <option value="en">Inglés</option><option value="fr">Francés</option>
    <option value="pt">Portugués</option><option value="it">Italiano</option>
    <option value="de">Alemán</option><option value="ja">Japonés</option>
    <option value="ko">Coreano</option></select>
    <button class="btn-sm">Traducir al español</button>
    <small>El navegador puede descargar un paquete de idioma.</small>`;
  tools.append(container);
  const select = container.querySelector("select");
  const button = container.querySelector("button");
  const title = button.textContent;
  button.onclick = async () => {
    if (box.querySelector(".lyric-translation")) {
      box.querySelectorAll(".lyric-translation").forEach(el=>el.remove());
      button.textContent = title;
      return;
    }
    button.disabled = select.disabled = true;
    button.textContent = "Traduciendo…";
    let translator;
    try {
      translator = await globalThis.Translator.create({sourceLanguage:select.value,targetLanguage:"es"});
      const cache = new Map();
      for (const row of box.querySelectorAll(".lyric-line")) {
        if (!tools.isConnected) break;
        const text = row.textContent.trim();
        if (!text || text === "♪") continue;
        if (!cache.has(text)) cache.set(text,await translator.translate(text));
        if (!tools.isConnected) break;
        const label = document.createElement("small");
        label.className = "lyric-translation";
        label.textContent = cache.get(text);
        row.append(label);
      }
    } catch {
      if (tools.isConnected) toast("No se pudo traducir la letra en este navegador");
    } finally {
      translator?.destroy?.();
      button.disabled = select.disabled = false;
      button.textContent = box.querySelector(".lyric-translation") ? "Ocultar traducción" : title;
    }
  };
}
