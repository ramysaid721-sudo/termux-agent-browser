#!/data/data/com.termux/files/usr/bin/bash
# Build the Android-patched agent-browser from source.
# Does not overwrite a non-symlink executable already installed in PREFIX/bin.

set -euo pipefail

REPO_URL="https://github.com/vercel-labs/agent-browser.git"
SRC_DIR="${HOME}/.cache/termux-agent-browser/upstream"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PATCH_FILE="${SCRIPT_DIR}/../patches/agent-browser-android.patch"
INSTALL_DIR="${HOME}/.local/bin"
BIN_NAME="agent-browser"
TARGET="${INSTALL_DIR}/${BIN_NAME}"
PREFIX_BIN="${PREFIX:?Run this inside Termux}/bin"
LINK="${PREFIX_BIN}/${BIN_NAME}"

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
for cmd in cargo rustc git; do command -v "$cmd" >/dev/null 2>&1 || die "Missing dependency: $cmd"; done
[ -f "$PATCH_FILE" ] || die "Android patch not found: $PATCH_FILE"

mkdir -p "$(dirname "$SRC_DIR")" "$INSTALL_DIR" "$PREFIX_BIN"
if [ -d "${SRC_DIR}/.git" ]; then
  git -C "$SRC_DIR" fetch origin
  git -C "$SRC_DIR" pull --ff-only --autostash origin main
else
  git clone "$REPO_URL" "$SRC_DIR"
fi

if git -C "$SRC_DIR" apply --check "$PATCH_FILE" >/dev/null 2>&1; then
  git -C "$SRC_DIR" apply "$PATCH_FILE"
elif git -C "$SRC_DIR" apply --reverse --check "$PATCH_FILE" >/dev/null 2>&1; then
  printf 'Android patch is already applied.\n'
else
  die "Android patch no longer applies cleanly to the fetched upstream revision. No build was attempted."
fi

cd "$SRC_DIR/cli"
CARGO_PROFILE_RELEASE_LTO="${CARGO_PROFILE_RELEASE_LTO:-false}" cargo build --release
BUILT="${SRC_DIR}/cli/target/release/${BIN_NAME}"
[ -x "$BUILT" ] || die "Build output missing or not executable: $BUILT"

install -m 0755 "$BUILT" "$TARGET"
if [ -L "$LINK" ]; then
  ln -sfn "$TARGET" "$LINK"
elif [ -e "$LINK" ]; then
  die "${LINK} already exists and is not a symlink. It was not overwritten."
else
  ln -s "$TARGET" "$LINK"
fi

printf 'Installed: %s\n' "$TARGET"
"$LINK" --version
