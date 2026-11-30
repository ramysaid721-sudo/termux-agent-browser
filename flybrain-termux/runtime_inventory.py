#!/usr/bin/env python3
"""Read-only inventory and health checks for the FlyBrain Termux runtime.

Uses only the Python standard library. It does not install packages, modify
files, start services, inspect credentials, or execute network scans.
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

import tool_registry

MAX_PACKAGE_ROWS = 1500
MAX_PACKAGE_OUTPUT = 512 * 1024
CDP_URL = "http://127.0.0.1:9222/json/version"
CDP_TIMEOUT = 2
CDP_MAX_BYTES = 16 * 1024

EXECUTABLES = (
    "python", "python3", "git", "curl", "sqlite3", "openssl",
    "chromium-browser", "chromium", "sv", "runsvdir",
    "termux-wake-lock", "nmap", "sqlmap", "nikto", "nuclei",
)
PYTHON_MODULES = ("requests", "bs4", "websocket", "sqlite3")


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _run(command: list[str], timeout: int = 5, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        command, capture_output=True, text=True, timeout=timeout, check=False,
        env=env,
    )


def package_inventory() -> dict:
    dpkg = shutil.which("dpkg-query")
    if not dpkg:
        return {"available": False, "packages": [], "truncated": False}
    try:
        result = _run(
            [dpkg, "-W", "-f=${binary:Package}\t${Version}\n"], timeout=8
        )
    except (OSError, subprocess.TimeoutExpired):
        return {"available": False, "packages": [], "truncated": False}
    if result.returncode != 0:
        return {"available": False, "packages": [], "truncated": False}
    raw = result.stdout[:MAX_PACKAGE_OUTPUT]
    rows = []
    for line in raw.splitlines():
        if "\t" not in line:
            continue
        name, version = line.split("\t", 1)
        if name and version:
            rows.append({"name": name[:160], "version": version[:120]})
        if len(rows) >= MAX_PACKAGE_ROWS:
            break
    truncated = len(result.stdout) > len(raw) or len(rows) >= MAX_PACKAGE_ROWS
    return {"available": True, "packages": rows, "truncated": truncated}


def executable_inventory() -> dict:
    found = {}
    for name in EXECUTABLES:
        path = shutil.which(name)
        if path:
            found[name] = {"available": True, "path": path}
        else:
            found[name] = {"available": False}
    return found


def module_inventory() -> dict:
    result = {}
    for name in PYTHON_MODULES:
        try:
            result[name] = importlib.util.find_spec(name) is not None
        except (ImportError, ValueError, AttributeError):
            result[name] = False
    return result


def _valid_ws_endpoint(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme == "ws"
            and parsed.hostname in {"127.0.0.1", "localhost", "::1"}
            and parsed.port == 9222
            and not parsed.username
            and not parsed.password
            and not parsed.query
            and not parsed.fragment
            and parsed.path.startswith("/devtools/browser/")
            and len(parsed.path) > len("/devtools/browser/")
        )
    except ValueError:
        return False


def cdp_health() -> dict:
    request = urllib.request.Request(
        CDP_URL, headers={"Accept": "application/json", "Connection": "close"}
    )
    try:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), NoRedirectHandler()
        )
        with opener.open(request, timeout=CDP_TIMEOUT) as response:
            if response.status != 200:
                return {"available": False, "reason": "unexpected_status"}
            raw = response.read(CDP_MAX_BYTES + 1)
        if len(raw) > CDP_MAX_BYTES:
            return {"available": False, "reason": "response_too_large"}
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict):
            return {"available": False, "reason": "invalid_response"}
        browser = payload.get("Browser")
        protocol = payload.get("Protocol-Version")
        ws_valid = _valid_ws_endpoint(payload.get("webSocketDebuggerUrl"))
        if not isinstance(browser, str) or not isinstance(protocol, str) or not ws_valid:
            return {"available": False, "reason": "invalid_endpoint_identity"}
        return {
            "available": True,
            "browser": browser[:120],
            "protocol_version": protocol[:40],
            "websocket_endpoint_validated": True,
            "websocket_url_redacted": True,
        }
    except urllib.error.HTTPError:
        return {"available": False, "reason": "http_error"}
    except (urllib.error.URLError, TimeoutError, OSError, socket.timeout):
        return {"available": False, "reason": "unreachable"}
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {"available": False, "reason": "invalid_response"}


def service_health() -> dict:
    """Discover runit service names and inspect Chromium candidates read-only."""
    sv = shutil.which("sv")
    prefix = os.environ.get("PREFIX", "")
    home = os.environ.get("HOME", "")
    candidates = []
    service_dirs = []
    for raw_path in (
        str(Path(prefix) / "var" / "service") if prefix else "",
        str(Path(home) / ".termux" / "service") if home else "",
    ):
        if not raw_path:
            continue
        directory = Path(raw_path)
        try:
            if directory.is_dir() and not directory.is_symlink():
                with os.scandir(directory) as entries:
                    names = sorted(
                        entry.name for entry in entries
                        if entry.name and not entry.name.startswith(".")
                    )[:100]
                service_dirs.append({
                    "path": raw_path,
                    "service_names": names,
                    "truncated": len(names) == 100,
                })
                candidates.extend(
                    (raw_path, name) for name in names
                    if "chromium" in name.lower()
                )
        except OSError:
            service_dirs.append({
                "path": raw_path,
                "service_names": [],
                "unreadable": True,
            })

    if not sv:
        return {
            "manager_available": False,
            "service_directories": service_dirs,
            "chromium_candidates": [],
            "chromium_headless": "unknown",
        }

    candidate_status = []
    for service_root, name in candidates[:10]:
        env = dict(os.environ)
        env["SVDIR"] = service_root
        try:
            result = _run([sv, "status", name], timeout=3, env=env)
            output = (result.stdout + result.stderr).lower()
            if "run:" in output:
                state = "running"
            elif "down:" in output or result.returncode != 0:
                state = "not_running"
            else:
                state = "unknown"
        except (OSError, subprocess.TimeoutExpired):
            state = "unknown"
        candidate_status.append({
            "name": name,
            "service_directory": service_root,
            "status": state,
        })

    aggregate = (
        "running" if any(x["status"] == "running" for x in candidate_status)
        else "not_running" if candidate_status and all(
            x["status"] == "not_running" for x in candidate_status
        )
        else "unknown"
    )
    return {
        "manager_available": True,
        "service_directories": service_dirs,
        "chromium_candidates": candidate_status,
        "chromium_headless": aggregate,
    }


def build_report() -> dict:
    prefix = os.environ.get("PREFIX")
    return {
        "schema_version": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "termux": bool(prefix and "com.termux" in prefix),
            "prefix_configured": bool(prefix),
        },
        "executables": executable_inventory(),
        "registered_tools": tool_registry.discover_tools(),
        "registered_browser_operations": tool_registry.discover_browser_operations(),
        "registered_python_modules": tool_registry.discover_python_modules(),
        "python_modules": module_inventory(),
        "packages": package_inventory(),
        "services": service_health(),
        "chromium_cdp": cdp_health(),
        "safety": {
            "read_only": True,
            "package_installation": False,
            "service_changes": False,
            "network_scanning": False,
            "secrets_inspected": False,
            "websocket_url_exposed": False,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Read-only FlyBrain Termux inventory; no changes are made"
    )
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()
    report = build_report()
    print(json.dumps(report, ensure_ascii=False, indent=2 if args.pretty else None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
