#!/usr/bin/env python3
"""Read-only, loopback-only Chromium CDP identity probe for FlyBrain."""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from urllib.parse import urlsplit

ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1"}
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9222
REQUEST_TIMEOUT = 3
MAX_RESPONSE_BYTES = 16 * 1024


class ProbeError(RuntimeError):
    """A safe, user-displayable probe failure."""


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ProbeError("CDP endpoint redirects are not allowed")


def _validate_host_port(host: str, port: int) -> None:
    if host not in ALLOWED_HOSTS:
        raise ProbeError("CDP host must be a loopback address")
    if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
        raise ProbeError("CDP port must be between 1024 and 65535")


def _validate_websocket(value: object, expected_port: int) -> str:
    if not isinstance(value, str):
        raise ProbeError("CDP response has no valid WebSocket endpoint")
    parsed = urlsplit(value)
    if parsed.scheme != "ws" or parsed.hostname not in ALLOWED_HOSTS:
        raise ProbeError("CDP WebSocket endpoint is not loopback-only")
    if parsed.port != expected_port:
        raise ProbeError("CDP WebSocket endpoint port does not match")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ProbeError("CDP WebSocket endpoint contains unexpected URL fields")
    if not parsed.path.startswith("/devtools/browser/") or len(parsed.path) <= len("/devtools/browser/"):
        raise ProbeError("CDP WebSocket endpoint path is invalid")
    # Never return or log the browser-specific WebSocket path/token.
    return parsed.hostname


def probe(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> dict:
    _validate_host_port(host, port)
    authority = f"[{host}]" if host == "::1" else host
    url = f"http://{authority}:{port}/json/version"
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "Connection": "close"},
        method="GET",
    )
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        NoRedirectHandler(),
    )
    try:
        with opener.open(request, timeout=REQUEST_TIMEOUT) as response:
            if response.status != 200:
                raise ProbeError("CDP endpoint returned an unexpected status")
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except ProbeError:
        raise
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ProbeError("CDP endpoint is unavailable") from None

    if len(raw) > MAX_RESPONSE_BYTES:
        raise ProbeError("CDP response exceeds the size limit")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ProbeError("CDP response is not valid JSON") from None
    if not isinstance(data, dict):
        raise ProbeError("CDP response must be a JSON object")

    browser = data.get("Browser")
    protocol = data.get("Protocol-Version")
    if not isinstance(browser, str) or len(browser) > 120:
        raise ProbeError("CDP response has no valid browser identity")
    if not isinstance(protocol, str) or len(protocol) > 40:
        raise ProbeError("CDP response has no valid protocol version")
    ws_host = _validate_websocket(data.get("webSocketDebuggerUrl"), port)

    return {
        "ok": True,
        "service": "chromium-cdp",
        "browser": browser,
        "protocol_version": protocol,
        "endpoint_host": host,
        "endpoint_port": port,
        "websocket_host": ws_host,
        "websocket_available": True,
        "websocket_url_redacted": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only local Chromium CDP probe")
    parser.add_argument("--host", choices=sorted(ALLOWED_HOSTS), default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    try:
        result = probe(args.host, args.port)
    except ProbeError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
