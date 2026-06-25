# Hermes Agent — Browser CDP Override Integration

## Overview

Hermes's `browser_tool.py` includes a **CDP override** mechanism that allows
direct connection to a remote Chrome DevTools Protocol (CDP) endpoint, bypassing
both the Browserbase cloud backend and the local headless Chromium launcher.

This is useful when you already have a running Chromium instance with remote
debugging enabled (e.g., on an Android device via Termux, or a dedicated
browser machine), and you want Hermes to drive that browser directly instead
of spinning up its own.

## How It Works

The CDP override is implemented as a three-point patch in `browser_tool.py`:

1.  **Read the override** (line 1922):
    ```python
    cdp_override = _get_cdp_override()
    ```

2.  **Skip the Termux `agent-browser` install check** (line 1931):
    ```python
    if not cdp_override and _requires_real_termux_browser_install(browser_cmd):
    ```
    When a CDP override is set, this check is skipped — we don't need
    `agent-browser` installed locally because we're connecting to a remote
    browser.

3.  **Skip the "no Chrome binary" fast-fail** (line 1939):
    ```python
    if not cdp_override and _is_local_mode() and not _chromium_installed() and _get_browser_engine() != "lightpanda":
    ```
    This normally blocks browser commands when Chrome is not found on disk.
    When a CDP override is active, we skip this check because the remote
    endpoint provides the browser runtime.

### The `_get_cdp_override()` Function

Located at line 284 of `browser_tool.py`:

```python
def _get_cdp_override() -> str:
```

Returns a normalized CDP WebSocket URL, or empty string `""` when no override
is configured. Precedence:

1. **`BROWSER_CDP_URL`** environment variable (live override — takes effect
   immediately, no restart needed)
2. **`browser.cdp_url`** in `config.yaml` (persistent config)

When either is set, the browser tool:
- Skips the Browserbase session creation (cloud mode)
- Skips the local headless Chromium launcher (local mode)
- Connects directly to the supplied CDP endpoint
- Bypasses the Termux `agent-browser` installation requirement
- Bypasses the "no Chrome binary" error check

## Configuration

### Option A: Environment Variable (Live Override)

```bash
export BROWSER_CDP_URL="ws://192.168.1.100:9222/devtools/browser/..."
```

This takes effect immediately — no Hermes restart needed. Useful for
interactive use (e.g., via the `/browser connect` internal command).

### Option B: config.yaml (Persistent)

```yaml
browser:
  cdp_url: "ws://192.168.1.100:9222/devtools/browser/..."
```

Requires a Hermes restart to take effect.

## CDP Override Resolution

The `_resolve_cdp_override()` helper normalizes the URL by stripping trailing
whitespace and resolving any supported scheme variations. The result is a
valid WebSocket URL passed directly to `agent-browser --cdp <url>`.

## Patch Points Summary

| Location | Line | What Changed | Why |
|---|---|---|---|
| `_run_agent_browser_command` | 1922 | `cdp_override = _get_cdp_override()` | Read override early, before any environment checks |
| `_run_agent_browser_command` | 1931 | `if not cdp_override and _requires_real_termux_browser_install(...)` | Skip Termux install gates when connecting remotely |
| `_run_agent_browser_command` | 1939 | `if not cdp_override and _is_local_mode() and not _chromium_installed() ...` | Skip Chrome presence check when using remote CDP |

> **Note:** `_is_local_mode()` (line 614) already returns `False` when
> `_get_cdp_override()` is truthy (it checks `_get_cdp_override()` internally).
> The explicit `if not cdp_override` guard on lines 1931 and 1939 is a
> belt-and-suspenders pattern that also makes the code's intent clearer to
> future readers.

## Use Case: Termux + Remote Browser

The primary motivation for this patch is running Hermes inside Termux on an
Android device while controlling a browser that runs outside the Termux sandbox
(e.g., Termux:Float's WebView, or a Chromium instance on the same network).

Without the CDP override, Hermes in Termux would fail with:
```
Local browser automation on Termux cannot rely on the bare npx fallback.
Install agent-browser explicitly first: npm install -g agent-browser && agent-browser install
```

With `BROWSER_CDP_URL` set, this check is bypassed and the remote CDP endpoint
is used directly — no local Chromium or `agent-browser` install is required.

## Verification

To confirm the CDP override is active, check Hermes's logs:

```
[2026-06-25 12:34:56] browser_tool: CDP override active, connecting to ws://192.168.1.100:9222/...
```

Or run a simple browser command — it should succeed without trying to install
Chrome locally.
