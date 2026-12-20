# MusiKita Web

Interfaz web PWA, API proxy y conjunto de herramientas para **Navidrome** y otros servidores compatibles con **OpenSubsonic** (Gonic, Airsonic-Advanced, Subsonic, etc.).

Incluye reproducción en streaming, letras sincronizadas (con ajuste automático cuando el fichero procede de un videoclip), videoclips sincronizados, mezclas inteligentes, catálogo y estadísticas de escucha, salas de fiesta con QR, búsqueda e importación de listas, recomendaciones y avisos opcionales.

---

## Características

- **SPA moderna (PWA)** con modo oscuro, atmósfera visual dinámica por portada/gustos, cola persistente, atajos de teclado y sincronización entre dispositivos.
- **Compatibilidad OpenSubsonic + extras para Navidrome**: proxy unificado en `/rest/*` sin problemas de CORS y con autenticación estricta mediante cookie de sesión `HttpOnly` + `SameSite=Strict`.
- **Letras sincronizadas**: combina YouTube Music, letras incrustadas/Subsonic y LRCLIB con caché SQLite local y alineación de tiempos.
- **Videoclips sincronizados**: busca el videoclip oficial y calcula el desfase de audio mediante envolvente acústica.
- **Importación y herramientas CLI (`bin/ytm-*`)**: `ytm-import` (álbumes, temas, listas, CSV, Spotify/Deezer, suscripciones, ReplayGain, letras), `ytm-recomendar` (similares y novedades con Last.fm), `ytm-generos`, `ytm-escuchas` y `ytm-avisos`.
- **Modo Fiesta**: salas efímeras con QR para que los invitados propongan y voten canciones sin acceder a tu cuenta.
- **Despliegue flexible**: tanto **Docker Compose** (con o sin Navidrome incluido) como **instalación nativa con `install.sh` + systemd**.

---

## Compatibilidad con servidores de música

| Función | Navidrome (con `navidrome.db` en solo lectura) | Navidrome remoto / Gonic / Airsonic / OpenSubsonic puro |
| --- | :---: | :---: |
| Reproducción, álbumes, artistas, playlists, favoritos y búsqueda | Sí | Sí |
| Autenticación segura y proxy `/rest/*` | Sí | Sí |
| Catálogo web (`/api/web/catalogo`) y mezclas (`/api/web/sesion`) | Sí (SQLite rápido) | Sí (fallback API Subsonic) |
| Estadísticas y recuerdos (`/api/web/estadisticas`, `/api/recuerdos`) | Sí | Sí (registro automático en `/rest/scrobble.view`) |
| Letras sincronizadas (Subsonic + LRCLIB + YTM) | Sí | Sí |
| Modo Fiesta (QR), reconocimiento Shazam e importación | Sí | Sí |
| Búsqueda por fragmento de letra local (`/api/buscar-letra`) | Sí | No (requiere `navidrome.db`) |
| Borrado a papelera desde la web (`/api/borrar`) | Sí | No (requiere `navidrome.db` + carpeta local) |
| Mixup por familias de género (`/api/mixup`) | Sí | No (requiere `navidrome.db`) |
| Sincronización de videoclips locales (`/api/videoclip`) | Sí | Limitado a temas `yt:` |
| Recomendaciones y novedades completas (`ytm-recomendar`) | Sí | Parcial (solo desde `escuchas.db`) |

---

## Requisitos

- **Servidor compatible con OpenSubsonic** (Navidrome recomendado).
- **Docker** + **Docker Compose** (opción Docker), **o bien** Linux con:
  - Python **3.10+** (con módulo `venv`)
  - `ffmpeg` y `ffprobe`
  - `sqlite3`
  - `curl`
- Acceso a internet si usas búsqueda, letras (LRCLIB/YTMusic), videoclips, Last.fm o importación.

---

## Inicio rápido con Docker Compose

```bash
git clone https://github.com/karbono/musikita-web.git
cd musikita-web
cp musikita.env.example musikita.env
chmod 600 musikita.env
mkdir -p data config music
sudo chown -R 1000:1000 data config music   # o define PUID/PGID al ejecutar compose
```

### Opción A: Usar tu servidor Navidrome / OpenSubsonic existente

Edita `musikita.env` y define `MUSIKITA_SUBSONIC_URL` (por ejemplo `http://host.docker.internal:4533` o la URL de tu servidor). Si tienes Navidrome en el mismo host y quieres el modo completo, monta su carpeta de datos en solo lectura en `docker-compose.yml` y fija `MUSIKITA_NAVIDROME_DB=/navidrome/navidrome.db`.

```bash
docker compose up -d --build
```

### Opción B: Levantar MusiKita + Navidrome juntos

```bash
docker compose --profile navidrome up -d --build
```

En `musikita.env` fija `MUSIKITA_SUBSONIC_URL=http://navidrome:4533` y, si quieres el modo SQLite completo, descomenta el volumen `./navidrome:/navidrome:ro` y `MUSIKITA_NAVIDROME_DB=/navidrome/navidrome.db`.

La web estará disponible en `http://localhost:8088` (vinculada a `127.0.0.1` por defecto; cambia `MUSIKITA_BIND=0.0.0.0` o `MUSIKITA_PORT` si necesitas otro enlace o puerto). Si tu proxy inverso corre en el host y el contenedor recibe tráfico desde el bridge de Docker, añade la IP/subred del gateway de Docker a `MUSIKITA_TRUSTED_PROXIES` en `musikita.env`.

---

## Inicio rápido en Linux / LXC (`install.sh`)

```bash
git clone https://github.com/karbono/musikita-web.git
cd musikita-web
./install.sh
```

El instalador es interactivo: comprueba dependencias, te pregunta el tipo y URL de tu servidor (Navidrome u otro OpenSubsonic), comprueba `/rest/ping.view`, crea el `venv`, genera `/etc/musikita/musikita.env` con permisos `0600`, enlaza las utilidades `ytm-*` en `/usr/local/bin/` y opcionalmente instala y activa las unidades `systemd`.

También admite `--non-interactive` (leyendo variables `MUSIKITA_*` del entorno).

---

## Configuración principal (`musikita.env`)

Consulta todos los campos comentados en [`musikita.env.example`](musikita.env.example):

| Variable | Por defecto | Descripción |
| --- | --- | --- |
| `MUSIKITA_SUBSONIC_URL` | `http://127.0.0.1:4533` | URL de tu servidor Navidrome / OpenSubsonic |
| `MUSIKITA_NAVIDROME_DB` | vacío (autodetección si existe `/var/lib/navidrome/navidrome.db`) | Ruta SQLite de Navidrome en solo lectura; vacío = modo OpenSubsonic puro |
| `MUSIKITA_MUSIC_ROOT` | `/music` | Carpeta raíz compartida (biblioteca, `.papelera`, `.ytm-staging`) |
| `MUSIKITA_MUSIC_DIR` | `MUSIKITA_MUSIC_ROOT` | Carpeta indexada por el servidor de música |
| `MUSIKITA_CONFIG_DIR` | `/etc/musikita` | Cookies, tokens OAuth y `.env` opcionales |
| `MUSIKITA_STATE_DIR` | `/var/lib/musikita` | Bases SQLite (`escuchas.db`, `letras.db`), caché y JSON de estado |
| `MUSIKITA_PUBLIC_HOST` | vacío | Dominio público HTTPS (ej. `music.example.com`). Si se define, activa modo proxy estricto con cookie `__Host-musikita` |
| `MUSIKITA_TRUSTED_PROXIES` | `127.0.0.1,::1` | IPs o rangos CIDR de proxies inversos de confianza |
| `MUSIKITA_AUTH_ESTRICTA` | `1` | Exige credenciales Subsonic válidas en `/api/*` |
| `MUSIKITA_ADMIN_USER` | `admin` | Usuario administrador en minúsculas |
| `MUSIKITA_USER_ALIASES` | vacío | Alias históricos `antiguo:nuevo,otro:admin` |
| `MUSIKITA_ADMIN_LIBRARY_PATH` | vacío | Limita al admin a una única biblioteca de Navidrome |
| `MUSIKITA_ADMIN_MUSIC_FOLDER_ID` | vacío | Fuerza un `musicFolderId` concreto en `/rest/*` para el admin |
| `TZ` | `UTC` | Zona horaria para estadísticas y recuerdos |

---

## HTTPS y proxy inverso

Para exponer MusiKita fuera de tu red local, colócalo detrás de **Nginx**, **Caddy** o **Traefik** con HTTPS y define `MUSIKITA_PUBLIC_HOST=tu.dominio` en `musikita.env`:

- Ejemplos listos en [`deploy/nginx/musikita.conf.example`](deploy/nginx/musikita.conf.example) y [`deploy/caddy/Caddyfile.example`](deploy/caddy/Caddyfile.example).
- Con `MUSIKITA_PUBLIC_HOST` configurado, la app exige coincidencia exacta de `Host`, `Origin`, `Sec-Fetch-Site: same-origin`, cabecera `X-MusiKita: web`, proxy en `MUSIKITA_TRUSTED_PROXIES` y emite la cookie `__Host-musikita` (`Secure`, `HttpOnly`, `SameSite=Strict`).
- Sin `MUSIKITA_PUBLIC_HOST` (uso local/Docker en `http://localhost:8088`), sigue validando `Origin` y `Sec-Fetch-Site` del mismo origen y usa la cookie `musikita_session`. Los navegadores exigen un contexto seguro (`http://localhost:8088` en local o `https://...` detrás de proxy inverso) para iniciar sesión y editar playlists de forma segura; el acceso por HTTP plano mediante IP de LAN queda bloqueado por la guarda de inicio de sesión.

> [!WARNING]
> **No expongas el puerto `:8088` directamente a internet sin TLS.**

---

## Integraciones opcionales (ninguna es obligatoria)

- **YouTube Music (cookies propias)**: coloca `auth.json` en `MUSIKITA_CONFIG_DIR` (permisos `0600`) para listas privadas y «Me gusta». Opcionalmente `cookies-dl.txt` (solo con `yt-dlp`, nunca lo subas a git).
- **Google OAuth (YouTube Data API v3)**: define `GOOGLE_CLIENT_ID` y `GOOGLE_CLIENT_SECRET` en `musikita.env` o en `<CONFIG_DIR>/google-oauth.env`.
- **Last.fm**: define `LASTFM_API_KEY` en `musikita.env` o en `<CONFIG_DIR>/lastfm.env` para recomendaciones de artistas similares y clasificación por género.
- **Telegram**: define `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID` en `musikita.env` o en `<CONFIG_DIR>/telegram.env` para avisos agrupados de descargas.
- **Géneros fijos personalizados**: opcionalmente crea `<CONFIG_DIR>/generos_fijos.json` (`{"Artista": "rock"}`) para `ytm-generos`.

---

## Cómo actualizar

**Con Docker Compose:**

```bash
git pull --ff-only
docker compose up -d --build
```

**Con `install.sh`:**

```bash
./install.sh --update
```

Además, conviene mantener `yt-dlp` al día periódicamente (`pip install -U yt-dlp` o reconstruir la imagen Docker), ya que los proveedores externos cambian con frecuencia.

---

## Desarrollo y tests

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
MUSIKITA_ENV_FILE="" .venv/bin/pytest
node --test tests/js/*.mjs
```

---

## Aviso legal y uso responsable

MusiKita Web es un proyecto **para uso personal y autoalojado**. No incluye credenciales, cookies, bibliotecas ni música. Cada usuario es responsable de contar con los derechos sobre su contenido y de cumplir las condiciones de servicio y la legislación aplicable al utilizar herramientas externas como `yt-dlp` o APIs de terceros.

## Licencia

Distribuido bajo licencia **MIT** — consulta [`LICENSE`](LICENSE).
