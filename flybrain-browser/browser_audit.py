"""Private, metadata-only SQLite audit journal for FlyBrain browser tools.

The journal deliberately accepts only a small allowlist of fields and values.
It never stores page text, titles, URLs, cookies, credentials, or CDP endpoints.
"""
from __future__ import annotations

import os
import re
import sqlite3
import stat
from pathlib import Path
from typing import Mapping, Any

CAPABILITIES = {
    "browser.chromium.list_pages",
    "browser.chromium.read_page_text",
}
OUTCOMES = {"started", "completed", "denied", "policy_error", "invalid_target", "failed"}
TARGET_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
TIMESTAMP_RE = re.compile(r"^\\d{4}-\\d\\d-\\d\\dT[^\\r\\n]{1,40}$")


class BrowserAuditError(RuntimeError):
    """Sanitized audit-journal error."""


class SQLiteBrowserAuditJournal:
    """Append-only metadata journal; callable as BrowserReadOnlyToolset.audit_log."""

    def __init__(self, path: str | os.PathLike[str], *, timeout: float = 5.0) -> None:
        self.path = Path(path).expanduser()
        self.timeout = timeout
        if timeout <= 0 or timeout > 30:
            raise ValueError("timeout must be between 0 and 30 seconds")
        self._prepare_path()
        self._initialize()

    def _prepare_path(self) -> None:
        parent = self.path.parent
        try:
            parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if self.path.is_symlink():
                raise BrowserAuditError("Audit journal path must not be a symlink")
            if self.path.exists() and not stat.S_ISREG(self.path.stat().st_mode):
                raise BrowserAuditError("Audit journal path must be a regular file")
            if not self.path.exists():
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                os.close(fd)
            os.chmod(self.path, 0o600)
        except BrowserAuditError:
            raise
        except OSError:
            raise BrowserAuditError("Unable to prepare private audit journal") from None

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(str(self.path), timeout=self.timeout)
        db.execute(f"PRAGMA busy_timeout={int(self.timeout * 1000)}")
        return db

    def _initialize(self) -> None:
        try:
            with self._connect() as db:
                db.execute("""
                    CREATE TABLE IF NOT EXISTS browser_audit (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        timestamp TEXT NOT NULL,
                        capability_id TEXT NOT NULL,
                        outcome TEXT NOT NULL,
                        target_id TEXT
                    )
                """)
                db.execute("CREATE INDEX IF NOT EXISTS idx_browser_audit_timestamp ON browser_audit(timestamp)")
        except (OSError, sqlite3.Error):
            raise BrowserAuditError("Unable to initialize private audit journal") from None

    @staticmethod
    def _validate(event: Mapping[str, Any]) -> tuple[str, str, str, str | None]:
        if not isinstance(event, Mapping):
            raise BrowserAuditError("Invalid audit event")
        timestamp = event.get("timestamp")
        capability = event.get("capability_id")
        outcome = event.get("outcome")
        target_id = event.get("target_id")
        if not isinstance(timestamp, str) or not TIMESTAMP_RE.fullmatch(timestamp):
            raise BrowserAuditError("Invalid audit timestamp")
        if capability not in CAPABILITIES:
            raise BrowserAuditError("Unknown browser capability")
        if outcome not in OUTCOMES:
            raise BrowserAuditError("Unknown audit outcome")
        if target_id is not None and (
            not isinstance(target_id, str) or not TARGET_ID_RE.fullmatch(target_id)
        ):
            raise BrowserAuditError("Invalid audit target identifier")
        if set(event.keys()) - {"timestamp", "capability_id", "outcome", "target_id"}:
            raise BrowserAuditError("Audit event contains unsupported fields")
        if capability.endswith("list_pages") and target_id is not None:
            raise BrowserAuditError("Page listing cannot include a target identifier")
        if capability.endswith("read_page_text") and outcome in {"started", "completed", "failed"} and target_id is None:
            raise BrowserAuditError("Page-read audit events require a target identifier")
        return timestamp, capability, outcome, target_id

    def __call__(self, event: Mapping[str, Any]) -> None:
        timestamp, capability, outcome, target_id = self._validate(event)
        try:
            with self._connect() as db:
                db.execute(
                    "INSERT INTO browser_audit(timestamp, capability_id, outcome, target_id) VALUES (?, ?, ?, ?)",
                    (timestamp, capability, outcome, target_id),
                )
        except (OSError, sqlite3.Error):
            raise BrowserAuditError("Unable to persist browser audit event") from None

    def close(self) -> None:
        """Compatibility no-op; connections are scoped to each append."""
        return None
