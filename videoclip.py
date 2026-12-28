"""Videoclips para «Ahora suena»: busca el vídeo oficial de un tema y calcula su desfase.

Los videoclips suelen tener intro (escenas habladas, silencio, otra canción) o finales
añadidos, así que el vídeo no puede arrancar a la vez que el audio de Navidrome. Se
descarga el audio del videoclip en baja calidad, se compara su envolvente de energía con
la del fichero de la biblioteca y se busca el desfase (segundos de vídeo - segundos de
tema). Ese desfase se comprueba en otros tres puntos del tema: si en alguno no cuadra (el
vídeo tiene cortes o es otra versión), no se sincroniza.

Estados que devuelve `estado_de()`:
  pendiente    se está calculando (o en cola)
  ok           hay vídeo y desfase verificado
  no_coincide  es el mismo tema pero con cortes/otra mezcla: solo se puede ver con su sonido
  sin_video    no hay videoclip oficial o el encontrado es otra canción
  error        fallo temporal (YouTube, red); se reintenta pasado un rato
"""
import array
import concurrent.futures
import contextlib
import json
import math
import os
import re
import subprocess
import tempfile
import threading
import time
import unicodedata
from pathlib import Path

HZ = 20                    # muestras de envolvente por segundo
SEG = 25                   # segundos del trozo con el que se busca el desfase
INICIO = 10                # ese trozo: segundos 10-35 del tema (evita silencios iniciales)
MAX_INTRO = 150            # intro máxima que se busca en el vídeo
CANDIDATOS = 3             # picos de correlación que se prueban (estribillos repetidos engañan)
SEPARACION = 2             # segundos mínimos entre picos candidatos
VENTANA = 10               # verificación: ventanas de 10 s del tema...
PASO = 5                   # ...cada 5 s, a lo largo de todo lo que cubre el vídeo
TOLERANCIA = 4             # margen (s) de búsqueda alrededor del desfase en cada ventana
UMBRAL_MISMO = 0.6         # correlación mínima del primer trozo para considerar que es el mismo tema
UMBRAL_OTRO = 0.35         # por debajo: es otra canción
UMBRAL_CHECK = 0.5         # correlación mínima de cada ventana en el desfase esperado
UMBRAL_DEBIL = 0.4         # mínima si además el mejor pico es justo el esperado (fundidos, poca señal)
AMBIGUO = 0.1              # el esperado puede quedar a esto del mejor pico (ritmos repetidos)
DERIVA_MAX = 0.25          # segundos de deriva admitidos en cada ventana
PLANA = 0.05               # ventana del tema casi sin variación (silencio, nota tenida): no cuenta
MIN_BUENAS = 0.6           # fracción mínima de ventanas que cuadran (el resto: diálogos, efectos)
OTRA_CANCION = 0.3         # si cuadra menos de esto, el vídeo es otra canción con algún trozo igual
BLOQUE = 3                 # ventanas seguidas con otro desfase fiable y constante = bloque movido
AMPLIO = 30                # margen (s) para buscar dónde fue a parar un trozo que no cuadra
PICO_FIABLE = 0.7          # correlación de ese otro pico para fiarse de él
RECUPERA = 2               # ventanas buenas seguidas que demuestran que el vídeo vuelve a cuadrar
AFINA = 5                  # ventana corta (s) para situar con precisión dónde deja de cuadrar
FALTA_MAX = 5              # segundos finales del tema que el vídeo puede no cubrir
FINAL_DISTINTO = 0.25      # si solo falla el último 25 % (outro distinta), se sincroniza hasta ahí
REINTENTO = {"sin_video": 14 * 86400, "error": 300, "no_coincide": 30 * 86400}
VERSION = 2                # sube si cambia el algoritmo (invalida la caché)


# ---------- señal ----------

def envolvente(pcm):
    """Log-energía a HZ muestras/s de PCM s16 mono 8 kHz, sin la tendencia lenta (media de 2 s)."""
    n = 8000 // HZ
    env = []
    for i in range(0, len(pcm) - n + 1, n):
        s = 0
        for x in pcm[i:i + n]:
            s += x * x
        env.append(math.log10(s / n + 1.0))
    w = 2 * HZ
    pre = [0.0]
    for x in env:
        pre.append(pre[-1] + x)
    out = []
    for i in range(len(env)):
        lo, hi = max(0, i - w // 2), min(len(env), i + w // 2)
        out.append(env[i] - (pre[hi] - pre[lo]) / (hi - lo))
    return out


def correlaciones(ref, obj, lags):
    """Pearson de `ref` contra obj[lag:lag+len(ref)] para cada lag válido."""
    n = len(ref)
    if n == 0:
        return {}
    mr = sum(ref) / n
    r = [x - mr for x in ref]
    sr = math.sqrt(sum(x * x for x in r)) or 1e-9
    res = {}
    for lag in lags:
        if lag < 0 or lag + n > len(obj):
            continue
        seg = obj[lag:lag + n]
        mo = sum(seg) / n
        c = so = 0.0
        for a, b in zip(r, seg):
            d = b - mo
            c += a * d
            so += d * d
        res[lag] = c / (sr * (math.sqrt(so) or 1e-9))
    return res


def _desviacion(xs):
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / len(xs))


def _picos(r, n, sep):
    """Los n lags de mayor correlación separados al menos `sep` muestras."""
    out = []
    for lag in sorted(r, key=r.get, reverse=True):
        if all(abs(lag - o) >= sep for o in out):
            out.append(lag)
            if len(out) >= n:
                break
    return out


def _comparar(trozo, video, esperado, tol):
    """Busca `trozo` en el vídeo alrededor de `esperado` (± tol muestras, solo lags que caben).
    Devuelve (corr en el desfase esperado, deriva del mejor pico en s, corr del mejor pico,
    buena) o None si no hay solape."""
    rr = correlaciones(trozo, video, range(max(0, esperado - tol), min(esperado + tol, len(video) - len(trozo)) + 1))
    if not rr:
        return None
    b = max(rr, key=rr.get)
    deriva = (b - esperado) / HZ
    cerca = max((c for g, c in rr.items() if abs(g - esperado) <= DERIVA_MAX * HZ), default=-1)
    buena = ((cerca >= UMBRAL_CHECK and cerca >= rr[b] - AMBIGUO)          # ritmo repetido: casi empate
             or (cerca >= UMBRAL_DEBIL and abs(deriva) <= DERIVA_MAX))     # fundido: poca señal pero en su sitio
    return cerca, deriva, rr[b], buena


def _afinar_hasta(tema, video, lag, desde, fin):
    """Primer segundo, desde `desde`, en que una ventana corta deja de cuadrar en el desfase
    esperado. Si todas cuadran, lo que no cuadraba es solo el último trozo: hasta el final
    de la última ventana corta."""
    win, paso = AFINA * HZ, HZ
    t = round(desde * HZ)
    ultima = None
    while t + win <= fin:
        trozo = tema[t:t + win]
        if _desviacion(trozo) >= PLANA:
            c = _comparar(trozo, video, t + lag, TOLERANCIA * HZ)
            if c is None or not c[3]:
                return t / HZ
        ultima = t
        t += paso
    return (ultima + win) / HZ if ultima is not None else desde


def _bloque_desplazado(ventanas, utiles, buena):
    """Inicio (s) de la primera racha de ≥ BLOQUE ventanas malas seguidas con pico fiable
    (≥ PICO_FIABLE) y la misma deriva (± 0,3 s), o None."""
    racha = []
    for i in utiles + [None]:
        w = ventanas[i] if i is not None else None
        fiable = (w is not None and not buena[i] and w[4] >= PICO_FIABLE and abs(w[2]) > DERIVA_MAX)
        if fiable and (not racha or abs(w[2] - ventanas[racha[0]][2]) <= 0.3):
            racha.append(i)
            continue
        if len(racha) >= BLOQUE:
            return ventanas[racha[0]][0]
        racha = [i] if fiable else []
    return None


def verificar(tema, video, lag):
    """Recorre el tema en ventanas y mira si cada una está en vídeo[t + lag] (± deriva).
    Devuelve (estado, hasta_s, motivo, ventanas[[t, corr, deriva, buena] | [t, None, None]])."""
    win, paso, tol = VENTANA * HZ, PASO * HZ, TOLERANCIA * HZ
    fin = min(len(tema), len(video) - lag)          # hasta dónde del tema llega el vídeo
    # vídeo que acaba antes (fundido final recortado): se sincroniza hasta donde llega
    corto = fin / HZ if fin < len(tema) - FALTA_MAX * HZ else None
    if corto is not None and corto < (1 - FINAL_DISTINTO) * len(tema) / HZ:
        return "no_coincide", None, "video mas corto", []
    ventanas = []
    inicios = list(range(max(0, -lag + tol), fin - win - tol + 1, paso))
    if fin - win > (inicios[-1] if inicios else -1):
        inicios.append(fin - win)               # última ventana pegada al final que cubre el vídeo
    for p in inicios:
        trozo = tema[p:p + win]
        if _desviacion(trozo) < PLANA:
            ventanas.append([p / HZ, None, None])
            continue
        # solo lags que caben en el vídeo (cerca del final, el margen se recorta por arriba)
        c = _comparar(trozo, video, p + lag, tol)
        if c is None:
            ventanas.append([p / HZ, None, None])
            continue
        cerca, deriva, pico, buena = c
        if not buena:
            # ¿bloque movido más allá de la tolerancia? se busca su pico en un margen amplio
            ancho = _comparar(trozo, video, p + lag, AMPLIO * HZ)
            if ancho and ancho[2] > pico:
                deriva, pico = ancho[1], ancho[2]
        ventanas.append([p / HZ, round(cerca, 3), round(deriva, 2), buena, round(pico, 3)])
    utiles = [i for i, w in enumerate(ventanas) if w[1] is not None]
    if len(utiles) < 3:
        return "no_coincide", None, "pocas ventanas comparables", ventanas
    buena = {i: ventanas[i][3] for i in utiles}
    # Un corte o un tramo cambiado desplaza todo lo que viene detrás: desde ahí ya no vuelven
    # RECUPERA ventanas buenas seguidas. Un diálogo o efecto encima de la música, en cambio,
    # falla unas ventanas y luego el vídeo vuelve a cuadrar con el mismo desfase: aunque dure,
    # el vídeo va a tiempo (si no fuera así no recuperaría el desfase), así que se acepta.
    corte = None          # índice (en utiles) donde empieza lo que ya no se recupera
    seguidas = 0
    for k in range(len(utiles) - 1, -1, -1):
        if buena[utiles[k]]:
            seguidas += 1
            if seguidas >= RECUPERA:
                break
        else:
            seguidas = 0
            corte = k
    if corte is not None and seguidas < RECUPERA:
        corte = 0                               # nunca llega a cuadrar
    hasta = None
    if corte is not None:
        # cualquier fallo sin recuperación al final cuenta (mejor carátula que vídeo desfasado);
        # se afina con ventanas cortas para no perder los segundos buenos de esa ventana
        hasta = _afinar_hasta(tema, video, lag, ventanas[utiles[corte]][0], fin)
        if hasta >= fin / HZ - 1:
            hasta = None                        # al afinar, cuadra hasta el final
    # Un bloque montado distinto (repetido, movido) sí da un pico fiable, pero en otro desfase
    # y el mismo en varias ventanas seguidas: eso no es un efecto encima, es un corte.
    desplazado = _bloque_desplazado(ventanas, utiles, buena)
    if desplazado is not None and (hasta is None or desplazado < hasta):
        hasta = desplazado
    previas = [i for i in utiles if hasta is None or ventanas[i][0] < hasta]
    if sum(1 for i in utiles if buena[i]) < OTRA_CANCION * len(utiles):
        return "sin_video", None, "otra cancion", ventanas      # solo comparten un trozo
    if not previas or sum(1 for i in previas if buena[i]) < MIN_BUENAS * len(previas):
        return "no_coincide", None, "muchas ventanas no cuadran", ventanas
    if hasta is None and corto is not None:
        return "ok", round(corto - 0.5, 1), "video mas corto", ventanas
    if hasta is None:
        return "ok", None, None, ventanas
    if hasta >= (1 - FINAL_DISTINTO) * len(tema) / HZ:
        return "ok", round(hasta, 1), "final distinto", ventanas
    return "no_coincide", None, f"no cuadra desde {int(hasta)} s", ventanas


def _preferencia(r):
    """Orden entre candidatos: ok (cuanto más tarde acabe, mejor) > no_coincide > sin_video."""
    return ({"ok": 2, "no_coincide": 1}.get(r["estado"], 0), r.get("hasta") or 0)


def alinear(tema, video):
    """Compara envolventes. Devuelve dict con estado ('ok' | 'no_coincide' | 'sin_video'),
    desfase (s, vídeo - tema), `hasta` (s del tema a partir de los que el vídeo ya no cuadra,
    si el final es distinto) y datos para depurar."""
    seg, p1 = SEG * HZ, INICIO * HZ
    if len(tema) < p1 + seg + 5 * HZ or len(video) < seg:
        return {"estado": "sin_video", "motivo": "demasiado corto"}
    r1 = correlaciones(tema[p1:p1 + seg], video,
                       range(0, min(len(video) - seg, p1 + MAX_INTRO * HZ) + 1))
    if not r1:
        return {"estado": "sin_video", "motivo": "sin solape"}
    picos = _picos(r1, CANDIDATOS, SEPARACION * HZ)
    corr = r1[picos[0]]
    if corr < UMBRAL_OTRO:
        return {"desfase": round((picos[0] - p1) / HZ, 2), "corr": round(corr, 3),
                "estado": "sin_video", "motivo": "otra cancion"}
    mejor = None
    for pico in picos:
        if r1[pico] < UMBRAL_OTRO:
            continue
        lag = pico - p1
        estado, hasta, motivo, ventanas = verificar(tema, video, lag)
        r = {"desfase": round(lag / HZ, 2), "corr": round(r1[pico], 3), "estado": estado,
             "checks": [w[:3] for w in ventanas if w[1] is not None and not w[3]][:10],
             "ventanas": len(ventanas)}
        if motivo:
            r["motivo"] = motivo
        if hasta is not None:
            r["hasta"] = hasta
        if estado == "ok" and hasta is None:
            return r
        if mejor is None or _preferencia(r) > _preferencia(mejor):
            mejor = r
    if mejor["estado"] != "ok" and corr < UMBRAL_MISMO:
        mejor["motivo"] = "parecido pero dudoso"
    return mejor


def pcm_de(ruta, timeout=180):
    p = subprocess.run(["ffmpeg", "-v", "error", "-i", str(ruta), "-ac", "1", "-ar", "8000",
                        "-f", "s16le", "-"], capture_output=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or b"").decode(errors="replace").strip()[-200:] or "ffmpeg fallo")
    return array.array("h", p.stdout)


# ---------- búsqueda ----------

def _norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", s)
    s = re.sub(r"\b(feat|ft|prod|video oficial|official video|videoclip|official music video)\b.*", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


_NO_OFICIAL_RE = re.compile(
    r"\b(letra|lyrics?|karaoke|cover|remix|nightcore|slowed|reverb|8d|subtitul\w*"
    r"|audio|visuali[sz]er|full album|sped up|instrumental|reaction|tutorial)\b"
)


def candidatos(yt, artista, titulo, limite=2):
    """Vídeos oficiales (OMV) cuyo título contiene el del tema y que son del artista.
    Si no hay bastantes OMV, admite subidas UGC (p. ej. Gallery Sessions, Tiny Desk, COLORS)
    que encajen en título y artista y no parezcan letra/karaoke/cover/remix; `alinear()` verifica
    igualmente el audio entero antes de dar el visto bueno."""
    # Navidrome junta varios artistas con " • " (también vale ",", "&", "feat.", " x ")
    principal = re.split(r",|&|•|;| feat\.? | ft\.? | x ", artista or "", maxsplit=1, flags=re.I)[0].strip()
    t, a = _norm(titulo), _norm(principal)
    if not t:
        return []
    t_raw = unicodedata.normalize("NFKD", str(titulo or "")).encode("ascii", "ignore").decode().lower()
    excluidas = set(_NO_OFICIAL_RE.findall(t_raw))
    res = yt.search(f"{principal} {titulo}", filter="videos", limit=8) or []
    omv, ugc, vistos = [], [], set()
    for v in res:
        tipo = v.get("videoType")
        vid = v.get("videoId")
        if tipo not in ("MUSIC_VIDEO_TYPE_OMV", "MUSIC_VIDEO_TYPE_UGC") or not vid or vid in vistos:
            continue
        vt = _norm(v.get("title"))
        if not vt:              # título no latino o vacío: "" in t siempre sería True
            continue
        artistas = " ".join(_norm(x.get("name")) for x in v.get("artists") or [])
        if t not in vt and vt not in t:
            continue
        if a and a not in artistas and a not in vt:
            continue
        if tipo == "MUSIC_VIDEO_TYPE_UGC":
            if not a:
                continue
            vt_raw = unicodedata.normalize("NFKD", str(v.get("title") or "")).encode("ascii", "ignore").decode().lower()
            if any(w not in excluidas for w in _NO_OFICIAL_RE.findall(vt_raw)):
                continue
            ugc.append(vid)
        else:
            omv.append(vid)
        vistos.add(vid)
    return (omv + ugc)[:limite]


def bajar_audio(ytdlp, vid, carpeta):
    """Baja el audio de un vídeo de YouTube a `carpeta` y devuelve la ruta."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", vid):
        raise ValueError("id no valido")
    # YouTube da algún 403 suelto: se reintenta una vez con otro formato y la URL normal
    intentos = (("bestaudio[ext=m4a]/bestaudio", "music.youtube.com"),
                ("bestaudio/best", "www.youtube.com"))
    error = "yt-dlp no bajo nada"
    for formato, host in intentos:
        p = subprocess.run([ytdlp, "-f", formato, "--no-playlist", "--no-warnings",
                            "-o", os.path.join(carpeta, "v.%(ext)s"),
                            f"https://{host}/watch?v={vid}"],
                           capture_output=True, text=True, timeout=180)
        fs = [f for f in os.listdir(carpeta) if f.startswith("v.") and not f.endswith(".part")]
        if p.returncode == 0 and fs:
            return os.path.join(carpeta, fs[0])
        error = (p.stderr or error).strip()[-200:]
        for f in os.listdir(carpeta):
            os.remove(os.path.join(carpeta, f))
        time.sleep(2)
    raise RuntimeError(error)


# ---------- caché y trabajador ----------

@contextlib.contextmanager
def bloqueo_cache(ruta):
    """Candado de fichero entre procesos (la web y `ytm-import atv`) para leer-modificar-escribir la cache."""
    import fcntl
    f = open(str(ruta) + ".lock", "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield
    finally:
        f.close()


class Videoclips:
    def __init__(self, ruta_cache, ytdlp, cliente_yt, info_tema, preparar=None, bajar=None):
        """info_tema(id) -> (ruta_fichero, artista, titulo) o None. bajar(video, carpeta) -> ruta
        del audio: vía rápida opcional; si falla se usa yt-dlp."""
        self.ruta = Path(ruta_cache)
        self.ytdlp = ytdlp
        self.cliente_yt = cliente_yt
        self.preparar = preparar
        self.bajar = bajar
        self.info_tema = info_tema
        self.lock = threading.Lock()
        self.cola = []
        self.en_curso = None
        self.hilo = None
        self.datos, self._sig = self._leer_firmado()

    def _firma(self):
        try:
            st = self.ruta.stat()
            return (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def _sincronizar(self):
        """Si otro proceso (ytm-import atv, al cambiar un fichero por la pista del disco) ha
        reescrito la caché, se vuelve a leer: el desfase guardado era el del fichero anterior."""
        if self._firma() != self._sig:
            self.datos, self._sig = self._leer_firmado()

    def _leer_firmado(self, estricto=False):
        """(datos, firma) del MISMO descriptor abierto: si otro proceso reemplaza el fichero justo
        despues, la firma vieja no coincide y se vuelve a leer. Con `estricto` un fallo de lectura
        (distinto de que no exista) se propaga: quien va a escribir no debe partir de la copia en memoria."""
        try:
            with open(self.ruta, "rb") as f:
                st = os.fstat(f.fileno())
                firma = (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size)
                try:
                    d = json.loads(f.read().decode("utf-8"))
                except ValueError:
                    d = {}
            return (d if isinstance(d, dict) else {}), firma
        except FileNotFoundError:
            return {}, None
        except OSError:                      # ilegible ahora: se conserva lo que ya habia en memoria
            if estricto:
                raise
            return getattr(self, "datos", {}), getattr(self, "_sig", None)

    def _leer(self):
        try:
            d = json.loads(self.ruta.read_text())
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _guardar(self):
        tmp = self.ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.datos, ensure_ascii=False))
        os.replace(tmp, self.ruta)
        self._sig = self._firma()

    def estado_de(self, tema_id):
        """Estado público del tema; encola el cálculo si hace falta."""
        with self.lock:
            self._sincronizar()
            e = self.datos.get(tema_id)
            vigente = (e and e.get("v") == VERSION and
                       (e["estado"] == "ok" or time.time() - e.get("cuando", 0) < REINTENTO.get(e["estado"], 3600)))
            if vigente:
                return {k: e[k] for k in ("estado", "video", "desfase", "hasta") if k in e}
            if tema_id != self.en_curso and tema_id not in self.cola:
                if len(self.cola) >= 50:
                    self.cola.pop(0)
                self.cola.append(tema_id)
            if self.hilo is None:
                self.hilo = threading.Thread(target=self._trabajar, daemon=True, name="videoclips")
                self.hilo.start()
            return {"estado": "pendiente"}

    def conocido(self, video_id):
        """True si ese vídeo salió de un cálculo (solo esos se sirven por /api/ver)."""
        with self.lock:
            self._sincronizar()
            return any(e.get("video") == video_id for e in self.datos.values())

    def _trabajar(self):
        try:
            self._bucle()
        finally:
            # pase lo que pase, que el siguiente estado_de pueda arrancar otro hilo
            with self.lock:
                if self.hilo is threading.current_thread():
                    self.hilo = None
                    self.en_curso = None

    def _bucle(self):
        while True:
            with self.lock:
                if not self.cola:
                    self.en_curso = None
                    self.hilo = None            # dentro del lock: estado_de arrancará otro si hace falta
                    return
                tema_id = self.cola.pop()       # el último pedido primero: es el que suena
                self.en_curso = tema_id
            ident = self._ident(tema_id)
            try:
                r = self.calcular(tema_id)
            except Exception as exc:            # red, YouTube, ffmpeg: se reintenta más tarde
                r = {"estado": "error", "motivo": str(exc)[:200]}
            r.update(v=VERSION, cuando=time.time())
            with self.lock:
                try:
                    with bloqueo_cache(self.ruta):
                        # relectura bajo el candado de fichero: no pisa lo que `ytm-import atv` haya cambiado
                        self.datos, self._sig = self._leer_firmado(estricto=True)
                        if self._ident(tema_id) != ident:
                            # el fichero cambio mientras se calculaba: ese resultado es del audio anterior
                            if tema_id not in self.cola:
                                self.cola.append(tema_id)
                            continue
                        self.datos[tema_id] = r
                        if len(self.datos) > 5000:
                            for k in sorted(self.datos, key=lambda k: self.datos[k].get("cuando", 0))[:500]:
                                self.datos.pop(k, None)
                        self._guardar()
                except OSError:
                    # sin candado, sin lectura fiable o sin disco: no se escribe nada; el resultado solo
                    # se queda en memoria si el fichero sigue siendo el mismo que se calculo
                    if self._ident(tema_id) != ident:
                        if tema_id not in self.cola:
                            self.cola.append(tema_id)
                    else:
                        self.datos[tema_id] = r

    def _ident(self, tema_id):
        """(tamano, mtime) del fichero del tema, para saber si cambio mientras se calculaba."""
        try:
            st = os.stat(self.info_tema(tema_id)[0])
            return (st.st_size, st.st_mtime_ns, st.st_ino)
        except Exception:
            return None

    def _calcular_yt(self, vid):
        """Tema que suena directo de YouTube (id "yt:<videoId>", sin fichero en la biblioteca)."""
        yt = self.cliente_yt()
        d = (yt.get_song(vid) or {}).get("videoDetails") or {}
        if d.get("videoId") != vid:
            raise RuntimeError("YouTube no da la ficha del video")
        # Un videoclip o una subida normal: lo que suena es el audio de ese mismo vídeo, va a tiempo
        # por definición. La pista del disco (ATV) solo trae la carátula fija: se busca el oficial.
        if d.get("musicVideoType") != "MUSIC_VIDEO_TYPE_ATV":
            return {"estado": "ok", "video": vid, "desfase": 0.0}
        cands = candidatos(yt, d.get("author"), d.get("title"))
        if not cands:
            return {"estado": "sin_video", "motivo": "sin videoclip oficial"}
        self._anticipar("yt:" + vid, cands[0])
        with tempfile.TemporaryDirectory(prefix="videoclip-") as carpeta:
            env_tema = envolvente(pcm_de(self._bajar_audio(vid, carpeta)))
        return self._comparar(env_tema, cands)

    def calcular(self, tema_id):
        if tema_id.startswith("yt:"):
            return self._calcular_yt(tema_id[3:])
        info = self.info_tema(tema_id)
        if not info:
            return {"estado": "sin_video", "motivo": "tema desconocido"}
        ruta, artista, titulo = info
        cands = candidatos(self.cliente_yt(), artista, titulo)
        if not cands:
            return {"estado": "sin_video", "motivo": "sin videoclip oficial"}
        self._anticipar(tema_id, cands[0])
        # el fichero propio se analiza mientras YouTube responde
        with concurrent.futures.ThreadPoolExecutor(1) as aparte:
            tema = aparte.submit(lambda: envolvente(pcm_de(ruta)))
            return self._comparar(tema.result, cands)

    def _anticipar(self, tema_id, vid):
        # Solo anota qué formato se pedirá. /api/ver sigue exigiendo la comparación terminada.
        if self.preparar and re.fullmatch(r"[a-zA-Z0-9_-]{11}", vid):
            try:
                self.preparar(tema_id, vid)
            except Exception:
                pass  # el camino normal resuelve al terminar

    def _comparar(self, env_tema, cands):
        """El primer candidato que cuadra con el tema; si ninguno, el motivo. `env_tema` puede
        ser una función que espera a que la envolvente esté calculada."""
        mejor = None
        evaluados = 0
        ultimo_error = None
        for vid in cands:
            # un candidato que falla (403, restringido por edad...) no impide probar el siguiente
            try:
                with tempfile.TemporaryDirectory(prefix="videoclip-") as d:
                    env_video = envolvente(pcm_de(self._bajar_audio(vid, d)))
            except Exception as exc:
                ultimo_error = exc
                continue
            evaluados += 1
            r = alinear(env_tema() if callable(env_tema) else env_tema, env_video)
            r["video"] = vid
            if r["estado"] == "ok":
                return r
            if r["estado"] == "no_coincide" and mejor is None:
                mejor = r
        if mejor:
            return mejor
        if not evaluados and ultimo_error:
            raise ultimo_error          # nada se pudo comparar: "error" y se reintenta luego
        return {"estado": "sin_video", "motivo": "el videoclip encontrado es otra cancion"}

    def _bajar_audio(self, vid, carpeta):
        if self.bajar and re.fullmatch(r"[a-zA-Z0-9_-]{11}", vid):
            try:
                return self.bajar(vid, carpeta)
            except Exception:
                for f in os.listdir(carpeta):      # restos a medias
                    os.remove(os.path.join(carpeta, f))
        return bajar_audio(self.ytdlp, vid, carpeta)
