#!/data/data/com.termux/files/usr/bin/bash
# Read-only FlyBrain Termux doctor.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
PYTHON_BIN="${PYTHON:-python}"
command -v "$PYTHON_BIN" >/dev/null 2>&1 || {
  printf 'ERROR: Python is not available in PATH.\n' >&2
  exit 127
}
exec "$PYTHON_BIN" "$REPO_ROOT/flybrain-termux/runtime_inventory.py" --pretty
