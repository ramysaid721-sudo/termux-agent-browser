# Hermes Browser Configuration

This document describes the Hermes configuration needed for browser automation
via Chrome DevTools Protocol (CDP).

## Config Snippet

Add or verify the following block in `~/.hermes/config.yaml`:

```yaml
browser:
  cdp_url: http://127.0.0.1:9222
  cloud_provider: local
  inactivity_timeout: 120
  command_timeout: 30
```

### Key Fields

| Field | Value | Purpose |
|---|---|---|
| `browser.cdp_url` | `http://127.0.0.1:9222` | Attaches Hermes to the already-running local Chromium CDP endpoint. |
| `browser.cloud_provider` | `local` | Keeps browser provider selection local; the configured CDP endpoint takes precedence over automatic local launch. |
| `browser.inactivity_timeout` | `120` | Reaps an idle browser session after 120 seconds. |
| `browser.command_timeout` | `30` | Base timeout for local browser startup. |

This is intentionally a minimal configuration aligned with the current Hermes browser settings. Do not copy old keys such as `record_sessions`, `dialog_policy`, or the old Camofox block from historical examples. If you want a one-session connection instead of a persistent setting, start Hermes in the Termux CLI and use `/browser connect`; the current Hermes command defaults to `http://127.0.0.1:9222`.

## Setting Up the CDP Browser

### Step 1 — Start Chrome/Chromium with CDP enabled

**On Termux (recommended):** use the dedicated service rather than launching a second browser process:

```bash
bash scripts/setup-chromium.sh start
```

The service uses the dedicated profile at `~/.config/flybrain-chromium` and binds CDP to `127.0.0.1`. Do not launch a second Chromium process against that profile.

**On macOS:**
```bash
/Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome --remote-debugging-port=9222 &
```

**On Windows:**
```powershell
"C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222
```

### Step 2 — Verify CDP is accessible

```bash
curl http://127.0.0.1:9222/json/version
```

A successful response returns JSON with browser version info. If the
connection is refused, Chrome is not running with the CDP flag.

### Step 3 — (Optional) Launch Chrome from Hermes

Inside a Hermes session, use the `/browser` slash command to open a CDP
browser connection on demand.

## Applying Config Changes

After editing `~/.hermes/config.yaml`:

### For CLI sessions
Simply exit Hermes and start a new session — config is read at startup.

### For the Gateway (messaging platforms)

Restart the gateway for config changes to take effect:

```bash
hermes gateway restart
```

Or, from within a gateway session, type:

```
/restart
```

### Quick verification

```bash
hermes config check
```

This scans your config for missing or outdated fields against the current
Hermes version.

## Diagnostic Commands

```bash
# Show current config (browser section)
hermes config | grep -A 20 '^browser:'

# Open config in editor
hermes config edit

# Full health check
hermes doctor

# CDP connectivity test
curl -s http://127.0.0.1:9222/json/version | python3 -m json.tool
```


## Security note

CDP is a privileged control interface. Bind it to loopback (127.0.0.1) only and use a dedicated automation profile. Never expose port 9222 to a LAN, public tunnel, or untrusted process. See [SECURITY_AND_SETUP.md](SECURITY_AND_SETUP.md).
