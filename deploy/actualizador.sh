#!/usr/bin/env bash
# Permite actualizar MusiKita Web desde el botón de la propia web.
#   sudo deploy/actualizador.sh install     Instala el vigilante (systemd) en el anfitrión
#   sudo deploy/actualizador.sh uninstall   Lo quita
#   deploy/actualizador.sh run              Lo que ejecuta systemd cuando la web lo pide
#
# La web solo deja un fichero de aviso. Aquí se ignora su contenido y se instala siempre lo
# último de la rama actual (git pull --ff-only), con Docker Compose o con install.sh.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
UNIT=musikita-actualizador
UNIT_DIR="${MUSIKITA_UNIT_DIR:-/etc/systemd/system}"

usa_docker() {
  command -v docker >/dev/null 2>&1 &&
    [ -n "$(docker ps -aq --filter "name=^musikita-web$" 2>/dev/null)" ]
}

carpeta_estado() {
  if [ -n "${MUSIKITA_STATE_DIR:-}" ]; then echo "$MUSIKITA_STATE_DIR"
  elif usa_docker; then echo "$REPO_DIR/data"
  else echo /var/lib/musikita; fi
}

# En la carpeta de datos escribe también la web. Se escribe con la identidad de su dueño, no
# como root: así un enlace puesto ahí no puede llevar a tocar nada que la web no pudiera.
escribir() {
  local destino="$1" carpeta como=()
  carpeta="$(dirname "$destino")"
  if [ "$(id -u)" -eq 0 ]; then
    como=(setpriv "--reuid=$(stat -c %u "$carpeta")" "--regid=$(stat -c %g "$carpeta")" --clear-groups --)
  fi
  "${como[@]}" sh -c 'umask 022; t="$(mktemp "$1/.actualizador.XXXXXX")" && cat >"$t" && chmod 644 "$t" && mv -fT "$t" "$2"' sh "$carpeta" "$destino"
}

resultado() {
  printf '{"estado":"%s","cuando":%s,"detalle":"%s"}\n' "$1" "$(date +%s)" "${2:-}" | escribir "$ESTADO_DIR/actualizador.json"
}

como_dueno() {
  local dueno; dueno="$(stat -c %U "$REPO_DIR")"
  # Con el HOME de root, git no podría leer su configuración y fallaría.
  if [ "$(id -u)" -eq 0 ] && [ "$dueno" != root ]; then
    runuser -u "$dueno" -- env "HOME=$(getent passwd "$dueno" | cut -d: -f6)" "$@"
  else "$@"; fi
}

ejecutar() {
  ESTADO_DIR="$(carpeta_estado)"
  rm -f "$ESTADO_DIR/actualizador.pedido"
  resultado en_curso
  trap 'resultado error "La actualización se interrumpió. Mira: journalctl -u musikita-actualizador"' ERR
  echo "==> Descargando la última versión en $REPO_DIR"
  if ! como_dueno git -C "$REPO_DIR" pull --ff-only; then
    resultado error "No se pudo descargar: el repositorio tiene cambios propios o no hay conexión."
    exit 1
  fi
  if usa_docker; then
    # Si la imagen no se construye, el contenedor actual sigue funcionando.
    if ! (cd "$REPO_DIR" && docker compose build musikita); then
      resultado error "No se pudo construir la imagen nueva. Sigue funcionando la anterior."
      exit 1
    fi
    (cd "$REPO_DIR" && docker compose up -d musikita)
  else
    "$REPO_DIR/install.sh" --update
  fi
  resultado ok
  echo "Actualización completada."
}

exigir_root() { [ "$(id -u)" -eq 0 ] || { echo "Ejecútalo con sudo." >&2; exit 1; }; }

case "${1:-}" in
  run) ejecutar ;;
  install)
    exigir_root
    [ -d "$REPO_DIR/.git" ] || { echo "$REPO_DIR no es un clon de git: no hay de dónde actualizar." >&2; exit 1; }
    ESTADO_DIR="$(carpeta_estado)"
    [ -d "$ESTADO_DIR" ] || { echo "No existe $ESTADO_DIR. Arranca MusiKita una vez o indica MUSIKITA_STATE_DIR." >&2; exit 1; }
    case "$REPO_DIR$ESTADO_DIR" in *[[:space:]%\"\\]*) echo "La ruta no puede llevar espacios, comillas ni %." >&2; exit 1 ;; esac
    cat >"$UNIT_DIR/$UNIT.service" <<EOF
[Unit]
Description=Actualiza MusiKita Web cuando se pide desde la web
Wants=network-online.target
After=network-online.target
StartLimitIntervalSec=3600
StartLimitBurst=6

[Service]
Type=oneshot
Environment=MUSIKITA_STATE_DIR=$ESTADO_DIR
Environment=HOME=/root
ExecStart=$REPO_DIR/deploy/actualizador.sh run
TimeoutStartSec=1200
EOF
    cat >"$UNIT_DIR/$UNIT.path" <<EOF
[Unit]
Description=Espera la petición de actualizar MusiKita Web

[Path]
PathExists=$ESTADO_DIR/actualizador.pedido

[Install]
WantedBy=multi-user.target
EOF
    rm -f "$ESTADO_DIR/actualizador.pedido"
    systemctl daemon-reload
    systemctl enable --now "$UNIT.path"
    echo 1 | escribir "$ESTADO_DIR/actualizador.listo"
    echo "Listo. El botón «Actualizar» aparecerá en Ajustes, Cuenta, cuando haya una versión nueva."
    ;;
  uninstall)
    exigir_root
    ESTADO_DIR="$(carpeta_estado)"
    systemctl disable --now "$UNIT.path" 2>/dev/null || true
    rm -f "$UNIT_DIR/$UNIT.path" "$UNIT_DIR/$UNIT.service" "$ESTADO_DIR/actualizador.listo" "$ESTADO_DIR/actualizador.pedido"
    systemctl daemon-reload
    echo "Vigilante quitado."
    ;;
  *) sed -n '2,8p' "${BASH_SOURCE[0]}"; exit 2 ;;
esac
