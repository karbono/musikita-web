// Señales de los metadatos de Subsonic. No implican que falte un fichero.
export function inspectCollection(tracks, playlist) {
  const formats = new Map(), seen = new Set(), discs = new Map();
  const repeats = [], low = [], gaps = [];
  for (const song of tracks) {
    const ext = String(song.suffix || "").toLowerCase();
    const format = /^[a-z0-9]{1,10}$/.test(ext) ? ext.toUpperCase() : "Sin formato";
    formats.set(format, (formats.get(format) || 0) + 1);
    if (song.id && seen.has(song.id)) repeats.push(song.title);
    seen.add(song.id);
    const rate = Number(song.bitRate);
    if (["mp3","ogg","aac","opus","m4a","wma"].includes(ext) && rate > 0 && rate < 128) {
      low.push(String(song.title) + " · " + rate + " kbps");
    }
    const number = Number(song.track), disc = Number(song.discNumber || 1);
    if (!playlist && Number.isInteger(number) && number > 0 && number <= 999 && Number.isInteger(disc) && disc > 0) {
      if (!discs.has(disc)) discs.set(disc,new Set());
      discs.get(disc).add(number);
    }
  }
  for (const [disc, numbers] of discs) {
    const sorted = [...numbers].sort((a,b)=>a-b);
    for (let i=1; i<sorted.length; i++) {
      const first = sorted[i-1]+1, last = sorted[i]-1;
      if (first <= last) gaps.push("Disco " + disc + " · " + (first === last ? first : first + "–" + last));
    }
  }
  return { formats:[...formats], repeats, low, gaps };
}

export function recapPages(data, genreName) {
  return [
    ["En números", [[data.plays, "reproducciones"], [data.distinct, "artistas"], [data.minutes, "minutos estimados"]]],
    ["Tus artistas", data.artists.map(([name,n])=>[name,n])],
    ["Tus canciones", data.tracks.map(([artist,title,n])=>[title+" · "+artist,n])],
    ["Tus géneros", data.genres.map(([g,n])=>[genreName(g),n])],
  ].filter(([,rows])=>rows.length).map(([title,rows])=>[title,rows.slice(0,3)]);
}

export function newTracks(previous, current) {
  const key = t => JSON.stringify([t.artista,t.titulo]).normalize("NFC").toLowerCase();
  const known = new Set(previous.map(key));
  return current.filter(t=>{
    if (known.has(key(t))) return false;
    known.add(key(t));
    return true;
  });
}
