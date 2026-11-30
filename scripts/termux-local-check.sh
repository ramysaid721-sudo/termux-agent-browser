#!/data/data/com.termux/files/usr/bin/bash
# No-install local verification for the Termux integration branch.
# Runs Bash syntax checks, mocked installer approval tests, and static safety checks.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

pass() { printf '[PASS] %s\n' "$*"; }
fail() { printf '[FAIL] %s\n' "$*" >&2; exit 1; }

for file in \
  scripts/device-diagnostics.sh \
  scripts/setup-chromium.sh \
  scripts/build-agent-browser.sh \
  services/chromium/run \
  services/chromium/finish \
  tests/test_setup_chromium.sh \
  scripts/termux-local-check.sh
do
  [ -f "$file" ] || fail "Missing expected file: $file"
  bash -n "$file" || fail "Bash syntax error: $file"
done
pass "Bash syntax checks"

bash tests/test_setup_chromium.sh
pass "Installer approval-gate regression tests"

grep -q 'HOST="127.0.0.1"' services/chromium/run ||
  fail "Chromium CDP bind is not pinned to loopback"
grep -q 'USER_DATA="${HOME}/.config/flybrain-chromium"' services/chromium/run ||
  fail "Dedicated profile path is missing"
grep -q 'chmod 700 "$USER_DATA"' services/chromium/run ||
  fail "Dedicated profile permissions are not restricted"
grep -q -- '--no-sandbox' services/chromium/run ||
  fail "Expected Termux Chromium launch flag is missing"
# Split the forbidden literal so this checker does not match itself.
FORBIDDEN_CDP_BIND='--remote-debugging-address=0.0.'
FORBIDDEN_CDP_BIND+='0.0'
if grep -R -F -- "$FORBIDDEN_CDP_BIND" scripts services >/dev/null 2>&1; then
  fail "Found a non-loopback CDP bind"
fi
if grep -q 'rm -f' services/chromium/finish; then
  fail "Shutdown hook must not delete profile files"
fi
pass "Static CDP and profile safety checks"

printf '\nAll local checks passed. No packages were installed and no services were started.\n'
