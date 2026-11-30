#!/usr/bin/env python3
"""Constrained, read-only Chromium CDP adapter for FlyBrain on Termux.

Only exposes page listing and bounded visible-text extraction. It does not
navigate, click, fill forms, execute caller-supplied JavaScript, access cookies,
inspect storage, download files, or expose CDP WebSocket capabilities.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit, urlunsplit

ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1"}
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9222
HTTP_TIMEOUT = 3
WS_TIMEOUT = 3
MAX_HTTP_BYTES = 64 * 1024
MAX_WS_BYTES = 256 * 1024
MAX_TARGETS = 100
MAX_TEXT_CHARS = 32 * 1024
MAX_TITLE_CHARS = 300
MAX_URL_CHARS = 1000
TARGET_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")

# Constant source only. No caller-supplied JavaScript is accepted.
_VISIBLE_TEXT_EXPRESSION = "document.body ? document.body.innerText : ''"


class AdapterError(RuntimeError):
    """Safe error suitable for user display; never contains endpoint secrets."""


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise AdapterError("CDP HTTP redirects are not allowed")


def _validate_host_port(host: str, port: int) -> None:
    if host not in ALLOWED_HOSTS:
        raise AdapterError("CDP host must be a loopback address")
    if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
        raise AdapterError("CDP port must be between 1024 and 65535")


def _safe_url(value: object) -> str:
    """Return URL without credentials, query, or fragment; reject malformed URLs."""
    if not isinstance(value, str) or len(value) > 4096:
        return ""
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https", "about"}:
            return ""
        if parsed.scheme == "about":
            return "about:" + parsed.path[:80]
        if parsed.username or parsed.password:
            return ""
        if parsed.scheme in {"http", "https"}:
            if not parsed.hostname:
                return ""
            host = parsed.hostname
            if ":" in host and not host.startswith("["):
                host = f"[{host}]"
            port = f":{parsed.port}" if parsed.port else ""
            netloc = host + port
        else:
            netloc = parsed.netloc
        return urlunsplit((parsed.scheme, netloc, parsed.path[:800], "", ""))[:MAX_URL_CHARS]
    except ValueError:
        return ""


def _validate_ws_endpoint(value: object, expected_port: int, target_id: str) -> str:
    """Validate a page-scoped CDP WebSocket URL and return it for internal use only."""
    if not isinstance(value, str) or len(value) > 2048:
        raise AdapterError("CDP page endpoint is invalid")
    try:
        parsed = urlsplit(value)
        if parsed.scheme != "ws" or parsed.hostname not in ALLOWED_HOSTS:
            raise AdapterError("CDP page endpoint is not loopback-only")
        if parsed.port != expected_port:
            raise AdapterError("CDP page endpoint port does not match")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise AdapterError("CDP page endpoint contains unexpected URL fields")
        prefix = "/devtools/page/"
        if not parsed.path.startswith(prefix):
            raise AdapterError("CDP page endpoint path is invalid")
        endpoint_id = parsed.path[len(prefix):]
        if not TARGET_ID_RE.fullmatch(endpoint_id) or endpoint_id != target_id:
            raise AdapterError("CDP page endpoint identity does not match")
        return value
    except ValueError:
        raise AdapterError("CDP page endpoint is invalid") from None


def _http_json(host: str, port: int, path: str) -> object:
    _validate_host_port(host, port)
    if path not in {"/json/version", "/json/list"}:
        raise AdapterError("Unsupported CDP discovery endpoint")
    authority = f"[{host}]" if host == "::1" else host
    request = urllib.request.Request(
        f"http://{authority}:{port}{path}",
        headers={"Accept": "application/json", "Connection": "close"},
        method="GET",
    )
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), NoRedirectHandler()
    )
    try:
        with opener.open(request, timeout=HTTP_TIMEOUT) as response:
            if response.status != 200:
                raise AdapterError("CDP endpoint returned an unexpected status")
            raw = response.read(MAX_HTTP_BYTES + 1)
    except AdapterError:
        raise
    except (urllib.error.URLError, TimeoutError, OSError):
        raise AdapterError("Local Chromium CDP endpoint is unavailable") from None
    if len(raw) > MAX_HTTP_BYTES:
        raise AdapterError("CDP response exceeds the size limit")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise AdapterError("CDP response is not valid JSON") from None


def _verify_browser(host: str, port: int) -> dict:
    data = _http_json(host, port, "/json/version")
    if not isinstance(data, dict):
        raise AdapterError("CDP identity response must be a JSON object")
    browser = data.get("Browser")
    protocol = data.get("Protocol-Version")
    ws_url = data.get("webSocketDebuggerUrl")
    if not isinstance(browser, str) or not 1 <= len(browser) <= 120:
        raise AdapterError("CDP response has no valid browser identity")
    if not isinstance(protocol, str) or not 1 <= len(protocol) <= 40:
        raise AdapterError("CDP response has no valid protocol version")
    try:
        parsed = urlsplit(ws_url) if isinstance(ws_url, str) else None
        valid = (
            parsed is not None and parsed.scheme == "ws"
            and parsed.hostname in ALLOWED_HOSTS and parsed.port == port
            and not parsed.username and not parsed.password
            and not parsed.query and not parsed.fragment
            and parsed.path.startswith("/devtools/browser/")
            and len(parsed.path) > len("/devtools/browser/")
        )
    except ValueError:
        valid = False
    if not valid:
        raise AdapterError("CDP browser endpoint failed loopback validation")
    return {"browser": browser, "protocol_version": protocol}


def _discover_pages(host: str, port: int) -> list[dict]:
    data = _http_json(host, port, "/json/list")
    if not isinstance(data, list):
        raise AdapterError("CDP target response must be a JSON list")
    pages = []
    for item in data[:MAX_TARGETS]:
        if not isinstance(item, dict) or item.get("type") != "page":
            continue
        target_id = item.get("id")
        if not isinstance(target_id, str) or not TARGET_ID_RE.fullmatch(target_id):
            continue
        ws_url = _validate_ws_endpoint(item.get("webSocketDebuggerUrl"), port, target_id)
        title = item.get("title", "")
        url = item.get("url", "")
        pages.append({
            "id": target_id,
            "title": title[:MAX_TITLE_CHARS] if isinstance(title, str) else "",
            "url": _safe_url(url),
            "_websocket_url": ws_url,
        })
    return pages


def list_pages(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> dict:
    identity = _verify_browser(host, port)
    pages = _discover_pages(host, port)
    return {
        "ok": True,
        "browser": identity["browser"],
        "protocol_version": identity["protocol_version"],
        "pages": [
            {key: value for key, value in page.items() if key != "_websocket_url"}
            for page in pages
        ],
        "truncated": len(pages) >= MAX_TARGETS,
    }


def read_page_text(target_id: str, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> dict:
    """Read bounded visible text from one discovered page using fixed CDP calls."""
    _validate_host_port(host, port)
    if not isinstance(target_id, str) or not TARGET_ID_RE.fullmatch(target_id):
        raise AdapterError("Invalid page identifier")
    _verify_browser(host, port)
    pages = _discover_pages(host, port)
    selected = next((page for page in pages if page["id"] == target_id), None)
    if selected is None:
        raise AdapterError("Requested page is not an available local Chromium tab")

    try:
        import websocket
    except ImportError:
        raise AdapterError("Python websocket-client package is required") from None

    ws = None
    try:
        ws = websocket.create_connection(
            selected["_websocket_url"],
            timeout=WS_TIMEOUT,
            http_no_proxy=["*"],
            enable_multithread=False,
        )
        ws.settimeout(WS_TIMEOUT)
        ws.send(json.dumps({
            "id": 1,
            "method": "Runtime.evaluate",
            "params": {
                "expression": _VISIBLE_TEXT_EXPRESSION,
                "returnByValue": True,
                "awaitPromise": False,
                "userGesture": False,
            },
        }))
        deadline = time.monotonic() + WS_TIMEOUT
        received_bytes = 0
        response = None
        for _ in range(32):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AdapterError("Local Chromium page inspection timed out")
            ws.settimeout(remaining)
            raw = ws.recv()
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8", errors="strict")
            if not isinstance(raw, str):
                raise AdapterError("CDP page response is invalid")
            received_bytes += len(raw.encode("utf-8"))
            if received_bytes > MAX_WS_BYTES:
                raise AdapterError("CDP page response exceeds the size limit")
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                raise AdapterError("CDP page response is invalid") from None
            if not isinstance(message, dict):
                raise AdapterError("CDP returned an unexpected message")
            if message.get("id") == 1:
                response = message
                break
            # CDP may emit asynchronous events before the command response.
        if response is None:
            raise AdapterError("CDP did not return the requested page response")
        if "error" in response:
            raise AdapterError("Chromium rejected the read-only page inspection")
        result = response.get("result")
        remote = result.get("result") if isinstance(result, dict) else None
        text_value = remote.get("value") if isinstance(remote, dict) else None
        if not isinstance(text_value, str):
            raise AdapterError("Page did not return readable text")
        return {
            "ok": True,
            "target_id": target_id,
            "title": selected["title"],
            "url": selected["url"],
            "text": text_value[:MAX_TEXT_CHARS],
            "text_truncated": len(text_value) > MAX_TEXT_CHARS,
        }
    except AdapterError:
        raise
    except Exception as exc:
        # Avoid exposing WebSocket URL, headers, or low-level connection details.
        if exc.__class__.__module__.startswith("websocket"):
            raise AdapterError("Local Chromium page connection failed") from None
        if isinstance(exc, (TimeoutError, OSError, UnicodeError)):
            raise AdapterError("Local Chromium page inspection failed") from None
        raise AdapterError("Local Chromium page inspection failed") from None
    finally:
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only local Chromium page inspection")
    parser.add_argument("command", choices=("list", "text"))
    parser.add_argument("--host", choices=sorted(ALLOWED_HOSTS), default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--target-id")
    args = parser.parse_args()
    try:
        if args.command == "list":
            result = list_pages(args.host, args.port)
        else:
            if not args.target_id:
                raise AdapterError("--target-id is required for text command")
            result = read_page_text(args.target_id, args.host, args.port)
    except AdapterError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
