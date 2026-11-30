#!/usr/bin/env bash
# Host-side regression tests for the review-first Termux installer.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/bin" "$TMP/home" "$TMP/prefix"

cat > "$TMP/bin/pkg" <<'PKG'
#!/usr/bin/env bash
printf 'pkg %s\n' "$*" >> "$CALL_LOG"
case "${1:-}" in
  list-installed)
    if [ "${X11_ENABLED:-0}" = "1" ]; then
      printf 'x11-repo/1.0\n'
    else
      printf 'termux-tools/1.0\n'
    fi
    ;;
  install|update) exit 0 ;;
  *) exit 2 ;;
esac
PKG

cat > "$TMP/bin/apt-get" <<'APT'
#!/usr/bin/env bash
printf 'apt-get %s\n' "$*" >> "$CALL_LOG"
[ "${1:-}" = "-s" ] || exit 3
exit 0
APT

chmod +x "$TMP/bin/pkg" "$TMP/bin/apt-get"
export CALL_LOG="$TMP/calls.log"
export PREFIX="$TMP/prefix"
export HOME="$TMP/home"
export PATH="$TMP/bin:$PATH"

# Default/read-only plan must not install, update, or invoke apt-get when X11 repo is absent.
bash "$ROOT/scripts/setup-chromium.sh" plan > "$TMP/plan.out"
grep -q 'Chromium/CDP package plan (read-only)' "$TMP/plan.out"
grep -q '^pkg list-installed$' "$CALL_LOG"
if grep -Eq '^pkg (install|update)|^apt-get ' "$CALL_LOG"; then
  echo "FAIL: read-only plan attempted a package mutation or transaction simulation" >&2
  exit 1
fi

# Declining the separate X11-repo gate must not mutate packages.
: > "$CALL_LOG"
if printf 'NO\n' | bash "$ROOT/scripts/setup-chromium.sh" install > "$TMP/no-x11.out" 2>&1; then
  echo "FAIL: X11 repository setup continued after negative confirmation" >&2
  exit 1
fi
if grep -Eq '^pkg (install|update)|^apt-get ' "$CALL_LOG"; then
  echo "FAIL: X11 repository was modified without INSTALL_X11 confirmation" >&2
  exit 1
fi

# Explicitly enabling X11 may install only x11-repo; Chromium must wait for a later plan and approval.
: > "$CALL_LOG"
if printf 'INSTALL_X11\n' | bash "$ROOT/scripts/setup-chromium.sh" install > "$TMP/x11.out" 2>&1; then
  :
else
  echo "FAIL: X11 setup should finish after enabling the repository" >&2
  exit 1
fi
grep -q '^pkg install x11-repo$' "$CALL_LOG"
grep -q '^pkg update$' "$CALL_LOG"
if grep -q '^pkg install chromium ' "$CALL_LOG"; then
  echo "FAIL: Chromium was installed before its transaction was reviewed" >&2
  exit 1
fi
grep -q 'No Chromium or service package has been installed' "$TMP/x11.out"

# With X11 enabled, declining the final transaction must not install Chromium.
export X11_ENABLED=1
: > "$CALL_LOG"
if printf 'NO\n' | bash "$ROOT/scripts/setup-chromium.sh" install > "$TMP/no-chromium.out" 2>&1; then
  echo "FAIL: Chromium install continued after negative confirmation" >&2
  exit 1
fi
grep -q '^apt-get -s install chromium termux-services curl$' "$CALL_LOG"
if grep -q '^pkg install chromium ' "$CALL_LOG"; then
  echo "FAIL: Chromium was installed without explicit INSTALL confirmation" >&2
  exit 1
fi
[ ! -e "$PREFIX/var/service/flybrain-browser" ] ||
  { echo "FAIL: service files were created after cancelled installation" >&2; exit 1; }

echo "PASS: read-only plan, separate X11 gate, and explicit Chromium confirmation"
