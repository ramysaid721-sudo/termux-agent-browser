# FlyBrain Browser Adapter

A constrained local Chromium CDP adapter for the FlyBrain Termux runtime.

## Current capabilities

- List local Chromium page targets with bounded title and sanitized URL metadata.
- Read bounded visible page text from a selected, currently-discovered tab.
- Keep browser and page WebSocket endpoints internal; never print or return them.
- Use only loopback HTTP/WebSocket endpoints on the configured CDP port.
- Reject redirects, non-loopback endpoints, mismatched ports, malformed target IDs,
  unexpected URL fields, and oversized responses.
- Use a fixed, read-only JavaScript expression. Caller-supplied JavaScript is not accepted.

## Policy and audit boundary

`browser_toolset.py` exposes only page listing and visible-text reading through
mandatory policy and audit callbacks. Every toolset instance is bound to a
non-empty session ID. `policy_engine.py` provides short-lived, use-limited
session grants; reading text additionally requires an explicit target-ID
allowlist. Only trusted orchestration code may create grants after recording
user approval.

`audit_journal.py` provides a metadata-only SQLite journal with private
filesystem checks, append-only triggers, and a SHA-256 hash chain. Use a
pre-existing private directory (0700) and a journal file (0600), for example
`~/.config/flybrain/browser-audit.sqlite3`. The journal is tamper-evident,
not tamper-proof against an actor who can replace the database and schema.

The registry continues to declare browser operations with
`execution_enabled: false`. This PR does not connect the policy or journal to
the existing Worker/Bridge, does not create an approval user interface, and
does not enable autonomous execution.

See `TOOLSET_INTEGRATION.md` and `POLICY_AUDIT_INTEGRATION.md`.

## Existing browser safety limits

The adapter remains read-only and loopback-only. It does not navigate, click,
fill forms, submit data, execute caller-provided scripts, access cookies or
browser storage, download files, intercept network traffic, or manage browser
profiles. Page text may contain private content and must not be forwarded to
another service without explicit approval.

## Tests

```bash
cd flybrain-browser
python -m py_compile cdp_adapter.py test_cdp_adapter.py browser_toolset.py test_browser_toolset.py policy_engine.py test_policy_engine.py audit_journal.py test_audit_journal.py
python -m unittest -v test_cdp_adapter.py test_browser_toolset.py test_policy_engine.py test_audit_journal.py
```

Tests use synthetic inputs and temporary directories. They do not connect to
Chromium, inspect personal browser content, or modify the FlyBrain task DB.
