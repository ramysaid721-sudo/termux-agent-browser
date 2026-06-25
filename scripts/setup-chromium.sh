#!/data/data/com.termux/files/usr/bin/bash
#
# setup-chromium.sh — Idempotent Chromium headless service installer for Termux
#
# Creates a runit-managed headless Chromium instance with remote debugging
# available on port 9222 (CDP endpoint).
#
# Usage:
#   ./scripts/setup-chromium.sh          # run setup
#   ./scripts/setup-chromium.sh status   # check service status
#   ./scripts/setup-chromium.sh restart  # restart the service
#

set -euo pipefail

SERVICE_NAME="chromium-headless"
SERVICE_DIR="${PREFIX}/var/service/${SERVICE_NAME}"
CHROMIUM_PKG="chromium"
CHROMIUM_BIN="${PREFIX}/bin/chromium-browser"
DEBUG_PORT="9222"

# ── helpers ──────────────────────────────────────────────────────────────

info()  { printf "  • %s\n" "$*"; }
ok()    { printf "  ✓ %s\n" "$*"; }
warn()  { printf "  ⚠ %s\n" "$*" >&2; }
err()   { printf "  ✗ %s\n" "$*" >&2; exit 1; }

# ── step: install chromium (idempotent) ──────────────────────────────────

install_chromium() {
  if command -v chromium-browser >/dev/null 2>&1; then
    ok "chromium-browser already installed at $(command -v chromium-browser)"
    return 0
  fi

  info "Installing chromium from Termux X11 repo..."

  # Ensure x11-repo is available (chromium lives there)
  if ! pkg list-installed 2>/dev/null | grep -q "^x11-repo"; then
    info "Adding x11-repo..."
    pkg install -y x11-repo
  fi

  pkg install -y "${CHROMIUM_PKG}"
  ok "chromium installed"
}

# ── step: create runit service (idempotent) ──────────────────────────────

create_service() {
  if [ -d "${SERVICE_DIR}" ]; then
    ok "Service directory ${SERVICE_DIR} already exists"
  else
    mkdir -p "${SERVICE_DIR}"
    info "Created service directory ${SERVICE_DIR}"
  fi

  # Write the run script (idempotent — always rewrites with current config)
  cat > "${SERVICE_DIR}/run" <<- RUNEOF
	#!/data/data/com.termux/files/usr/bin/bash
	# Chromium headless — managed by runit
	
	# Acquire wake lock so Android doesn't kill during sleep
	termux-wake-lock 2>/dev/null || true
	
	export PATH="${PREFIX}/bin:/system/bin:/system/xbin"
	export HOME="${HOME}"
	
	# Chromium headless flags
	CHROMIUM_USER_FLAGS="--headless --no-sandbox --disable-gpu \\
	  --remote-debugging-port=${DEBUG_PORT} --disable-dev-shm-usage \\
	  --disable-features=TranslateUI --lang=en-US"
	
	exec ${PREFIX}/lib/chromium/chromium-launcher.sh \\
	  --headless \\
	  --no-sandbox \\
	  --disable-gpu \\
	  --remote-debugging-port=${DEBUG_PORT} \\
	  --disable-dev-shm-usage \\
	  --disable-features=TranslateUI \\
	  --lang=en-US \\
	  2>&1
	RUNEOF

  chmod +x "${SERVICE_DIR}/run"
  ok "Service run script written at ${SERVICE_DIR}/run"
}

# ── step: ensure runsvdir is active ──────────────────────────────────────

ensure_runsvdir() {
  if ! pgrep -x runsvdir >/dev/null 2>&1; then
    info "runsvdir not running — starting it..."
    if command -v service-daemon >/dev/null 2>&1; then
      service-daemon start 2>/dev/null || true
    fi
    # If service-daemon didn't work, start runsvdir directly in background
    if ! pgrep -x runsvdir >/dev/null 2>&1; then
      nohup runsvdir "${PREFIX}/var/service" >/dev/null 2>&1 &
      sleep 1
    fi
  fi
  ok "runsvdir is active"
}

# ── step: start the service ──────────────────────────────────────────────

start_service() {
  export SVDIR="${PREFIX}/var/service"

  # Check current status
  local status
  status=$(sv status "${SERVICE_NAME}" 2>/dev/null || true)

  case "${status}" in
    run:*)
      ok "Service ${SERVICE_NAME} is already running"
      sv status "${SERVICE_NAME}"
      return 0
      ;;
    down:*)
      info "Service ${SERVICE_NAME} is down — starting..."
      sv up "${SERVICE_NAME}"
      ;;
    *)
      info "Starting ${SERVICE_NAME} for the first time..."
      sv up "${SERVICE_NAME}"
      ;;
  esac

  # Give it a moment to start
  sleep 2

  # Verify
  if sv status "${SERVICE_NAME}" 2>/dev/null | grep -q "^run:"; then
    ok "${SERVICE_NAME} started successfully"
    sv status "${SERVICE_NAME}"
  else
    err "${SERVICE_NAME} failed to start — check journal with: sv status ${SERVICE_NAME}"
  fi
}

# ── verify: check CDP endpoint ───────────────────────────────────────────

verify_cdp() {
  info "Verifying CDP endpoint at http://127.0.0.1:${DEBUG_PORT}/json/version..."
  sleep 2
  local response
  response=$(curl -sf "http://127.0.0.1:${DEBUG_PORT}/json/version" 2>/dev/null || true)

  if [ -n "${response}" ]; then
    local browser_version
    browser_version=$(echo "${response}" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('Browser','unknown'))" 2>/dev/null || echo "unknown")
    ok "CDP responding — Browser: ${browser_version}"
  else
    warn "CDP endpoint not yet reachable. The service may still be starting."
    warn "Check manually: curl -s http://127.0.0.1:${DEBUG_PORT}/json/version"
    warn "Check logs: tail -f ${SERVICE_DIR}/log/current (if logging enabled)"
  fi
}

# ── status command ───────────────────────────────────────────────────────

cmd_status() {
  export SVDIR="${PREFIX}/var/service"
  echo "── Service status ──────────────────────────────────"
  sv status "${SERVICE_NAME}" 2>/dev/null || echo "  (not created yet)"
  echo ""
  echo "── Chromium binary ─────────────────────────────────"
  if command -v chromium-browser >/dev/null 2>&1; then
    ls -la "$(command -v chromium-browser)"
  else
    echo "  (not installed)"
  fi
  echo ""
  echo "── Runsvdir ────────────────────────────────────────"
  pgrep -x runsvdir >/dev/null 2>&1 && echo "  running" || echo "  not running"
  echo ""
  echo "── CDP endpoint ────────────────────────────────────"
  curl -sf "http://127.0.0.1:${DEBUG_PORT}/json/version" 2>/dev/null \
    | python3 -c "import sys,json; d=json.load(sys.stdin); print('  Browser: '+d.get('Browser','?'))" 2>/dev/null \
    || echo "  (not reachable)"
}

# ── restart command ──────────────────────────────────────────────────────

cmd_restart() {
  export SVDIR="${PREFIX}/var/service"
  info "Restarting ${SERVICE_NAME}..."
  sv restart "${SERVICE_NAME}" 2>/dev/null || true
  sleep 2
  cmd_status
}

# ── main ─────────────────────────────────────────────────────────────────

main() {
  echo ""
  echo "╔══════════════════════════════════════════════════╗"
  echo "║   Chromium Headless Service Setup               ║"
  echo "╚══════════════════════════════════════════════════╝"
  echo ""

  case "${1:-}" in
    status)
      cmd_status
      ;;
    restart)
      cmd_restart
      ;;
    --help|-h|help)
      echo "Usage: $0 [status|restart]"
      echo ""
      echo "  (no args)  Install/setup Chromium and start the service"
      echo "  status     Show current service status"
      echo "  restart    Restart the service"
      exit 0
      ;;
    *)
      install_chromium
      create_service
      ensure_runsvdir
      start_service
      verify_cdp
      echo ""
      ok "Setup complete — Chromium headless running on port ${DEBUG_PORT}"
      echo ""
      cmd_status
      ;;
  esac
}

main "$@"
