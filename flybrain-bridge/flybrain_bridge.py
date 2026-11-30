#!/usr/bin/env python3
"""Local-only, token-authenticated control API for FlyBrain on Termux.

This service deliberately binds to loopback and exposes no arbitrary shell,
file access, browser control, or user-supplied executable arguments.
"""
from __future__ import annotations

import argparse
import hmac
import json
import os
import secrets
import sqlite3
import stat
import subprocess
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
DEFAULT_DB = ROOT / "flybrain.db"
CONFIG_DIR = Path.home() / ".config" / "flybrain"
TOKEN_FILE = CONFIG_DIR / "bridge.token"
VERSION = "0.2.0"
MAX_BODY = 4096
REQUEST_TIMEOUT = 10


def load_or_create_token() -> str:
    if CONFIG_DIR.is_symlink():
        raise RuntimeError("Refusing symlinked Bridge configuration directory")
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        config_info = CONFIG_DIR.lstat()
        if not stat.S_ISDIR(config_info.st_mode) or config_info.st_uid != os.getuid():
            raise RuntimeError("Bridge configuration directory owner or type is unsafe")
        os.chmod(CONFIG_DIR, 0o700)
        if stat.S_IMODE(CONFIG_DIR.stat().st_mode) != 0o700:
            raise RuntimeError("Bridge configuration directory permissions are unsafe")
    except OSError as exc:
        raise RuntimeError("Cannot secure Bridge configuration directory") from exc

    if TOKEN_FILE.exists() or TOKEN_FILE.is_symlink():
        try:
            info = TOKEN_FILE.lstat()
        except OSError as exc:
            raise RuntimeError("Cannot inspect Bridge token file") from exc
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise RuntimeError("Refusing non-regular Bridge token file")
        if (
            info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_nlink != 1
        ):
            raise RuntimeError("Bridge token file owner, permissions, or links are unsafe")
        token = TOKEN_FILE.read_text(encoding="utf-8").strip()
        if len(token) < 40:
            raise RuntimeError("Refusing weak Bridge token")
        return token

    token = secrets.token_urlsafe(48)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(TOKEN_FILE, flags, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(token + "\n")
    return token


def connect(db_path: Path):
    db = sqlite3.connect(str(db_path), timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout=10000")
    return db


def task_status(db_path: Path):
    with connect(db_path) as db:
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
        counts = db.execute(
            "SELECT status, COUNT(*) AS n FROM tasks GROUP BY status"
        ).fetchall()
        recent = db.execute(
            "SELECT id, name, status, created, updated FROM tasks "
            "ORDER BY created DESC LIMIT 10"
        ).fetchall()
    return {
        "integrity": integrity,
        "counts": {row["status"]: row["n"] for row in counts},
        "recent_tasks": [dict(row) for row in recent],
    }


def add_diagnostic_task(db_path: Path, name: str, level: int):
    if not isinstance(name, str) or not name.strip() or len(name) > 80:
        raise ValueError("name must be 1-80 nonblank characters")
    if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= 3:
        raise ValueError("level must be an integer from 0 to 3")
    now = time.time()
    task_id = str(uuid.uuid4())
    payload = json.dumps({"type": "diagnostic", "level": level})
    with connect(db_path) as db:
        columns = {row["name"] for row in db.execute("PRAGMA table_info(tasks)")}
        required = {"id", "name", "payload", "status", "created", "updated"}
        if not required.issubset(columns):
            raise RuntimeError("Unexpected tasks schema; no data was changed")
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "INSERT INTO tasks (id,name,payload,status,created,updated) "
            "VALUES (?,?,?,?,?,?)",
            (task_id, name.strip(), payload, "pending", now, now),
        )
    return {"id": task_id, "name": name.strip(), "status": "pending"}


class Handler(BaseHTTPRequestHandler):
    server_version = "FlyBrainBridge/0.2"
    sys_version = ""

    def setup(self):
        super().setup()
        self.request.settimeout(REQUEST_TIMEOUT)

    def log_message(self, fmt, *args):
        # Do not log request paths, headers, tokens, or bodies.
        sys.stderr.write("FlyBrainBridge: request completed\n")

    def _json(self, code: int, obj):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(raw)

    def _authorized(self):
        supplied = self.headers.get("Authorization", "")
        prefix = "Bearer "
        if not supplied.startswith(prefix):
            return False
        return hmac.compare_digest(supplied[len(prefix):], self.server.token)

    def _body(self):
        if self.headers.get("Transfer-Encoding"):
            raise ValueError("Transfer encoding is not supported")
        media_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if media_type != "application/json":
            raise ValueError("Content-Type must be application/json")
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1:
            raise ValueError("Exactly one Content-Length is required")
        length = lengths[0]
        if not length or not length.isascii() or not length.isdigit():
            raise ValueError("A valid Content-Length is required")
        size = int(length)
        if size > MAX_BODY:
            raise ValueError("Request body is too large")
        raw = self.rfile.read(size)
        if len(raw) != size:
            raise ValueError("Incomplete request body")
        try:
            value = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("Malformed JSON body") from exc
        if not isinstance(value, dict):
            raise ValueError("JSON object required")
        return value

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/health":
            return self._json(200, {
                "ok": True, "service": "flybrain-bridge", "version": VERSION
            })
        if not self._authorized():
            return self._json(401, {"error": "unauthorized"})
        try:
            if path == "/v1/status":
                return self._json(200, task_status(self.server.db_path))
            if path == "/v1/tasks":
                with connect(self.server.db_path) as db:
                    rows = db.execute(
                        "SELECT id,name,status,created,updated FROM tasks "
                        "ORDER BY created DESC LIMIT 50"
                    ).fetchall()
                return self._json(200, {"tasks": [dict(row) for row in rows]})
            return self._json(404, {"error": "not_found"})
        except sqlite3.Error:
            return self._json(500, {"error": "database_error"})
        except Exception:
            return self._json(500, {"error": "internal_error"})

    def do_POST(self):
        if not self._authorized():
            return self._json(401, {"error": "unauthorized"})
        path = urlparse(self.path).path
        try:
            if path == "/v1/tasks/diagnostic":
                body = self._body()
                task = add_diagnostic_task(
                    self.server.db_path,
                    body.get("name", "bridge-diagnostic"),
                    body.get("level", 1),
                )
                return self._json(201, {"task": task})
            if path == "/v1/worker/run-once":
                lengths = self.headers.get_all("Content-Length", [])
                if len(lengths) > 1 or (lengths and lengths[0] != "0"):
                    return self._json(400, {"error": "request_body_not_allowed"})
                if self.headers.get("Transfer-Encoding"):
                    return self._json(400, {"error": "request_body_not_allowed"})
                worker = ROOT / "worker.py"
                if not worker.is_file():
                    return self._json(503, {"error": "worker_unavailable"})
                proc = subprocess.run(
                    [sys.executable, str(worker), "run-once"],
                    cwd=str(ROOT), capture_output=True, text=True,
                    timeout=90, check=False,
                )
                # Do not return worker output: it may contain local paths or data.
                return self._json(200 if proc.returncode == 0 else 500, {
                    "returncode": proc.returncode,
                    "result": "completed" if proc.returncode == 0 else "failed",
                })
            return self._json(404, {"error": "not_found"})
        except (ValueError, json.JSONDecodeError):
            return self._json(400, {"error": "invalid_request"})
        except subprocess.TimeoutExpired:
            return self._json(504, {"error": "worker_timeout"})
        except sqlite3.Error:
            return self._json(500, {"error": "database_error"})
        except Exception:
            return self._json(500, {"error": "internal_error"})


def main():
    parser = argparse.ArgumentParser(description="Loopback-only FlyBrain control bridge")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    args = parser.parse_args()

    if args.host not in ("127.0.0.1", "::1", "localhost"):
        parser.error("For security, the bridge may bind only to loopback")
    if not 1024 <= args.port <= 65535:
        parser.error("port must be between 1024 and 65535")
    if not args.db.is_file():
        parser.error("FlyBrain database not found")

    token = load_or_create_token()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.daemon_threads = True
    server.token = token
    server.db_path = args.db.resolve()
    print(f"FlyBrain Bridge {VERSION} listening on {args.host}:{args.port}")
    print(f"Database: {server.db_path}")
    print(f"Token file: {TOKEN_FILE} (permissions 0600)")
    print("Only /health is unauthenticated; Ctrl+C stops the service.")
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\nStopping FlyBrain Bridge.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
