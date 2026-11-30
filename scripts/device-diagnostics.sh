#!/data/data/com.termux/files/usr/bin/bash
# Read-only device and Termux diagnostics. Does not upload or modify device data.
set -u

section() { printf '\n=== %s ===\n' "$1"; }
section "Android"
printf 'Release: '; getprop ro.build.version.release 2>/dev/null || true
printf 'SDK: '; getprop ro.build.version.sdk 2>/dev/null || true
printf 'Manufacturer: '; getprop ro.product.manufacturer 2>/dev/null || true
printf 'Model: '; getprop ro.product.model 2>/dev/null || true

section "Architecture and CPU"
uname -m
printf 'CPU cores: '; nproc 2>/dev/null || grep -c '^processor' /proc/cpuinfo 2>/dev/null || true

section "Memory (reported by Android kernel)"
grep -E '^(MemTotal|MemAvailable|SwapTotal|SwapFree):' /proc/meminfo 2>/dev/null || true

section "Storage"
df -h "$HOME" 2>/dev/null || true

section "Termux and relevant packages"
if command -v termux-info >/dev/null 2>&1; then termux-info 2>/dev/null | head -n 35; else echo "termux-info not installed"; fi
if command -v pkg >/dev/null 2>&1; then
  pkg list-installed 2>/dev/null | grep -E '^(termux-services|x11-repo|chromium|rust|nodejs|git|python)/' || true
else
  echo "pkg not found; this shell may not be Termux"
fi

section "Existing browser endpoint"
if command -v curl >/dev/null 2>&1; then
  curl --max-time 2 --fail --silent http://127.0.0.1:9222/json/version || echo "No local CDP service detected"
else
  echo "curl not installed"
fi
printf '\nDiagnostics complete. No data was uploaded.\n'
