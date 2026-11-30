# FlyBrain Browser Adapter

The first adapter is intentionally read-only. It probes the identity of a local
Chromium DevTools Protocol (CDP) endpoint and verifies that the advertised
WebSocket endpoint is also loopback-only.

## Run on Termux

From the repository root:

```bash
python flybrain-browser/cdp_probe.py
```

Optional local host and port:

```bash
python flybrain-browser/cdp_probe.py --host 127.0.0.1 --port 9222
```

The output reports browser and protocol versions, but never prints the
browser-specific WebSocket URL/path because that path is a privileged session
capability.

## Safety properties

- Only 127.0.0.1, localhost, and ::1 are accepted.
- The HTTP request is fixed to /json/version.
- Environment HTTP proxies are disabled for the local probe.
- HTTP redirects are rejected.
- The response is bounded to 16 KiB and has a short timeout.
- The returned WebSocket endpoint must use ws://, a loopback host, and the
  same port as the HTTP endpoint.
- No page navigation, JavaScript execution, cookies, credentials, or browser
  profile data are accessed.
- No WebSocket connection is opened.

## Tests

```bash
cd flybrain-browser
python -m py_compile cdp_probe.py test_cdp_probe.py
python -m unittest -v test_cdp_probe.py
```

Tests use an ephemeral loopback HTTP server and synthetic CDP responses. They
do not require Chromium or contact external websites.

## Scope

This probe is not yet a browser automation agent and does not replace TinyFish
by itself. It is the verified local endpoint-discovery layer. The next browser
milestone is a constrained page-inspection adapter, followed by allowlisted
navigation and user-visible click/fill actions with fixture-based tests.

The GitHub Actions workflow is registered on the staging base branch and runs this test suite on Python 3.12 and 3.14 for pull requests.
