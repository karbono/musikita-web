#!/usr/bin/env bash
# Instalador interactivo de MusiKita Web para Linux / LXC (Debian/Ubuntu y derivados).
# Modos:
#   ./install.sh                  Instalación / reconfiguración interactiva
#   ./install.sh --update         Actualiza con git pull --ff-only, pip y reinicia el servicio
#   ./install.sh --non-interactive Usa variables MUSIKITA_* del entorno o valores por defecto
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODE="install"
NON_INTERACTIVE=0

for arg in "$@"; do
  case "$arg" in
    --update) MODE="update" ;;
    --non-interactive) NON_INTERACTIVE=1 ;;
    -h|--help)
      sed -n '2,7p' "${BASH_SOURCE[0]}"
      exit 0
      ;;
    *)
      echo "Opción desconocida: $arg" >&2
      exit 2
      ;;
  esac
done

INSTALL_DIR="${MUSIKITA_INSTALL_DIR:-$REPO_DIR}"
CONFIG_DIR="${MUSIKITA_CONFIG_DIR:-/etc/musikita}"
STATE_DIR="${MUSIKITA_STATE_DIR:-/var/lib/musikita}"
ENV_FILE="${CONFIG_DIR}/musikita.env"

check_deps() {
  local missing=()
  for cmd in python3 ffmpeg sqlite3; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
      missing+=("$cmd")
    fi
  done
  if ! python3 -c 'import sys, venv; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
    missing+=("python3>=3.10+venv")
  fi
  if [ "${#missing[@]}" -gt 0 ]; then
    echo "Faltan dependencias: ${missing[*]}" >&2
    echo "En Debian/Ubuntu: sudo apt-get install -y python3 python3-venv ffmpeg sqlite3 curl" >&2
    exit 1
  fi
}

run_root() {
  if [ "$(id -u)" -eq 0 ]; then
    "$@"
  elif command -v sudo >/dev/null 2>&1; then
    sudo "$@"
  else
    echo "Se requieren permisos de root o sudo para: $*" >&2
    exit 1
  fi
}

prompt_val() {
  local var_name="$1" label="$2" default_val="$3" answer=""
  if [ "$NON_INTERACTIVE" -eq 1 ]; then
    printf -v "$var_name" '%s' "$default_val"
    return
  fi
  read -r -p "$label [$default_val]: " answer
  printf -v "$var_name" '%s' "${answer:-$default_val}"
}

prompt_yn() {
  local label="$1" default_val="$2" answer=""
  if [ "$NON_INTERACTIVE" -eq 1 ]; then
    [ "$default_val" = "s" ]
    return
  fi
  read -r -p "$label [$default_val]: " answer
  answer="${answer:-$default_val}"
  case "$answer" in
    s|S|si|SI|y|Y|yes|YES) return 0 ;;
    *) return 1 ;;
  esac
}

if [ "$MODE" = "update" ]; then
  check_deps
  echo "==> Actualizando repositorio en $REPO_DIR"
  if [ -d "$REPO_DIR/.git" ]; then
    git -C "$REPO_DIR" pull --ff-only
  else
    echo "Aviso: $REPO_DIR no es un repositorio git; omitiendo git pull."
  fi
  if [ "$INSTALL_DIR" != "$REPO_DIR" ]; then
    echo "==> Sincronizando código en $INSTALL_DIR"
    run_root cp -a "$REPO_DIR"/*.py "$REPO_DIR"/requirements.txt "$REPO_DIR"/pytest.ini "$INSTALL_DIR/"
    run_root cp -a "$REPO_DIR"/static "$REPO_DIR"/bin "$INSTALL_DIR/"
    run_root chmod +x "$INSTALL_DIR"/bin/ytm-*
  fi
  echo "==> Actualizando dependencias de Python"
  if [ -w "$INSTALL_DIR/venv" ]; then
    "$INSTALL_DIR/venv/bin/pip" install --upgrade -r "$INSTALL_DIR/requirements.txt"
  else
    run_root "$INSTALL_DIR/venv/bin/pip" install --upgrade -r "$INSTALL_DIR/requirements.txt"
  fi
  if command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files musikita-web.service >/dev/null 2>&1; then
    echo "==> Reiniciando musikita-web.service"
    run_root systemctl restart musikita-web.service
    run_root systemctl is-active musikita-web.service
  fi
  echo "Actualización completada."
  exit 0
fi

check_deps

echo "=== Instalador de MusiKita Web ==="
prompt_val INSTALL_DIR "Directorio de la aplicación" "$INSTALL_DIR"
prompt_val CONFIG_DIR "Directorio de configuración" "$CONFIG_DIR"
prompt_val STATE_DIR "Directorio de estado (SQLite/JSON)" "$STATE_DIR"

if [ "$NON_INTERACTIVE" -eq 0 ]; then
  echo
  echo "Tipo de servidor de música:"
  echo "  1) Navidrome (local o remoto)"
  echo "  2) Gonic / Airsonic / otro servidor OpenSubsonic"
  read -r -p "Elige opción [1]: " server_choice
  server_choice="${server_choice:-1}"
else
  server_choice="1"
fi

prompt_val SUBSONIC_URL "URL del servidor OpenSubsonic/Navidrome" "${MUSIKITA_SUBSONIC_URL:-http://127.0.0.1:4533}"
SUBSONIC_URL="${SUBSONIC_URL%/}"

if command -v curl >/dev/null 2>&1; then
  if curl -fsS --max-time 5 "${SUBSONIC_URL}/rest/ping.view?f=json&v=1.16.1&c=musikita-install" >/dev/null 2>&1; then
    echo "  OK: el servidor responde en ${SUBSONIC_URL}/rest/ping.view"
  else
    echo "  Aviso: no hubo respuesta en ${SUBSONIC_URL}/rest/ping.view (comprueba URL o si ya está arrancado)."
  fi
fi

NAVIDROME_DB=""
if [ "$server_choice" = "1" ]; then
  default_db=""
  [ -f /var/lib/navidrome/navidrome.db ] && default_db="/var/lib/navidrome/navidrome.db"
  prompt_val NAVIDROME_DB "Ruta a navidrome.db en solo lectura (vacío = modo OpenSubsonic puro)" "${MUSIKITA_NAVIDROME_DB:-$default_db}"
fi

prompt_val MUSIC_ROOT "Carpeta raíz de música" "${MUSIKITA_MUSIC_ROOT:-/music}"
prompt_val MUSIC_DIR "Carpeta de biblioteca indexada por el servidor" "${MUSIKITA_MUSIC_DIR:-$MUSIC_ROOT}"
prompt_val PUBLIC_HOST "Dominio público HTTPS si usas proxy inverso (vacío = acceso HTTP directo)" "${MUSIKITA_PUBLIC_HOST:-}"
prompt_val TZ_VAL "Zona horaria (ej. Europe/Madrid, UTC)" "${TZ:-UTC}"
default_listen="0.0.0.0:8088"
[ -n "$PUBLIC_HOST" ] && default_listen="127.0.0.1:8088"
prompt_val LISTEN_VAL "Dirección y puerto de escucha" "${MUSIKITA_LISTEN:-$default_listen}"

ENV_FILE="${CONFIG_DIR}/musikita.env"

echo
echo "==> Preparando directorios y entorno virtual"
if [ "$INSTALL_DIR" != "$REPO_DIR" ]; then
  run_root mkdir -p "$INSTALL_DIR"
  run_root cp -a "$REPO_DIR"/*.py "$REPO_DIR"/requirements*.txt "$REPO_DIR"/pytest.ini "$REPO_DIR"/README.md "$REPO_DIR"/LICENSE "$INSTALL_DIR/"
  run_root cp -a "$REPO_DIR"/static "$REPO_DIR"/bin "$REPO_DIR"/deploy "$INSTALL_DIR/"
fi
run_root mkdir -p "$CONFIG_DIR" "$STATE_DIR" "$MUSIC_DIR" "${MUSIC_ROOT}/.papelera" "${MUSIC_ROOT}/.ytm-staging"
if [ -w "$INSTALL_DIR/bin" ]; then
  chmod +x "$INSTALL_DIR"/bin/ytm-*
else
  run_root chmod +x "$INSTALL_DIR"/bin/ytm-*
fi

if [ ! -d "$INSTALL_DIR/venv" ]; then
  if [ -w "$INSTALL_DIR" ]; then
    python3 -m venv "$INSTALL_DIR/venv"
  else
    run_root python3 -m venv "$INSTALL_DIR/venv"
  fi
fi
if [ -w "$INSTALL_DIR/venv" ]; then
  "$INSTALL_DIR/venv/bin/pip" install --upgrade pip
  "$INSTALL_DIR/venv/bin/pip" install -r "$INSTALL_DIR/requirements.txt"
else
  run_root "$INSTALL_DIR/venv/bin/pip" install --upgrade pip
  run_root "$INSTALL_DIR/venv/bin/pip" install -r "$INSTALL_DIR/requirements.txt"
fi

if [ -f "$ENV_FILE" ]; then
  backup="${ENV_FILE}.bak-$(date +%Y%m%d%H%M%S)"
  echo "==> Respaldando configuración anterior en $backup"
  run_root cp -a "$ENV_FILE" "$backup"
fi

echo "==> Escribiendo $ENV_FILE (modo 0600)"
tmp_env="$(mktemp)"
cat >"$tmp_env" <<EOF
# Generado por install.sh — protege este fichero (chmod 600).
MUSIKITA_SUBSONIC_URL=${SUBSONIC_URL}
MUSIKITA_NAVIDROME_DB=${NAVIDROME_DB}
MUSIKITA_MUSIC_ROOT=${MUSIC_ROOT}
MUSIKITA_MUSIC_DIR=${MUSIC_DIR}
MUSIKITA_TRASH_DIR=${MUSIC_ROOT}/.papelera
MUSIKITA_STAGING_DIR=${MUSIC_ROOT}/.ytm-staging
MUSIKITA_CONFIG_DIR=${CONFIG_DIR}
MUSIKITA_STATE_DIR=${STATE_DIR}
MUSIKITA_LISTEN=${LISTEN_VAL}
MUSIKITA_THREADS=${MUSIKITA_THREADS:-24}
MUSIKITA_PUBLIC_HOST=${PUBLIC_HOST}
MUSIKITA_PUBLIC_SCHEME=${MUSIKITA_PUBLIC_SCHEME:-https}
MUSIKITA_TRUSTED_PROXIES=${MUSIKITA_TRUSTED_PROXIES:-127.0.0.1,::1}
MUSIKITA_AUTH_ESTRICTA=${MUSIKITA_AUTH_ESTRICTA:-1}
MUSIKITA_ADMIN_USER=${MUSIKITA_ADMIN_USER:-admin}
MUSIKITA_USER_ALIASES=${MUSIKITA_USER_ALIASES:-}
MUSIKITA_NAVIDROME_UNIT=${MUSIKITA_NAVIDROME_UNIT:-navidrome}
TZ=${TZ_VAL}
EOF
run_root install -m 600 "$tmp_env" "$ENV_FILE"
rm -f "$tmp_env"

if prompt_yn "¿Crear enlaces simbólicos de ytm-* en /usr/local/bin?" "s"; then
  for tool in ytm-import ytm-recomendar ytm-escuchas ytm-generos ytm-avisos; do
    run_root ln -sf "$INSTALL_DIR/bin/$tool" "/usr/local/bin/$tool"
  done
fi

if command -v systemctl >/dev/null 2>&1 && prompt_yn "¿Instalar y activar unidades systemd (servicio web + timers opcionales)?" "s"; then
  for unit in "$INSTALL_DIR"/deploy/systemd/musikita-*.service "$INSTALL_DIR"/deploy/systemd/musikita-*.timer; do
    [ -f "$unit" ] || continue
    base="$(basename "$unit")"
    tmp_unit="$(mktemp)"
    sed -e "s|/opt/musikita|${INSTALL_DIR}|g" \
        -e "s|/etc/musikita|${CONFIG_DIR}|g" \
        "$unit" >"$tmp_unit"
    run_root install -m 644 "$tmp_unit" "/etc/systemd/system/$base"
    rm -f "$tmp_unit"
  done
  run_root systemctl daemon-reload
  run_root systemctl enable --now musikita-web.service
  echo "  Servicio activo: musikita-web.service"
  echo "  Timers opcionales (actívalos solo si los necesitas):"
  echo "    sudo systemctl enable --now musikita-suscripciones.timer musikita-recomendar.timer"
  echo "    sudo systemctl enable --now musikita-escuchas.timer  # solo si Navidrome usa journalctl local"
  echo "    sudo systemctl enable --now musikita-avisos.timer    # solo si configuras Telegram"
fi

echo
echo "=== Instalación completada ==="
if [ -n "$PUBLIC_HOST" ]; then
  echo "Configura tu proxy inverso HTTPS (ejemplos en deploy/nginx/ y deploy/caddy/) apuntando a http://127.0.0.1:${LISTEN_VAL##*:}"
  echo "y accede en: https://${PUBLIC_HOST}"
else
  echo "Accede directamente en: http://localhost:${LISTEN_VAL##*:}"
fi
echo "Configuración guardada en: $ENV_FILE"
echo "Integraciones opcionales (Last.fm, Google OAuth, Telegram, cookies YT Music): consulta README.md"
