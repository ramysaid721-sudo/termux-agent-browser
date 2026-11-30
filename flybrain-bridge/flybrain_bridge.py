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
VERSION = "0.1.0"
MAX_BODY = 4096


def load_or_create_token() -> str:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(CONFIG_DIR, 0o700)
    except OSError:
        pass
    if TOKEN_FILE.exists():
        token = TOKEN_FILE.read_text(encoding="utf-8").strip()
        if len(token) < 40:
            raise RuntimeError(f"Refusing weak token file: {TOKEN_FILE}")
        return token
    token = secrets.token_urlsafe(48)
    fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(token + "\n")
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
    server_version = "FlyBrainBridge/0.1"
    sys_version = ""

    def log_message(self, fmt, *args):
        # Avoid logging authorization headers or request bodies.
        sys.stderr.write("FlyBrainBridge: " + (fmt % args) + "\n")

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
        length = self.headers.get("Content-Length", "")
        if not length.isdigit() or int(length) > MAX_BODY:
            raise ValueError("Invalid or oversized request body")
        raw = self.rfile.read(int(length))
        value = json.loads(raw.decode("utf-8"))
        if not isinstance(value, dict):
            raise ValueError("JSON object required")
        return value

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/health":
            return self._json(200, {"ok": True, "service": "flybrain-bridge", "version": VERSION})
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
        except Exception as exc:
            return self._json(500, {"error": str(exc)})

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
                worker = ROOT / "worker.py"
                if not worker.is_file():
                    return self._json(503, {"error": "worker.py_not_found"})
                proc = subprocess.run(
                    [sys.executable, str(worker), "run-once"],
                    cwd=str(ROOT), capture_output=True, text=True,
                    timeout=90, check=False,
                )
                return self._json(200 if proc.returncode == 0 else 500, {
                    "returncode": proc.returncode,
                    "stdout": proc.stdout[-6000:],
                    "stderr": proc.stderr[-3000:],
                })
            return self._json(404, {"error": "not_found"})
        except (ValueError, json.JSONDecodeError) as exc:
            return self._json(400, {"error": str(exc)})
        except subprocess.TimeoutExpired:
            return self._json(504, {"error": "worker_timeout"})
        except sqlite3.Error:
            return self._json(500, {"error": "database_error"})
        except Exception as exc:
            return self._json(500, {"error": str(exc)})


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
        parser.error(f"FlyBrain database not found: {args.db}")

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
