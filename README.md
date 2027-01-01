<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="static/brand/musikita-dark.svg">
    <img src="static/brand/musikita-light.svg" alt="MusiKita Web" width="96" height="96">
  </picture>

  <h1>MusiKita Web</h1>

  <p>
    Interfaz web PWA, proxy API y herramientas CLI para <strong>Navidrome</strong> y servidores compatibles con <strong>OpenSubsonic</strong><br>
    (Gonic, Airsonic-Advanced, Subsonic, etc.).
  </p>

  <p>
    <a href="https://github.com/karbono/musikita-web/actions/workflows/ci.yml"><img src="https://github.com/karbono/musikita-web/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/licencia-MIT-3b82f6.svg" alt="Licencia MIT"></a>
    <img src="https://img.shields.io/badge/Python-3.10%2B-3776ab.svg" alt="Python 3.10+">
    <img src="https://img.shields.io/badge/OpenSubsonic-Navidrome-2dd4bf.svg" alt="OpenSubsonic / Navidrome">
    <img src="https://img.shields.io/badge/Docker-Compose-2496ed.svg" alt="Docker Compose">
  </p>
</div>

<p align="center">
  <img src="docs/screenshots/home-desktop.webp" alt="MusiKita Web — Inicio en escritorio" width="100%">
</p>

---

## Capturas

| Ahora suena y letras sincronizadas | Biblioteca y filtros |
| :---: | :---: |
| <img src="docs/screenshots/now-playing-desktop.webp" alt="Ahora suena con letras sincronizadas" width="100%"> | <img src="docs/screenshots/library-desktop.webp" alt="Biblioteca con filtros y carátulas" width="100%"> |

| Tu música en cifras | Inicio y reproductor móvil (PWA) |
| :---: | :---: |
| <img src="docs/screenshots/stats-desktop.webp" alt="Estadísticas de escucha" width="100%"> | <img src="docs/screenshots/mobile-home.webp" alt="Inicio en móvil" width="44%">&nbsp;&nbsp;&nbsp;<img src="docs/screenshots/mobile-now-playing.webp" alt="Ahora suena en móvil" width="44%"> |

<sub>Capturas generadas con un catálogo de demostración ficticio.</sub>

---

## Características

- **Apariencia** permite elegir modo claro, oscuro o el del sistema, combinar ocho estilos con colores y fondos, programar un estilo alternativo y organizar Inicio. Las combinaciones se guardan por cuenta en el navegador.
- **Ajustes compartidos**: estilo, modo claro u oscuro, forma de la carátula, radio y colas se guardan en la cuenta y son los mismos en la app y en cada navegador. En Ajustes → Apariencia → Compartir ajustes, cada aparato puede compartir todo, solo colas y radio, o nada.
- **Forma de la carátula**: la del estilo, clásica, completa, vinilo, casete, CD o polaroid. Se cambia en Ajustes → Apariencia o con el botón Vista de Ahora suena.
- **Al terminar una lista**: un aviso pequeño ofrece seguir con música parecida. En Ajustes → Reproducción se puede cambiar a que siga sola o que pare, y activar una notificación para cuando la pestaña no está a la vista.
- **Colas y radio** (Ajustes → Reproducción): duración de la radio (25, 50, 100 canciones o sin fin), guardar solo las radios que elijas o todas como lista, canciones por mezcla y cuántas colas anteriores se recuerdan (ninguna, 12, 30 o 50). Cada navegador guarda sus propias preferencias. La app para Android tiene las mismas opciones.
- **Guía rápida** en Ajustes → Cuenta, con aviso en Inicio cuando hay algo nuevo que contar.
- **Historial de colas** permite guardar una playlist sin retomar la reproducción. Se conserva el orden, incluidas las repeticiones. El límite es de 5000 temas por petición.
- **Opciones de letra** permite elegir proveedor, abrir un LRC local y ajustar el desfase por canción. El karaoke usa marcas por palabra si existen. La traducción al español requiere un navegador con la API Translator.
- **Vincular sin descargar** sigue hasta ocho playlists públicas mediante enlaces directos de YouTube, Spotify y Deezer. Al abrir Importar se revisa una lista pendiente, con un mínimo de 24 horas entre comprobaciones automáticas de esa lista. Solo se comparan los primeros 500 temas disponibles o el límite del proveedor.
- **Mis cifras** incluye tarjetas PNG y, con el índice de Navidrome, un informe de formatos, etiquetas y posibles duplicados. El informe no analiza el contenido del audio.

- **SPA moderna (PWA)** con modo oscuro, atmósfera visual dinámica por portada/gustos, cola persistente, atajos de teclado y sincronización entre dispositivos.
- **Compatibilidad OpenSubsonic + extras para Navidrome**: proxy unificado en `/rest/*` sin problemas de CORS y con autenticación estricta mediante cookie de sesión `HttpOnly` + `SameSite=Strict`.
- **Letras sincronizadas**: combina YouTube Music, letras incrustadas/Subsonic y LRCLIB con caché SQLite local y alineación de tiempos.
- **Videoclips sincronizados**: busca el videoclip oficial y calcula el desfase de audio mediante envolvente acústica. Opcionalmente guarda en disco los ya vistos (`MUSIKITA_VIDEO_CACHE_DIR`, límite `MUSIKITA_VIDEO_CACHE_GB`).
- **Importación y herramientas CLI (`bin/ytm-*`)**: `ytm-import` (álbumes, temas, listas, CSV, Spotify/Deezer, suscripciones, ReplayGain, letras), `ytm-recomendar` (similares y novedades con Last.fm), `ytm-generos`, `ytm-mixes` (playlists "Mix: ..." por género de cada tema), `ytm-escuchas` y `ytm-avisos`.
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

La web estará disponible en `http://localhost:8088` (tanto MusiKita como el perfil opcional de Navidrome se enlazan a `127.0.0.1` por defecto).

> [!NOTE]
> Las variables propias de **Compose** (`MUSIKITA_BIND`, `MUSIKITA_PORT`, `NAVIDROME_BIND`, `NAVIDROME_PORT`, `PUID`, `PGID`, `MUSIC_HOST_PATH`, `NAVIDROME_DATA_PATH`) se definen en el shell o en un fichero `.env` junto a `docker-compose.yml`, mientras que las de la aplicación (`MUSIKITA_SUBSONIC_URL`, `MUSIKITA_PUBLIC_HOST`, `TZ`, integraciones, etc.) van en `musikita.env`. Si tu proxy inverso corre en el host y el contenedor recibe tráfico desde el bridge de Docker, añade la IP/subred del gateway de Docker a `MUSIKITA_TRUSTED_PROXIES` en `musikita.env`.

---

## Inicio rápido en Linux / LXC (`install.sh`)

```bash
git clone https://github.com/karbono/musikita-web.git
cd musikita-web
./install.sh
```

El instalador es interactivo: comprueba dependencias, te pregunta el tipo y URL de tu servidor (Navidrome u otro OpenSubsonic), verifica `/rest/ping.view`, crea el `venv`, genera `/etc/musikita/musikita.env` con permisos `0600` (conservando ajustes y claves previas si ya existía), enlaza las utilidades `ytm-*` en `/usr/local/bin/` y opcionalmente instala y activa las unidades `systemd`.

También admite `--non-interactive` (leyendo variables `MUSIKITA_*` del entorno) y `--update` (actualiza el directorio guardado en `MUSIKITA_INSTALL_DIR`).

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
| `MUSIKITA_USUARIOS_DESCARGAS` | vacío (todas) | Cuentas que pueden descargar, seguir, importar y borrar; el resto solo escucha |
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

Antes de publicarlo en internet:

- Publica solo MusiKita: ya hace de puente para las apps Subsonic (`/rest/*`), así que Navidrome y su panel de administración pueden quedarse en tu red.
- Cambia las contraseñas por defecto, deja `MUSIKITA_AUTH_ESTRICTA=1` y pon `EnableTranscodingConfig = false` en Navidrome.
- Navidrome bloquea por IP y usuario tras varios fallos. Para que vea la IP de cada cliente y no la de MusiKita, añade en `navidrome.toml` una sección `[ExtAuth]` con `TrustedSources = "127.0.0.1/32"` (la dirección desde la que conecta MusiKita) y `UserHeader = ""`.
- Limita quién descarga con `MUSIKITA_USUARIOS_DESCARGAS`. Tras 30 credenciales erróneas en un minuto, MusiKita deja de atender esa dirección.
- Las apps Subsonic mandan sus credenciales en la URL: configura el proxy para no guardar los parámetros en el registro.

---

## Integraciones opcionales (ninguna es obligatoria)

- **YouTube Music (cookies propias)**: coloca `auth.json` en `MUSIKITA_CONFIG_DIR` (permisos `0600`) para listas privadas y «Me gusta». Opcionalmente `cookies-dl.txt` (solo con `yt-dlp`, nunca lo subas a git).
- **Google OAuth (YouTube Data API v3)**: define `GOOGLE_CLIENT_ID` y `GOOGLE_CLIENT_SECRET` en `musikita.env` o en `<CONFIG_DIR>/google-oauth.env`.
- **Last.fm**: define `LASTFM_API_KEY` en `musikita.env` o en `<CONFIG_DIR>/lastfm.env` para recomendaciones de artistas similares y clasificación por género.
- **Telegram**: define `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID` en `musikita.env` o en `<CONFIG_DIR>/telegram.env` para avisos agrupados de descargas.
- **Géneros fijos personalizados**: opcionalmente crea `<CONFIG_DIR>/generos_fijos.json` (`{"Artista": "rock"}`) para `ytm-generos`.
- **Excepciones de las mixes**: `<CONFIG_DIR>/mixes_excepciones.json` (`{"temas":[{"artista":"…","titulo":"…","genero":"electronica","nota":"opcional"}]}`). `genero` es una clave de `ytm-recomendar` o `fuera`. Sirve para lo que el título y un subgénero concreto de iTunes no pueden decidir. El tag Electronic, Dance o EDM, en el fichero o en iTunes, no mete un tema en Mix: Electrónica ni pisa un tag concreto. La plantilla versionada está en `etc/mixes_excepciones.json` y solo se instala en `<CONFIG_DIR>` si ahí todavía no hay fichero: lo que edites en el servidor no se pisa al desplegar.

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

**App de Android:** la app busca su versión nueva en este servidor antes que en GitHub. Deja `musikita.apk` y `version.json` en `app/`, dentro de la carpeta de datos (`data/app/` con Docker), y avisará a los móviles conectados. `scripts/publish-apk.sh` del repositorio de la app los sube con `MUSIKITA_APP_DESTINO=usuario@servidor:/ruta/app`.

**Aviso y botón en la web:** el servidor compara sus ficheros con este repositorio cada 12 horas. Si hay cambios, el administrador ve un aviso y la lista de novedades en *Ajustes > Cuenta*, donde también puede buscarlas a mano. Para actualizar desde ahí con un botón, instala una vez el vigilante en el anfitrión (vale para Docker Compose y para `install.sh`):

```bash
sudo deploy/actualizador.sh install
```

El contenedor no necesita acceso a Docker: solo deja un aviso en `data/` y el anfitrión ejecuta los mismos pasos de arriba. Si la imagen nueva no se construye, sigue funcionando la anterior. El vigilante instala lo último de la rama que tengas clonada, así que úsalo solo si confías en ese repositorio. Se quita con `sudo deploy/actualizador.sh uninstall`. Con `MUSIKITA_UPDATE_CHECK=0` no se consulta GitHub.

Además, conviene mantener `yt-dlp` al día periódicamente (`pip install -U yt-dlp` o reconstruir la imagen Docker), ya que los proveedores externos cambian con frecuencia.

---

## Desarrollo y tests

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
MUSIKITA_ENV_FILE="" .venv/bin/pytest
node --test tests/js/*.mjs
# Opcional, con Playwright y Firefox instalados
node tests/browser/history.cjs
```

---

## Aviso legal y uso responsable

MusiKita Web es un proyecto **para uso personal y autoalojado**. No incluye credenciales, cookies, bibliotecas ni música. Cada usuario es responsable de contar con los derechos sobre su contenido y de cumplir las condiciones de servicio y la legislación aplicable al utilizar herramientas externas como `yt-dlp` o APIs de terceros.

## Licencia

Distribuido bajo licencia **MIT** — consulta [`LICENSE`](LICENSE).
