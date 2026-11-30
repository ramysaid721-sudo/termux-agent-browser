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
    # Simulate a device where x11-repo is not yet enabled.
    printf 'termux-tools/1.0\n'
    ;;
  install|update)
    exit 0
    ;;
  *)
    exit 2
    ;;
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
grep -q 'read-only package plan' "$TMP/plan.out"
grep -q '^pkg list-installed$' "$CALL_LOG"
if grep -Eq '^pkg (install|update)|^apt-get ' "$CALL_LOG"; then
  echo "FAIL: read-only plan attempted a package mutation or transaction simulation" >&2
  exit 1
fi

# Explicit install must stop at the confirmation gate unless the exact word INSTALL is entered.
: > "$CALL_LOG"
if printf 'NO\n' | bash "$ROOT/scripts/setup-chromium.sh" install > "$TMP/install.out" 2>&1; then
  echo "FAIL: installation continued after a negative confirmation" >&2
  exit 1
fi
grep -q '^pkg install x11-repo$' "$CALL_LOG"
grep -q '^pkg update$' "$CALL_LOG"
grep -q '^apt-get -s install chromium termux-services curl$' "$CALL_LOG"
if grep -q '^pkg install chromium ' "$CALL_LOG"; then
  echo "FAIL: Chromium was installed without explicit INSTALL confirmation" >&2
  exit 1
fi
[ ! -e "$PREFIX/var/service/flybrain-browser" ] ||
  { echo "FAIL: service files were created after cancelled installation" >&2; exit 1; }

echo "PASS: read-only plan and explicit-install confirmation gate"
