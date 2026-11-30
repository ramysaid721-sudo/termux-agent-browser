#!/data/data/com.termux/files/usr/bin/bash
# Safe, idempotent Chromium/CDP setup for Termux.
# CDP is bound to loopback only; use a dedicated automation profile.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
SERVICE_NAME="chromium-headless"
SERVICE_ROOT="${PREFIX:?Run this inside Termux}/var/service"
SERVICE_LINK="${SERVICE_ROOT}/${SERVICE_NAME}"
SERVICE_SOURCE="${REPO_ROOT}/services/chromium"
CDP_URL="http://127.0.0.1:9222/json/version"

info() { printf '• %s\n' "$*"; }
ok() { printf '✓ %s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

install_dependencies() {
  command -v pkg >/dev/null 2>&1 || die "This installer must run inside Termux."
  info "Installing official X11 repository and required packages."
  pkg install -y x11-repo
  pkg update
  pkg install -y chromium termux-services curl python
  command -v chromium-browser >/dev/null 2>&1 || die "chromium-browser was not found after installation."
  command -v sv >/dev/null 2>&1 || die "The 'sv' command is missing; verify termux-services installation."
  ok "Dependencies are present."
}

install_service_link() {
  [ -f "${SERVICE_SOURCE}/run" ] || die "Missing service run file: ${SERVICE_SOURCE}/run"
  [ -f "${SERVICE_SOURCE}/finish" ] || die "Missing service finish file: ${SERVICE_SOURCE}/finish"
  chmod +x "${SERVICE_SOURCE}/run" "${SERVICE_SOURCE}/finish"
  mkdir -p "$SERVICE_ROOT"

  if [ -L "$SERVICE_LINK" ]; then
    local current
    current="$(readlink "$SERVICE_LINK")"
    if [ "$current" != "$SERVICE_SOURCE" ]; then
      die "A different service symlink exists at ${SERVICE_LINK}; inspect it and remove it manually before retrying."
    fi
  elif [ -e "$SERVICE_LINK" ]; then
    die "${SERVICE_LINK} already exists and is not a symlink. No files were overwritten; inspect it manually."
  else
    ln -s "$SERVICE_SOURCE" "$SERVICE_LINK"
  fi
  ok "Linked the reviewed service definition."
}

start_service() {
  export SVDIR="$SERVICE_ROOT"

  if ! pgrep -x runsvdir >/dev/null 2>&1; then
    info "Starting runsvdir for this Termux session."
    nohup runsvdir "$SERVICE_ROOT" >/dev/null 2>&1 &
    sleep 1
  fi

  sv up "$SERVICE_NAME"
  info "Waiting for the local CDP endpoint..."
  for _ in $(seq 1 20); do
    if curl --fail --silent --show-error "$CDP_URL" >/dev/null 2>&1; then
      ok "Chromium CDP is responding on 127.0.0.1:9222."
      return 0
    fi
    sleep 1
  done
  sv status "$SERVICE_NAME" || true
  die "CDP did not become ready. Run: $0 status"
}

show_status() {
  export SVDIR="$SERVICE_ROOT"
  sv status "$SERVICE_NAME" || true
  printf '\nCDP: '
  if curl --fail --silent "$CDP_URL"; then
    printf '\n'
  else
    printf 'not reachable\n'
  fi
}

case "${1:-install}" in
  install)
    install_dependencies
    install_service_link
    start_service
    show_status
    ;;
  status)
    show_status
    ;;
  restart)
    export SVDIR="$SERVICE_ROOT"
    sv restart "$SERVICE_NAME"
    show_status
    ;;
  stop)
    export SVDIR="$SERVICE_ROOT"
    sv down "$SERVICE_NAME"
    show_status
    ;;
  *)
    printf 'Usage: %s [install|status|restart|stop]\n' "$0"
    exit 2
    ;;
esac
