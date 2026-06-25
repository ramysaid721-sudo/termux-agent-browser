#!/usr/bin/env bash
#
# build-agent-browser.sh
#
# Clones vercel-labs/agent-browser, applies Android compatibility patches,
# builds the Rust release binary, installs it to ~/.hermes/agent-browser/,
# and creates a symlink in $PREFIX/bin.
#
# Idempotent — safe to run repeatedly.
# Requires: cargo, rustc, git, patch utils.

set -euo pipefail

# --- Config ---------------------------------------------------------------
REPO_URL="https://github.com/vercel-labs/agent-browser"
SRC_DIR="$HOME/.hermes/agent-browser-src"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PATCH_FILE="$SCRIPT_DIR/../patches/android-chrome-cfg.patch"
INSTALL_DIR="$HOME/.hermes/agent-browser"
BIN_NAME="agent-browser"
PREFIX_BIN="/data/data/com.termux/files/usr/bin"

# --- Preliminaries --------------------------------------------------------
echo "==> build-agent-browser.sh"

for cmd in cargo rustc git; do
    if ! command -v "$cmd" &>/dev/null; then
        echo "ERROR: '$cmd' not found in PATH. Install it first." >&2
        exit 1
    fi
done

if [[ ! -f "$PATCH_FILE" ]]; then
    echo "ERROR: Patch file not found at $PATCH_FILE" >&2
    exit 1
fi

# --- Step 1: Clone / pull source -----------------------------------------
echo "==> Step 1: Fetch source from $REPO_URL"
if [[ -d "$SRC_DIR/.git" ]]; then
    echo "    Repo exists, pulling latest (autostash local changes)..."
    cd "$SRC_DIR"
    # --autostash: stash local mods, pull, pop — handles local patch changes
    git pull --ff-only --autostash origin main
else
    echo "    Cloning into $SRC_DIR..."
    git clone "$REPO_URL" "$SRC_DIR"
fi

# --- Step 2: Apply Android patch -----------------------------------------
echo "==> Step 2: Apply Android compatibility patch"
cd "$SRC_DIR"

# git apply --check exits 0 if patch would apply cleanly, non-0 if already applied
if git apply --check "$PATCH_FILE" &>/dev/null; then
    echo "    Applying patch..."
    git apply "$PATCH_FILE"
    echo "    Patch applied successfully."
else
    echo "    Patch already applied (or conflicts), skipping."
fi

# --- Step 3: Build release binary ----------------------------------------
echo "==> Step 3: Build release binary (cargo build --release)..."
cd "$SRC_DIR/cli"

cargo build --release
echo "    Build complete."

# Verify binary exists
BUILT_BIN="$SRC_DIR/cli/target/release/$BIN_NAME"
if [[ ! -f "$BUILT_BIN" ]]; then
    echo "ERROR: Built binary not found at $BUILT_BIN" >&2
    exit 1
fi

# --- Step 4: Install binary ----------------------------------------------
echo "==> Step 4: Install binary to $INSTALL_DIR"
mkdir -p "$INSTALL_DIR"

if [[ -f "$INSTALL_DIR/$BIN_NAME" ]]; then
    OLD_SUM="$(sha256sum "$INSTALL_DIR/$BIN_NAME" | cut -d' ' -f1)"
    NEW_SUM="$(sha256sum "$BUILT_BIN" | cut -d' ' -f1)"
    if [[ "$OLD_SUM" == "$NEW_SUM" ]]; then
        echo "    Binary unchanged, skipping copy."
    else
        cp "$BUILT_BIN" "$INSTALL_DIR/$BIN_NAME"
        echo "    Binary updated."
    fi
else
    cp "$BUILT_BIN" "$INSTALL_DIR/$BIN_NAME"
    echo "    Binary installed."
fi
chmod +x "$INSTALL_DIR/$BIN_NAME"

# --- Step 5: Create symlink in $PREFIX/bin --------------------------------
echo "==> Step 5: Create symlink in $PREFIX_BIN"
mkdir -p "$PREFIX_BIN"
TARGET_LINK="$PREFIX_BIN/$BIN_NAME"

if [[ -L "$TARGET_LINK" ]]; then
    CURRENT_TARGET="$(readlink "$TARGET_LINK")"
    if [[ "$CURRENT_TARGET" == "$INSTALL_DIR/$BIN_NAME" ]]; then
        echo "    Symlink already correct, skipping."
    else
        echo "    Updating symlink: $TARGET_LINK -> $INSTALL_DIR/$BIN_NAME"
        ln -sf "$INSTALL_DIR/$BIN_NAME" "$TARGET_LINK"
    fi
elif [[ -e "$TARGET_LINK" ]]; then
    echo "    WARNING: $TARGET_LINK exists and is not a symlink. Removing and re-creating." >&2
    rm -f "$TARGET_LINK"
    ln -s "$INSTALL_DIR/$BIN_NAME" "$TARGET_LINK"
else
    ln -s "$INSTALL_DIR/$BIN_NAME" "$TARGET_LINK"
    echo "    Symlink created."
fi

echo ""
echo "==> Done! agent-browser installed:"
echo "    Binary: $INSTALL_DIR/$BIN_NAME"
echo "    Symlink: $TARGET_LINK -> $INSTALL_DIR/$BIN_NAME"
echo "    Version: $("$TARGET_LINK" --version 2>/dev/null || echo "unknown")"
