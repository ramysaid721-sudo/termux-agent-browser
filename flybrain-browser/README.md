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

## Run from the repository root

List tabs:

    python flybrain-browser/cdp_adapter.py list

Read visible text from a tab ID returned by the list command:

    python flybrain-browser/cdp_adapter.py text --target-id TARGET_ID

The default endpoint is 127.0.0.1:9222. Optional host and port flags are
restricted to loopback hosts and valid local debugging ports.

The runtime requires the already-installed Python websocket-client package
for page-text extraction. Listing tabs uses the Python standard library only.
No package installation is performed by this adapter.

## Security boundary

This milestone is deliberately read-only. It does not navigate, click, fill
forms, submit data, execute caller-provided scripts, access cookies or browser
storage, download files, intercept network traffic, or manage browser profiles.
Page text is returned to the local caller and may contain private page content;
review it before sharing it with another service.

WebSocket URLs contain privileged browser-session capabilities. They are
validated and held only in process memory; they are not included in output,
logs, or error messages. The adapter must remain local and must not expose
Chromium's CDP port to a LAN or public network.

## Policy-gated tool boundary

`browser_toolset.py` exposes only page listing and visible-text reading through mandatory injected policy and audit callbacks. Authorization must return the literal boolean `True`; missing callbacks, denials, policy errors, or audit failures stop execution. Audit records exclude page text, titles, URLs, and CDP endpoints. The registry declares both operations non-autonomous and keeps `execution_enabled` false until a real orchestrator supplies the policy gate and durable audit journal. See `TOOLSET_INTEGRATION.md`.

## Tests

    cd flybrain-browser
    python -m py_compile cdp_adapter.py test_cdp_adapter.py browser_toolset.py test_browser_toolset.py
    python -m unittest -v test_cdp_adapter.py test_browser_toolset.py

Tests use mocked CDP discovery and a synthetic WebSocket client. They do not
connect to the user's phone, launch Chromium, contact external websites, or
modify browser state.

## Next controlled milestones

1. Add navigation behind an explicit destination/host policy.
2. Add element discovery and user-approved click/fill operations.
3. Connect these bounded actions to the FlyBrain policy gate and audit journal.

Each milestone requires independent tests and policy review before it is
enabled for autonomous operation.
