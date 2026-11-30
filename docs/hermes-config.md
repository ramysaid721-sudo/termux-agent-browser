# Hermes Browser Configuration

This document describes the Hermes configuration needed for browser automation
via Chrome DevTools Protocol (CDP).

## Config Snippet

Add or verify the following block in `~/.hermes/config.yaml`:

```yaml
browser:
  cdp_url: http://127.0.0.1:9222
  inactivity_timeout: 120
  command_timeout: 30
  record_sessions: false
  allow_private_urls: false
  engine: auto
  auto_local_for_private_urls: true
  dialog_policy: must_respond
  dialog_timeout_s: 300
  camofox:
    managed_persistence: false
    user_id: ''
    session_key: ''
    adopt_existing_tab: false
    rewrite_loopback_urls: false
    loopback_host_alias: host.docker.internal
  cloud_provider: local
  use_gateway: false
```

### Key Fields

| Field | Value | Purpose |
|---|---|---|
| `browser.cdp_url` | `http://127.0.0.1:9222` | Chrome DevTools Protocol endpoint — Hermes connects to an existing Chrome/Chromium instance here for browser automation (navigate, click, type, scroll, screenshot). |
| `browser.engine` | `auto` | Automatically selects the best available browser backend (local CDP / Camofox cloud / Browserbase). |
| `browser.auto_local_for_private_urls` | `true` | Routes `localhost`, `127.0.0.1`, and private-network URLs through the local CDP connection instead of a cloud browser — required for accessing local dev servers. |
| `browser.allow_private_urls` | `false` | When `false`, Hermes refuses to navigate to private/local addresses as a safety guard. Keep `false` unless you explicitly need it. |
| `browser.dialog_policy` | `must_respond` | How to handle browser dialogs (`alert`, `confirm`, `prompt`). `must_respond` auto-dismisses them so they don't block automation. |
| `browser.cloud_provider` | `local` | Which cloud browser provider to use (`local`, `browserbase`, `camofox`). Set to `local` when using a local CDP instance. |
| `browser.use_gateway` | `false` | Whether to proxy browser tool calls through the Hermes gateway. Keep `false` for local development. |

## Setting Up the CDP Browser

### Step 1 — Start Chrome/Chromium with CDP enabled

**On Linux (including Termux):**
```bash
google-chrome --remote-debugging-port=9222 --remote-debugging-address=127.0.0.1 &
```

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
