#!/data/data/com.termux/files/usr/bin/bash
# Explicit, review-first Chromium/CDP setup for Termux.
# Default action is a read-only package plan. Nothing installs unless "install" is requested.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
SERVICE_NAME="chromium-headless"
SERVICE_ROOT="${PREFIX:?Run this inside Termux}/var/service/flybrain-browser"
SERVICE_DIR="${SERVICE_ROOT}/${SERVICE_NAME}"
SERVICE_SOURCE="${REPO_ROOT}/services/chromium"
RUNSV_PID_FILE="${PREFIX}/var/run/flybrain-browser-runsvdir.pid"
LOG_DIR="${HOME}/.cache/flybrain-browser"
RUNSV_LOG="${LOG_DIR}/runsvdir.log"
CDP_URL="http://127.0.0.1:9222/json/version"
CHROMIUM_USER="${CHROMIUM_USER:-${HOME}/.config/flybrain-chromium}"
export CHROMIUM_USER

info() { printf '[INFO] %s\n' "$*"; }
ok() { printf '[PASS] %s\n' "$*"; }
die() { printf '[FAIL] %s\n' "$*" >&2; exit 1; }

require_termux() {
  command -v pkg >/dev/null 2>&1 || die "Run this script inside the standard Termux app."
  [ -n "${PREFIX:-}" ] || die "PREFIX is not set; this is not a standard Termux shell."
}

has_x11_repo() {
  pkg list-installed 2>/dev/null | grep '^x11-repo/' >/dev/null
}

plan() {
  require_termux
  printf '%s\n' '=== Chromium/CDP package plan (read-only) ==='
  if ! has_x11_repo; then
    info "The Termux:X11 repository is not installed."
    info "A later explicit install action would first add x11-repo and refresh APT metadata."
    info "No Chromium package simulation is possible until that repository is enabled."
    printf '%s\n' 'Would request: x11-repo, chromium, termux-services, curl'
    return 0
  fi
  command -v apt-get >/dev/null 2>&1 || die "apt-get is unavailable."
  info "Simulating the package transaction; no packages will be installed."
  apt-get -s install chromium termux-services curl
  printf '%s\n' '=== End of simulation. No packages or settings were changed. ==='
}

install_packages() {
  require_termux
  command -v apt-get >/dev/null 2>&1 || die "apt-get is unavailable."

  if ! has_x11_repo; then
    info "The official Termux:X11 repository must be enabled before Chromium dependencies can be simulated."
    printf 'Install only the x11-repo metadata package now? Type INSTALL_X11 to continue: '
    read -r answer
    [ "$answer" = "INSTALL_X11" ] || die "X11 repository setup cancelled; no packages or settings were changed."
    pkg install x11-repo
    info "Refreshing package indexes."
    pkg update
    info "Review the actual Chromium transaction with: bash scripts/setup-chromium.sh plan"
    info "No Chromium or service package has been installed. Run the plan, then rerun install to confirm."
    return 42
  fi

  info "Reviewing the exact simulated Chromium transaction."
  apt-get -s install chromium termux-services curl
  printf '\nInstall the packages shown above? Type INSTALL to continue: '
  read -r answer
  [ "$answer" = "INSTALL" ] || die "Installation cancelled; no Chromium or service packages were installed."
  pkg install chromium termux-services curl
  command -v chromium-browser >/dev/null 2>&1 || die "chromium-browser was not found after installation."
  command -v runsvdir >/dev/null 2>&1 || die "runsvdir is missing after termux-services installation."
  command -v sv >/dev/null 2>&1 || die "sv is missing after termux-services installation."
  ok "Required packages are present."
}
install_service_definition() {
  [ -f "${SERVICE_SOURCE}/run" ] || die "Missing service run file: ${SERVICE_SOURCE}/run"
  [ -f "${SERVICE_SOURCE}/finish" ] || die "Missing service finish file: ${SERVICE_SOURCE}/finish"
  mkdir -p "$SERVICE_ROOT"
  if [ -d "$SERVICE_DIR" ]; then
    [ -f "$SERVICE_DIR/.flybrain-managed" ] ||
      die "Service directory exists but is not marked as FlyBrain-managed; refusing to overwrite it."
    cmp -s "${SERVICE_SOURCE}/run" "$SERVICE_DIR/run" ||
      die "Managed run script differs from repository source; inspect it manually before updating."
    cmp -s "${SERVICE_SOURCE}/finish" "$SERVICE_DIR/finish" ||
      die "Managed finish script differs from repository source; inspect it manually before updating."
    ok "Dedicated Chromium service definition is already installed."
    return 0
  fi
  local tmp="${SERVICE_ROOT}/.chromium-headless.tmp.$$"
  mkdir "$tmp"
  cp "${SERVICE_SOURCE}/run" "$tmp/run"
  cp "${SERVICE_SOURCE}/finish" "$tmp/finish"
  chmod 700 "$tmp/run" "$tmp/finish"
  : > "$tmp/.flybrain-managed"
  mv "$tmp" "$SERVICE_DIR"
  ok "Installed Chromium service into its isolated runsvdir root."
}

runsvdir_is_ours() {
  local pid="$1"
  [ -r "/proc/$pid/cmdline" ] || return 1
  tr '\0' ' ' < "/proc/$pid/cmdline" | grep -Fq "runsvdir $SERVICE_ROOT"
}

start_service_manager() {
  mkdir -p "$LOG_DIR" "${PREFIX}/var/run"
  if [ -f "$RUNSV_PID_FILE" ]; then
    local old_pid
    old_pid="$(cat "$RUNSV_PID_FILE" 2>/dev/null || true)"
    if [ -n "$old_pid" ] && kill -0 "$old_pid" 2>/dev/null && runsvdir_is_ours "$old_pid"; then
      return 0
    fi
  fi
  nohup runsvdir "$SERVICE_ROOT" >> "$RUNSV_LOG" 2>&1 </dev/null &
  echo "$!" > "$RUNSV_PID_FILE"
  sleep 1
  local pid
  pid="$(cat "$RUNSV_PID_FILE")"
  kill -0 "$pid" 2>/dev/null && runsvdir_is_ours "$pid" ||
    die "Dedicated runsvdir did not start; inspect $RUNSV_LOG."
}

start_service() {
  command -v chromium-browser >/dev/null 2>&1 || die "Install Chromium first with: $0 install"
  command -v runsvdir >/dev/null 2>&1 || die "termux-services is required."
  command -v sv >/dev/null 2>&1 || die "sv is unavailable."
  [ -d "$SERVICE_DIR" ] || install_service_definition
  if curl --max-time 2 --fail --silent "$CDP_URL" >/dev/null 2>&1; then
    die "Port 9222 already responds. Refusing to attach to or replace an unknown CDP process."
  fi
  start_service_manager
  export SVDIR="$SERVICE_ROOT"
  sv up "$SERVICE_NAME"
  info "Waiting for the loopback-only CDP endpoint."
  for _ in {1..20}; do
    if curl --max-time 2 --fail --silent "$CDP_URL" >/dev/null 2>&1; then
      ok "Chromium CDP responds at $CDP_URL"
      return 0
    fi
    sleep 1
  done
  sv status "$SERVICE_NAME" || true
  die "CDP did not become ready; inspect $RUNSV_LOG and the service status."
}

show_status() {
  if [ -d "$SERVICE_DIR" ]; then
    export SVDIR="$SERVICE_ROOT"
    sv status "$SERVICE_NAME" || true
  else
    info "Dedicated Chromium service is not configured."
  fi
  printf 'CDP endpoint: '
  if curl --max-time 2 --fail --silent "$CDP_URL"; then
    printf '\n'
  else
    printf 'not reachable\n'
  fi
}

stop_service() {
  [ -d "$SERVICE_DIR" ] || die "Dedicated Chromium service is not configured."
  export SVDIR="$SERVICE_ROOT"
  sv down "$SERVICE_NAME" || true
  if [ -f "$RUNSV_PID_FILE" ]; then
    local pid
    pid="$(cat "$RUNSV_PID_FILE" 2>/dev/null || true)"
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null && runsvdir_is_ours "$pid"; then
      kill "$pid"
    fi
    rm -f "$RUNSV_PID_FILE"
  fi
  ok "Stopped only the dedicated FlyBrain Chromium service."
}

case "${1:-plan}" in
  plan) plan ;;
  install)
    install_packages || {
      result=$?
      [ "$result" -eq 42 ] && exit 0
      exit "$result"
    }
    install_service_definition
    start_service
    show_status
    ;;
  start) start_service; show_status ;;
  status) show_status ;;
  restart)
    [ -d "$SERVICE_DIR" ] || die "Dedicated Chromium service is not configured."
    export SVDIR="$SERVICE_ROOT"
    sv restart "$SERVICE_NAME"
    show_status
    ;;
  stop) stop_service; show_status ;;
  *)
    printf 'Usage: %s [plan|install|start|status|restart|stop]\n' "$0"
    exit 2
    ;;
esac
