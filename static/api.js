// Cliente Subsonic (/rest/*) + Musiquita API (/api/*)

const AUTH_KEY = "musiquita_auth";

// MD5 compacto (RFC 1321) para auth Subsonic t=md5(password+salt)
function md5(str) {
  const bytes = new TextEncoder().encode(str);
  const len = bytes.length;
  const words = [];
  for (let i = 0; i < len; i++) {
    words[i >> 2] = (words[i >> 2] || 0) | (bytes[i] << ((i % 4) * 8));
  }
  words[len >> 2] = (words[len >> 2] || 0) | (0x80 << ((len % 4) * 8));
  const total = (((len + 8) >> 6) + 1) * 16;
  while (words.length < total) words.push(0);
  words[total - 2] = (len * 8) >>> 0;
  words[total - 1] = Math.floor((len * 8) / 0x100000000);

  const S = [
    7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22,
    5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20,
    4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23,
    6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21,
  ];
  const K = Array.from({ length: 64 }, (_, i) => Math.floor(Math.abs(Math.sin(i + 1)) * 0x100000000) >>> 0);
  let [a0, b0, c0, d0] = [0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476];

  for (let i = 0; i < total; i += 16) {
    let [A, B, C, D] = [a0, b0, c0, d0];
    for (let j = 0; j < 64; j++) {
      let F, g;
      if (j < 16) { F = (B & C) | (~B & D); g = j; }
      else if (j < 32) { F = (D & B) | (~D & C); g = (5 * j + 1) % 16; }
      else if (j < 48) { F = B ^ C ^ D; g = (3 * j + 5) % 16; }
      else { F = C ^ (B | ~D); g = (7 * j) % 16; }
      const tmp = D;
      D = C;
      C = B;
      const sum = (A + F + K[j] + (words[i + g] | 0)) >>> 0;
      const rot = (sum << S[j]) | (sum >>> (32 - S[j]));
      B = (B + rot) >>> 0;
      A = tmp;
    }
    a0 = (a0 + A) >>> 0;
    b0 = (b0 + B) >>> 0;
    c0 = (c0 + C) >>> 0;
    d0 = (d0 + D) >>> 0;
  }
  return [a0, b0, c0, d0]
    .map((n) => [0, 8, 16, 24].map((s) => ((n >>> s) & 0xff).toString(16).padStart(2, "0")).join(""))
    .join("");
}

let account = null;

export function getAuth() { return account; }

export async function webFetch(path, opts = {}) {
  const headers = new Headers(opts.headers);
  headers.set("X-MusiKita", "web");
  const res = await fetch(path, { ...opts, headers, mode: "same-origin", credentials: "same-origin" });
  if (account && res.status === 401 && res.headers.get("X-MusiKita-Session") === "expired") {
    account = null;
    location.reload();
    throw new Error("Sesión caducada");
  }
  return res;
}

export async function setAuth(user, pass) {
  if (!isSecureContext) {
    throw new Error("Para iniciar sesión usa HTTPS o localhost.");
  }
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  const salt = Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
  const res = await webFetch("/sesion", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ u: user, t: md5(pass + salt), s: salt }),
  });
  if (!res.ok) {
    const error = new Error(res.status === 401 ? "Usuario o contraseña incorrectos" :
      res.status === 429 ? "Demasiados intentos. Espera un minuto y vuelve a entrar." :
      res.status === 400 ? "Usuario de 1 a 64 caracteres. Usa letras, números o . @ + - _ sin espacios." :
      "No se pudo iniciar sesión. Inténtalo de nuevo.");
    error.status = res.status;
    throw error;
  }
  account = await res.json();
  return account;
}

// También se ejecuta al entrar por una invitación, sin iniciar sesión.
export function takeLegacyAccount() {
  let legacy;
  try {
    const raw = localStorage.getItem(AUTH_KEY);
    localStorage.removeItem(AUTH_KEY);
    legacy = JSON.parse(raw || "null");
  } catch { /* almacenamiento no disponible */ }
  if (typeof legacy?.user === "string" && legacy.user.trim()) {
    // Migrar sin conexión y sin dejar la contraseña antigua en el dispositivo.
    for (const key of ["musiquita_web_queue", "musiquita_yt_hist"]) {
      try {
        const previous = localStorage.getItem(key);
        const target = key + ":" + legacy.user.trim().toLowerCase();
        const current = localStorage.getItem(target);
        if (!previous) continue;
        if (!current) localStorage.setItem(target, previous);
        else if (current !== previous && key === "musiquita_yt_hist") {
          const queries = [...JSON.parse(current), ...JSON.parse(previous)].filter(q => typeof q === "string");
          localStorage.setItem(target, JSON.stringify([...new Set(queries)].slice(0,10)));
        } else if (current !== previous) {
          // Si se volvió a v33, conserva la cola activa y lleva la anterior al historial.
          localStorage.setItem(target + ":v33", previous);
        }
        localStorage.removeItem(key);
      } catch { /* sin espacio */ }
    }
  }
  return legacy;
}

export async function restoreAuth() {
  const legacy = takeLegacyAccount();
  if (!isSecureContext) return null;
  const res = await webFetch("/sesion");
  if (!res.ok) throw new Error("No se pudo comprobar la sesión");
  const saved = await res.json();
  if (saved.user) account = saved;
  else if (legacy?.user && legacy.pass) {
    try { await setAuth(legacy.user, legacy.pass); }
    catch (error) { if (![400,401].includes(error.status)) throw error; }
  }
  return account;
}

export function userKey(key) {
  if (!account) throw new Error("Inicia sesión");
  return `${key}:${account.user.toLowerCase()}`;
}

export async function clearAuth() {
  const res = await webFetch("/sesion?mk=" + encodeURIComponent(account.view), { method: "DELETE" });
  if (!res.ok) throw new Error("No se pudo cerrar la sesión");
  account = null;
}

function subsonicParams(extra = {}) {
  if (!account) throw new Error("Inicia sesión");
  const q = new URLSearchParams({ mk: account.view, v: "1.16.1", c: "MusiquitaWeb", f: "json" });
  for (const [k, v] of Object.entries(extra)) {
    if (v === undefined || v === null) continue;
    if (Array.isArray(v)) v.forEach((item) => q.append(k, String(item)));
    else q.set(k, String(v));
  }
  return q.toString();
}

export function subsonicUrl(endpoint, extra = {}) {
  const name = endpoint.endsWith(".view") ? endpoint : `${endpoint}.view`;
  return `/rest/${name}?${subsonicParams(extra)}`;
}

export async function subsonic(endpoint, extra = {}, signal) {
  const res = await webFetch(subsonicUrl(endpoint, extra), { signal });
  if (!res.ok) throw Object.assign(new Error(`HTTP ${res.status}`), { status: res.status });
  const data = await res.json();
  const root = data["subsonic-response"];
  if (!root || root.status !== "ok") {
    const err = root?.error?.message || "Error Subsonic";
    // 70 = no existe: no tiene sentido reintentarlo
    throw Object.assign(new Error(err), root?.error?.code === 70 ? { status: 404 } : {});
  }
  return root;
}

export function coverUrl(coverId, size = 300) {
  if (!coverId || String(coverId).startsWith("yt:")) return "/static/icon.svg";
  if (String(coverId).startsWith("http")) return coverId;
  try {
    return subsonicUrl("getCoverArt", { id: coverId, size });
  } catch {
    return "/static/icon.svg";
  }
}

export function streamUrl(songId) {
  return subsonicUrl("stream", { id: songId, format: "raw" });
}

export async function apiJson(path, opts = {}) {
  if (path.startsWith("/api/")) path = conAuth(path);
  const res = await webFetch(path, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(data.error || `HTTP ${res.status}`), { status: res.status });
  return data;
}

// Subsonic helpers
export const sub = {
  ping: () => subsonic("ping"),
  albumList: (type = "newest", size = 30, offset = 0, extra = {}) =>
    subsonic("getAlbumList2", { type, size, offset, ...extra }).then((r) => r.albumList2?.album || []),
  album: (id) => subsonic("getAlbum", { id }).then((r) => r.album),
  artists: () =>
    subsonic("getArtists").then((r) =>
      (r.artists?.index || []).flatMap((idx) => idx.artist || [])
    ),
  artist: (id) => subsonic("getArtist", { id }).then((r) => r.artist),
  song: (id) => subsonic("getSong", { id }).then((r) => r.song),
  playlists: () => subsonic("getPlaylists").then((r) => {
    const all = r.playlists?.playlist || [];
    const user = (account?.user || "").trim().toLowerCase();
    return user ? all.filter((p) => !p.owner || String(p.owner).trim().toLowerCase() === user) : all;
  }),
  playlist: (id) => subsonic("getPlaylist", { id }).then((r) => r.playlist),
  createPlaylist: (name, songId = []) => subsonic("createPlaylist", { name, songId }),
  updatePlaylist: (playlistId, extra) => subsonic("updatePlaylist", { playlistId, ...extra }),
  deletePlaylist: (id) => subsonic("deletePlaylist", { id }),
  starred: () => subsonic("getStarred2").then((r) => r.starred2 || {}),
  search: (query, { artistCount = 10, albumCount = 20, songCount = 40, songOffset = 0, signal } = {}) =>
    subsonic("search3", { query, artistCount, albumCount, songCount, songOffset }, signal).then(
      (r) => r.searchResult3 || {}
    ),
  star: (id, kind = "song") =>
    subsonic("star", kind === "album" ? { albumId: id } : kind === "artist" ? { artistId: id } : { id }),
  unstar: (id, kind = "song") =>
    subsonic("unstar", kind === "album" ? { albumId: id } : kind === "artist" ? { artistId: id } : { id }),
  scrobble: (id, submission = true) =>
    subsonic("scrobble", { id, submission: submission ? "true" : "false", time: Date.now() }),
};

// mk separa pestañas y cachés. Sin cookie HttpOnly no concede acceso.
export function conAuth(path) {
  if (!account) throw new Error("Inicia sesión");
  const url = new URL(path, location.origin);
  if (url.origin !== location.origin) throw new Error("Origen no válido");
  url.searchParams.set("mk", account.view);
  return url.pathname + url.search;
}

// Musiquita API (:8088) helpers
export const ytm = {
  resumen: () => apiJson(conAuth("/api/resumen")),
  descubrir: () => apiJson(conAuth("/api/descubrir")),
  novedadesSeguidos: () => apiJson("/api/novedades-seguidos"),
  descartar: (clave, nombre) =>
    apiJson(conAuth("/api/descartar"), { method: "POST", body: JSON.stringify({ clave, nombre }) }),
  buscar: (q, tipo = "", pagina = 0, signal) =>
    apiJson(`/api/buscar?q=${encodeURIComponent(q)}&tipo=${encodeURIComponent(tipo)}&pagina=${pagina}`, { signal }),
  artista: (id) => apiJson(`/api/artista?id=${encodeURIComponent(id)}`),
  artistaPorNombre: (nombre) => apiJson(`/api/artista?nombre=${encodeURIComponent(nombre)}`),
  temas: (album) => apiJson(`/api/temas?album=${encodeURIComponent(album)}`),
  pista: (params) => apiJson(`/api/pista?${new URLSearchParams(params).toString()}`),
  oirUrl: (videoId) => conAuth(`/api/oir/${encodeURIComponent(videoId)}`),
  bajar: (payload) => apiJson("/api/bajar", { method: "POST", body: JSON.stringify(payload) }),
  bajarUrl: (texto) => apiJson("/api/bajar-url", { method: "POST", body: JSON.stringify({ texto }) }),
  cola: () => apiJson("/api/cola"),
  mezcla: (params, signal) => apiJson(`/api/mezcla?${new URLSearchParams(params)}`, { signal }),
  mixup: (n = 40, familia = "") =>
    apiJson(`/api/mixup?n=${n}${familia ? `&familia=${encodeURIComponent(familia)}` : ""}`),
  gustosArtistas: () => apiJson(conAuth("/api/gusto-artista")),
  gustoArtista: (artista, gusto) =>
    apiJson(conAuth("/api/gusto-artista"), { method: "POST", body: JSON.stringify({ artista, gusto }) }),
  gustos: () => apiJson(conAuth("/api/gustos")),
  gusto: (payload) => apiJson(conAuth("/api/gusto"), { method: "POST", body: JSON.stringify(payload) }),
  letra: (params) => apiJson(`/api/letra?${new URLSearchParams(params).toString()}`),
  borrar: (tipo, id) => apiJson("/api/borrar", { method: "POST", body: JSON.stringify({ tipo, id }) }),
  suscripciones: (signal) => apiJson("/api/suscripciones", { signal }),
  retrato: (canal, signal) => apiJson(`/api/visual?canal=${encodeURIComponent(canal)}`, { signal }),
  seguir: (payload) => apiJson("/api/seguir", { method: "POST", body: JSON.stringify(payload) }),
  dejar: (id) => apiJson("/api/dejar", { method: "POST", body: JSON.stringify({ id }) }),
  importarUrl: (url, nombre = "", silencio = false) =>
    apiJson("/api/importar", { method: "POST", body: JSON.stringify({ url, nombre, silencio }) }),
  importarCsv: async (fichero, nombre = "", silencio = false) => {
    const fd = new FormData();
    fd.append("csv", fichero);
    if (nombre) fd.append("nombre", nombre);
    if (silencio) fd.append("silencio", "1");
    const res = await webFetch(conAuth("/api/importar"), { method: "POST", body: fd });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  },
  cuentaYtEstado: () => apiJson(conAuth("/api/cuenta-yt/estado")),
  cuentaYtIniciar: (reemplazar = false) =>
    apiJson(conAuth("/api/cuenta-yt/iniciar"), { method: "POST", body: JSON.stringify({ reemplazar }) }),
  cuentaYtImportar: () => apiJson(conAuth("/api/cuenta-yt/importar"), { method: "POST", body: "{}" }),
  importarEstado: (id) => apiJson(`/api/importar/${encodeURIComponent(id)}`),
  bienvenida: () => apiJson("/api/bienvenida"),
  bienvenidaVista: () => apiJson("/api/bienvenida", { method: "POST", body: "{}" }),
};
