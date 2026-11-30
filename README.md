# termux-agent-browser

Browser automation toolkit for AI agents running in Termux on Android.

[![Chromium](https://img.shields.io/badge/Chromium-149+-4285F4?logo=google-chrome)](https://chromium.org)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
[![Hermes](https://img.shields.io/badge/Hermes-compatible-6C5CE7)](https://hermes-agent.nousresearch.com)

## Problem Statement

AI agents like [Hermes Agent](https://hermes-agent.nousresearch.com) need browser
automation to navigate websites, fill forms, take screenshots, and extract
data. The standard tool for this is [agent-browser](https://github.com/vercel-labs/agent-browser)
by Vercel Labs — a fast native Rust CLI for browser automation.

The problem: agent-browser ships **pre-built binaries for Linux, macOS, and
Windows only**. There is no ARM64 Android (Termux) binary. The npm
postinstall script at `scripts/postinstall.js` tries to download a binary
matching the host platform, and Android/Termux isn't in its lookup table:

```
Error: No binary found for linux-arm64  (android)
Error: Unsupported platform: android-arm64
```

This repo fills that gap. It provides:

- A **patch** to add `target_os = "android"` support to upstream agent-browser's
  `#[cfg]` gates so it can discover Chromium on Termux
- **Quick-start CDP-only setup** — browser automation via raw Chrome DevTools
  Protocol without agent-browser (works immediately with Hermes)
- **Manual build guide** — step-by-step instructions to compile agent-browser
  from source on Termux using Rust
- **Chromium headless service** — runit-managed CDP endpoint for persistent
  browser sessions
- **Hermes configuration reference** — how to wire everything into Hermes Agent

## Architecture

```
┌─────────────────────────────────────────────────────────┐
│                   Hermes Agent                           │
│  browser tools (navigate, click, type, screenshot, ...)  │
│                                                          │
│  ┌─────────────────┐    ┌──────────────────────────────┐ │
│  │ Browser Tool     │    │ agent-browser (optional)     │ │
│  │ (built-in CDP)   │    │ Rust CLI — richer snapshots, │ │
│  │ connect via      │    │ click-by-ref, fill-by-ref,   │ │
│  │ cdp_url directly │    │ element queries, diffing     │ │
│  └────────┬─────────┘    └──────────────┬───────────────┘ │
└───────────┼──────────────────────────────┼─────────────────┘
            │                              │
            ▼                              ▼
┌─────────────────────────────────────────────┐
│         Chrome DevTools Protocol (CDP)       │
│              WebSocket :9222                  │
├─────────────────────────────────────────────┤
│         Chromium (headless)                  │
│         --remote-debugging-port=9222          │
└─────────────────────────────────────────────┘
```

**Two tiers:**

- **Tier 1 (CDP-only, recommended to start):** Hermes connects directly to
  Chromium's CDP endpoint. No agent-browser binary needed. Works with Hermes
  browser tools today.

- **Tier 2 (agent-browser):** Build agent-browser from source on Termux for
  its richer feature set — accessibility-tree snapshots, element references
  (`click @e2`, `fill @e3 "text"`), page diffing, and session state management.

## Prerequisites

- **Termux** on Android 13+ (ARM64)
- **Termux:X11 repo** added (required for the Chromium package):
  ```bash
  pkg install x11-repo
  ```
- **Chromium** (headless browser backend):
  ```bash
  bash scripts/setup-chromium.sh plan
  # Then, after reviewing the transaction, run: bash scripts/setup-chromium.sh install
  ```
- **Rust** (only needed for Tier 2 / agent-browser build):
  ```bash
  pkg install rust
  ```
- **Node.js** (only needed for Tier 2):
  ```bash
  pkg install nodejs
  ```

### Android Version Notes

| Aspect | Minimum | Recommended |
|---|---|---|
| Android version | 13 (API 33) | 14+ (API 34+) |
| RAM | 4 GB | 6 GB+ |
| Storage free | 2 GB | 4 GB+ |
| Chromium package | 120+ | 149+ |
| Rust | 1.75+ | 1.96+ |

Lower-RAM devices (3 GB or less) can still run the CDP service but may need
the memory tuning flags described in Troubleshooting.

## For Agents (Autonomous Installation)

If you're preparing browser automation on a Termux device, begin with the read-only plan. Installation requires a separate explicit command and confirmation after reviewing the APT simulation.

### Quick Setup (Tier 1: CDP-only, no build required)

```bash
# Clone this repo
cd ~
git clone -b flybrain-hermes-safe-cdp https://github.com/ramysaid721-sudo/termux-agent-browser.git
cd termux-agent-browser

# Read-only package plan first (default action; no install)
bash scripts/setup-chromium.sh plan

# Only after reviewing the simulated package transaction:
bash scripts/setup-chromium.sh install

# Verify CDP is running on loopback only
curl --fail --silent http://127.0.0.1:9222/json/version

# Stop the dedicated browser service when not needed
bash scripts/setup-chromium.sh stop

# Hermes persistent CDP config (optional):
# browser:
#   cdp_url: http://127.0.0.1:9222
#   cloud_provider: local
```

### Full Setup (Tier 2: agent-browser with richer features)

```bash
# Tier 1 must already be installed and tested.
bash scripts/setup-chromium.sh status

# Tier 2 is optional and should be attempted only after reviewing storage
# and memory headroom. Package installation is interactive.
pkg install rust nodejs-lts

# Build agent-browser from source (takes 5-15 minutes or longer on Android).
bash scripts/build-agent-browser.sh

# Verify installation
agent-browser --version
curl --fail --silent http://127.0.0.1:9222/json/version

# Configure Hermes (if using Hermes Agent)
# Add to ~/.hermes/config.yaml:
# browser:
#   cdp_url: http://127.0.0.1:9222
#   engine: auto
#   cloud_provider: local
```

### What Gets Installed

**Tier 1 (CDP-only):**
- Chromium headless browser running on port 9222
- runit-supervised Chromium service in a dedicated service root (while its manager is running)
- Basic browser automation via CDP

**Tier 2 (agent-browser):**
- Everything in Tier 1, plus:
- `agent-browser` CLI binary (built from source with Android patches)
- Accessibility-tree snapshots
- Element references (`click @e2`, `fill @e3 "text"`)
- Page diffing and session state management

### Verification Commands

After installation, run these to verify everything works:

```bash
# Check Chromium service
SVDIR="$PREFIX/var/service/flybrain-browser" sv status chromium-headless

# Check CDP endpoint
curl --fail --silent http://127.0.0.1:9222/json/version

# Check agent-browser (Tier 2 only)
agent-browser --version

# Test with Hermes (if using Hermes Agent)
hermes doctor
```

## Quick Start (Tier 1: CDP-Only)

This gets you browser automation working in under 5 minutes without building
anything. Hermes connects to Chromium directly via CDP.

### Step 0 — Inspect the phone first

After cloning this fork, run the read-only diagnostic script before installing Chromium or Rust:

```bash
bash scripts/device-diagnostics.sh
```

It reports Android version, CPU architecture, memory, free storage, Termux package state, and whether a local CDP endpoint already exists. It does not upload data or install packages.

### Step 1 — Install Chromium

```bash
pkg install x11-repo chromium
```

Verify the installation:

```bash
chromium-browser --version
# Chromium 149.0.7827.102
```

### Step 2 — Create the runit service

```bash
# Link the provided service into runsvdir
# Adjust the path to where you cloned this repo
ln -sf /path/to/termux-agent-browser/services/chromium \
       $PREFIX/var/service/chromium-headless
```

If you prefer to manage the service manually instead of using runit, start
Chromium directly:

```bash
mkdir -p ~/.config/chromium-headless
chromium-browser \
  --headless \
  --no-sandbox \
  --disable-gpu \
  --disable-dev-shm-usage \
  --remote-debugging-port=9222 \
  --user-data-dir=~/.config/chromium-headless \
  about:blank &
```

### Step 3 — Verify CDP is accessible

```bash
curl --fail --silent http://127.0.0.1:9222/json/version | python3 -m json.tool
```

A successful response returns JSON with browser version info:

```json
{
  "Browser": "Chromium/149.0.7827.102",
  "Protocol-Version": "1.3",
  "webSocketDebuggerUrl": "ws://localhost:9222/devtools/browser/..."
}
```

If connection is refused, see the "CDP connection failures" section in
Troubleshooting.

### Step 4 — Configure Hermes

Open `~/.hermes/config.yaml` and verify or add the following:

```yaml
browser:
  cdp_url: http://127.0.0.1:9222
  cloud_provider: local
  inactivity_timeout: 120
  command_timeout: 30
```

See [docs/hermes-config.md](docs/hermes-config.md) for the full reference.

### Step 5 — Verify Hermes connectivity

```bash
hermes doctor
```

Or, from inside a Hermes session, run a browser command:

```
navigate to https://example.com
snapshot
```

## Manual Build — agent-browser from source (Tier 2)

Build the full agent-browser CLI on Termux for richer browser automation
features (accessibility snapshots, element references, page diffing).

### Build from Source (recommended)

No pre-built release is currently published in this fork. Build locally using the checked patch and script instead.



If you prefer to build from source or need to customize the build:

### Overview

The upstream [vercel-labs/agent-browser](https://github.com/vercel-labs/agent-browser)
is a Rust project compiled via Cargo. It uses conditional compilation
(`#[cfg(target_os = "linux")]`) to detect Chromium paths, and those gates
don't include `target_os = "android"`. The patch in `patches/` adds Android
support to those gates.

### Step 1 — Install build dependencies

```bash
pkg install rust nodejs-lts
```

Verify:

```bash
rustc --version
# rustc 1.96.0 (...)
node --version
# v26.3.0
```

### Step 2 — Clone the upstream repo

```bash
cd
git clone https://github.com/vercel-labs/agent-browser
cd agent-browser
```

### Step 3 — Apply the Android patch

```bash
# If you cloned this repo, apply the patch from it:
git apply /path/to/termux-agent-browser/patches/agent-browser-android.patch
```

Or apply manually:

```bash
patch -p1 < /path/to/termux-agent-browser/patches/agent-browser-android.patch
```

### Step 4 — Build the Rust binary

```bash
cd cli
cargo build --release
```

This compiles the native binary. On ARM64 Termux the build takes 5-15 minutes
depending on device specs.

> **Tip:** If you are low on RAM, compile with LTO disabled:
> ```bash
> CARGO_PROFILE_RELEASE_LTO=false cargo build --release
> ```

### Step 5 — Install the binary

```bash
# Copy to a location in PATH
cp target/release/agent-browser $PREFIX/bin/
```

### Step 6 — Verify the installation

```bash
agent-browser --version
# agent-browser 0.29.1
agent-browser open example.com
agent-browser snapshot
```

See the upstream [agent-browser README](https://github.com/vercel-labs/agent-browser)
for full CLI usage.

## Hermes Configuration

The file [docs/hermes-config.md](docs/hermes-config.md) covers:

- Full Hermes config YAML reference
- Key field explanations (`cdp_url`, `engine`, `cloud_provider`, etc.)
- Starting Chrome/Chromium with CDP on different platforms
- Applying config changes (CLI session vs. Gateway)
- Diagnostic commands (`hermes doctor`, `hermes config check`, CDP curl test)

### Minimal Config

The only field you must set for local CDP browser automation is:

```yaml
browser:
  cdp_url: http://127.0.0.1:9222
  cloud_provider: local
```

Hermes reads its config at startup. After editing `~/.hermes/config.yaml`,
exit and restart your Hermes session.

## Project Structure

```
├── patches/
│   └── agent-browser-android.patch    # Rust #[cfg] gates for Android
├── scripts/
│   └── setup-chromium.sh              # Chromium headless service installer
├── services/
│   └── chromium/
│       ├── run                        # runit run script (CDP on :9222)
│       └── finish                     # runit finish script (cleanup)
├── docs/
│   └── hermes-config.md               # Hermes browser config reference
├── README.md                          # This file
├── LICENSE                            # Apache 2.0
└── .gitignore
```

## Upstream Android Support

The patch in [patches/agent-browser-android.patch](patches/agent-browser-android.patch)
adds native Android support to the upstream agent-browser project. The upstream
project targets Linux, macOS, and Windows with `#[cfg(target_os = "...")]`
attributes, so Chromium discovery fails on Termux.

The patch is minimal — each change widens a conditional compilation gate from:

```rust
#[cfg(target_os = "linux")]
```

to:

```rust
#[cfg(any(target_os = "linux", target_os = "android"))]
```

In five locations in `cli/src/native/cdp/chrome.rs`:

| Function | Purpose |
|---|---|
| `find_chrome()` | Linux binary search candidates (`chromium-browser`, `google-chrome`, etc.) |
| `get_chrome_user_data_dirs()` | User data directory resolution under `~/.config` |
| `build_puppeteer_binary_path()` (x2) | Puppeteer Chrome binary path + catch-all guard |
| `build_playwright_binary_path()` | Playwright Chromium binary path |

A corresponding upstream issue tracks this:
[https://github.com/vercel-labs/agent-browser/issues/1477](https://github.com/vercel-labs/agent-browser/issues/1477)

The patch is straightforward enough to submit as a PR — no Android-specific
code changes are needed, only the `#[cfg]` gates need widening.

## Troubleshooting

### Chromium service not running

**Symptom:** The agent fails with `Could not connect to Chromium`, `WebSocket
connection refused`, or `Target closed`. The service shows as `down` or in a
restart loop.

**Diagnostic:**

```bash
SVDIR="$PREFIX/var/service/flybrain-browser" SVDIR="$PREFIX/var/service/flybrain-browser" sv status chromium-headless
command -v chromium-browser && chromium-browser --version
ss -tlnp | grep 9222
```

**Common causes and fixes:**

- **Chromium not installed:**
  ```bash
  pkg install chromium
  ```

- **Stale lock files** from an unclean shutdown:
  ```bash
  rm -f ~/.config/chromium-headless/SingletonLock \
        ~/.config/chromium-headless/SingletonSocket \
        ~/.config/chromium-headless/SingletonCookie
  ```

- **Memory exhausted** on low-RAM devices:
  ```bash
  # The current runit service does not consume CHROMIUM_ARGS. Reduce other app load and
  # stop Chromium when not needed; do not add undocumented flags to the service.
  ```

- **Force a full restart:**
  ```bash
  SVDIR="$PREFIX/var/service/flybrain-browser" sv force-restart chromium-headless
  ```

### CDP connection failures

**Symptom:** `WebSocket connection failed`, `ERR_CONNECTION_REFUSED`,
`websocket: bad handshake`.

**Diagnostic:**

```bash
curl -s http://127.0.0.1:9222/json/version
pgrep -a chromium-browser
```

**Solutions:**

- Verify Chromium is actually listening on the expected port
- Start Chromium manually to see crash errors:
  ```bash
  chromium-browser --headless --no-sandbox --remote-debugging-address=127.0.0.1 --remote-debugging-port=9222 --user-data-dir="$HOME/.config/flybrain-chromium" about:blank
  ```
- Add a connection wait loop in your startup script:
  ```bash
  until curl -sf http://127.0.0.1:9222/json/version > /dev/null 2>&1; do
    sleep 1
  done
  ```

### "which" command not found

**Symptom:** Scripts fail with `which: command not found`. Tools invoked
during automation call `which` internally and fail if absent.

**Fix:**

```bash
pkg install which
```

### Rust LTO build slowness

**Symptom:** `cargo build` or `pip install` with Rust extensions takes
30+ minutes. On ARM64 Termux there are no prebuilt wheels.

**Solutions:**

```bash
# Disable LTO for faster builds
CARGO_PROFILE_RELEASE_LTO=false cargo build --release

# Or compile in debug mode for testing
cargo build
```

### Permission errors

**Symptom:** `Permission denied`, `EACCES`, service exits with code 111.

**Solutions:**

- Move user data to a writable location:
  ```bash
  export CHROMIUM_USER=$PREFIX/var/tmp/chromium-headless
  mkdir -p "$CHROMIUM_USER"
  ```

- Grant storage permissions (Android 11+):
  ```bash
  termux-setup-storage
  ```

### General diagnostics

```bash
echo "=== OS ===" && uname -a
echo "=== Termux ===" && termux-info 2>/dev/null || echo "termux-info not available"
echo "=== Memory ===" && free -h
echo "=== Chromium ===" && chromium-browser --version 2>/dev/null || echo "not found"
echo "=== Service status ===" && SVDIR="$PREFIX/var/service/flybrain-browser" sv status chromium-headless 2>/dev/null || echo "runit not configured"
echo "=== CDP endpoint ===" && curl -s http://127.0.0.1:9222/json/version 2>&1 || echo "CDP unreachable"
```

## License

Apache 2.0 — see [LICENSE](LICENSE).


## Security and installation notes

Before installing, read [docs/SECURITY_AND_SETUP.md](docs/SECURITY_AND_SETUP.md). The setup script uses a dedicated Chromium profile and binds CDP to 127.0.0.1 only. Do not expose port 9222 to a LAN or public network. Termux Chromium currently requires --no-sandbox, which reduces renderer isolation; keep this browser dedicated to automation and stop it when not in use. The build script uses this fork's actual patch path and aborts if the patch conflicts with upstream instead of silently skipping it.

The commands in this repository have not been executed on your phone. Installation and compatibility still require a local device check.
