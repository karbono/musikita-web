"""Videoclips ya vistos, guardados en disco para que la próxima vez salgan al momento.

Pensado para una carpeta de red. Por eso:
- la carpeta tiene que existir ya: si el NAS no está montado no se crea otra en el disco local;
- abrir un fichero tiene un tiempo máximo: si el NAS no responde se sigue tirando de YouTube;
- solo se tocan ficheros con el nombre que pone este módulo (<vídeo>.<códec>.<alto>.<ext>).

Al llegar al límite se borran los que llevan más tiempo sin verse.
"""
import concurrent.futures
import os
import queue
import re
import shutil
import threading
import time
from pathlib import Path

NOMBRE = re.compile(r"[A-Za-z0-9_-]{8,64}\.(?:av1vp9|vp9|avc1)\.\d{3,4}\.(?:mp4|webm)")
PARCIAL = ".parcial"
TIPOS = {"mp4": "video/mp4", "webm": "video/webm"}
ESPERA_NAS = 2             # segundos para abrir un fichero antes de darlo por perdido
PAUSA_NAS = 60             # sin volver a probar tras un fallo
MAX_CLIP = 400 * 1024 * 1024
GB = 1024 ** 3


class CacheVideo:
    def __init__(self, carpeta, limite, libre_minimo=50 * GB, retraso=20):
        """`limite` en bytes. `retraso`: segundos antes de descargar, para no quitarle
        velocidad al vídeo que se está empezando a ver."""
        self.carpeta = Path(carpeta) if carpeta else None
        self.limite, self.libre_minimo, self.retraso = limite, libre_minimo, retraso
        self.indice = {}               # nombre -> (bytes, última vez visto)
        self.lock = threading.Lock()
        self.pausa_hasta = 0
        self.tareas = queue.Queue(maxsize=30)
        self.pendientes = set()
        self.lectores = concurrent.futures.ThreadPoolExecutor(4, thread_name_prefix="cache-video")
        if self.carpeta and limite > 0:
            threading.Thread(target=self._trabajar, daemon=True, name="cache-video").start()

    # --- consulta: no toca el disco salvo que el fichero esté en el índice ---

    def _nombre(self, clave):
        codec, alto, video = clave
        with self.lock:
            for ext in TIPOS:
                nombre = f"{video}.{codec}.{alto}.{ext}"
                if nombre in self.indice:
                    return nombre
        return None

    def tiene(self, clave):
        return time.time() >= self.pausa_hasta and self._nombre(clave) is not None

    def abrir(self, clave):
        """(fichero abierto, bytes, tipo) o None."""
        nombre = self._nombre(clave) if self.tiene(clave) else None
        if not nombre:
            return None

        def abrir():
            f = open(self.carpeta / nombre, "rb")
            try:
                f.read(1)
                f.seek(0)
                return f, os.fstat(f.fileno()).st_size
            except OSError:
                f.close()
                raise
        futuro = self.lectores.submit(abrir)
        try:
            f, total = futuro.result(ESPERA_NAS)
        except (OSError, concurrent.futures.TimeoutError) as exc:
            if isinstance(exc, FileNotFoundError):      # lo borraron a mano
                with self.lock:
                    self.indice.pop(nombre, None)
            else:
                self.pausa_hasta = time.time() + PAUSA_NAS
                futuro.add_done_callback(lambda t: t.cancelled() or t.exception() or t.result()[0].close())
            return None
        with self.lock:
            guardado = self.indice.get(nombre)
            if guardado:
                self.indice[nombre] = (guardado[0], time.time())
        if not guardado or guardado[0] != total:        # a medias o cambiado: no es de fiar
            f.close()
            return None
        self._encolar(("visto", nombre))
        return f, total, TIPOS[nombre.rsplit(".", 1)[1]]

    # --- guardado, en un único hilo ---

    def guardar(self, clave, trozos):
        """Encola la descarga. `trozos()` devuelve (tipo, total, iterador de bytes)."""
        if self.carpeta and self.limite > 0 and not self._nombre(clave):
            self._encolar(("bajar", clave, trozos, time.time() + self.retraso))

    def _encolar(self, tarea):
        marca = tarea[:2]
        with self.lock:
            if marca in self.pendientes:
                return
            self.pendientes.add(marca)
        try:
            self.tareas.put_nowait(tarea)
        except queue.Full:
            with self.lock:
                self.pendientes.discard(marca)

    def _trabajar(self):
        self._cargar()
        while True:
            tarea = self.tareas.get()
            try:
                if tarea[0] == "visto":
                    os.utime(self.carpeta / tarea[1])
                else:
                    time.sleep(max(0, tarea[3] - time.time()))
                    self._bajar(tarea[1], tarea[2])
            except Exception as exc:            # YouTube, red o NAS: ya se guardará otra vez
                if tarea[0] == "bajar":
                    print(f"cache-video: {tarea[1][2]} sin guardar: {str(exc)[:160]}", flush=True)
            finally:
                with self.lock:
                    self.pendientes.discard(tarea[:2])

    def _cargar(self):
        try:
            for f in os.scandir(self.carpeta):
                if NOMBRE.fullmatch(f.name) and f.is_file(follow_symlinks=False):
                    st = f.stat()
                    with self.lock:
                        self.indice[f.name] = (st.st_size, st.st_mtime)
                elif f.name.endswith(PARCIAL) and NOMBRE.fullmatch(f.name[:-len(PARCIAL)]):
                    os.remove(f.path)           # descarga cortada por un reinicio
            self._hacer_sitio(0)
        except OSError as exc:
            print(f"cache-video: carpeta no disponible: {exc}", flush=True)

    def _hacer_sitio(self, nuevos):
        while True:
            with self.lock:
                if sum(b for b, _ in self.indice.values()) + nuevos <= self.limite or not self.indice:
                    return
                viejo = min(self.indice, key=lambda n: self.indice[n][1])
                del self.indice[viejo]
            (self.carpeta / viejo).unlink(missing_ok=True)

    def _bajar(self, clave, trozos):
        if self._nombre(clave):
            return
        if not self.carpeta.is_dir():
            raise OSError("la carpeta no existe (¿NAS sin montar?)")
        tipo, total, datos = trozos()
        ext = "webm" if "webm" in (tipo or "") else "mp4"
        codec, alto, video = clave
        nombre = f"{video}.{codec}.{alto}.{ext}"
        if not NOMBRE.fullmatch(nombre):
            raise ValueError("nombre no válido")
        if not 0 < total <= min(MAX_CLIP, self.limite):
            raise ValueError(f"tamaño fuera de límites: {total}")
        if shutil.disk_usage(self.carpeta).free - total < self.libre_minimo:
            raise OSError("poco espacio libre")
        parcial = self.carpeta / (nombre + PARCIAL)
        try:
            escritos = 0
            with open(parcial, "wb") as f:
                for trozo in datos:
                    escritos += f.write(trozo)
            if escritos != total:
                raise OSError(f"descarga incompleta: {escritos} de {total}")
            self._hacer_sitio(total)            # solo si la descarga ha ido bien
            os.replace(parcial, self.carpeta / nombre)
        finally:
            parcial.unlink(missing_ok=True)
        with self.lock:
            self.indice[nombre] = (total, time.time())
