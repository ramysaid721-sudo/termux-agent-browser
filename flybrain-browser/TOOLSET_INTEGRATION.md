# Read-only browser tool boundary

`browser_toolset.py` wraps the local Chromium CDP adapter with an explicit
policy and audit boundary. It exposes only:

- `browser.chromium.list_pages`
- `browser.chromium.read_page_text`

Both operations are marked non-autonomous and require an injected policy
callback that returns the literal boolean `True`. There is no permissive
fallback. The audit callback is also mandatory; failure to record the start
of an operation prevents the adapter call.

Audit records contain timestamps, capability IDs, outcomes, and (for a page
read) the selected target ID. They intentionally exclude page text, titles,
URLs, cookies, credentials, and CDP WebSocket endpoints.

## Integration contract

The future orchestrator must supply:

1. A policy callback that checks the active user/session, selected browser
   scope, requested capability, and current approval state.
2. A durable audit callback that writes to the approved audit journal.
3. A browser profile isolated from personal browsing data.

The module does not invent or implement a policy engine, persistent journal,
cloud relay, worker integration, navigation, clicking, or form submission.
Those are separate milestones. Do not pass these callbacks to untrusted code.

## Local smoke usage

```python
from browser_toolset import BrowserReadOnlyToolset

tools = BrowserReadOnlyToolset(
    policy_gate=your_policy_gate,
    audit_log=your_audit_writer,
)
pages = tools.list_pages()
```

The callbacks are required. `your_policy_gate` must return `True` only after
checking the explicit browser-read permission. `your_audit_writer` must persist
metadata-only events. Never log returned page text.

## Tests

```bash
cd flybrain-browser
python -m py_compile cdp_adapter.py test_cdp_adapter.py browser_toolset.py test_browser_toolset.py
python -m unittest -v test_cdp_adapter.py test_browser_toolset.py
```

Tests use fake adapters and callbacks. They do not connect to Chromium, read
real pages, or modify browser state.
