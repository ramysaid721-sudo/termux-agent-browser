"""Append-only, hash-chained SQLite audit journal for FlyBrain operation metadata."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
import stat
from contextlib import closing
from pathlib import Path
from typing import Mapping

GENESIS = "0" * 64
ALLOWED_FIELDS = frozenset({"timestamp", "capability_id", "outcome", "target_id", "step_id"})
ALLOWED_CAPABILITIES = frozenset({
    "browser.chromium.list_pages", "browser.chromium.read_page_text",
    "worker.v05.run_once", "orchestrator.plan", "orchestrator.step"
})
ALLOWED_OUTCOMES = frozenset({
    "started", "completed", "failed", "denied", "policy_error", "invalid_target",
    "timed_out", "no_task_or_rejected", "output_limit_exceeded",
    "finish_transition_accepted", "plan_accepted", "plan_rejected",
    "approval_required", "step_started", "step_completed", "step_failed", "step_skipped"
})
TARGET_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
MAX_EVENT_BYTES = 4096


class AuditJournalError(RuntimeError):
    """Sanitized audit journal error."""


def _canonical_event(event: Mapping) -> str:
    if not isinstance(event, Mapping) or not set(event).issubset(ALLOWED_FIELDS):
        raise AuditJournalError("invalid audit event")
    if not {"timestamp", "capability_id", "outcome"}.issubset(event):
        raise AuditJournalError("incomplete audit event")
    clean = {}
    for key in ("timestamp", "capability_id", "outcome", "target_id", "step_id"):
        if key not in event:
            continue
        value = event[key]
        if not isinstance(value, str) or not value or len(value) > 512:
            raise AuditJournalError("invalid audit field")
        clean[key] = value
    if clean["capability_id"] not in ALLOWED_CAPABILITIES:
        raise AuditJournalError("unsupported audit capability")
    if clean["outcome"] not in ALLOWED_OUTCOMES:
        raise AuditJournalError("unsupported audit outcome")
    try:
        dt.datetime.fromisoformat(clean["timestamp"])
    except ValueError:
        raise AuditJournalError("invalid audit timestamp") from None
    if "target_id" in clean and not TARGET_ID_RE.fullmatch(clean["target_id"]):
        raise AuditJournalError("invalid audit target")
    if "step_id" in clean and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", clean["step_id"]):
        raise AuditJournalError("invalid audit step identifier")
    encoded = json.dumps(clean, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    if len(encoded.encode("utf-8")) > MAX_EVENT_BYTES:
        raise AuditJournalError("audit event exceeds size limit")
    return encoded


def _verify_rows(rows) -> tuple[bool, str]:
    previous = GENESIS
    for encoded, recorded_previous, recorded_hash in rows:
        try:
            expected = hashlib.sha256((previous + "\n" + encoded).encode("utf-8")).hexdigest()
            if recorded_previous != previous or recorded_hash != expected:
                return False, previous
            parsed = json.loads(encoded)
            if _canonical_event(parsed) != encoded:
                return False, previous
            previous = recorded_hash
        except (ValueError, TypeError, AuditJournalError):
            return False, previous
    return True, previous


class AuditJournal:
    """Durable metadata-only journal; database and parent directory must be private.

    The journal refuses symlinks, non-regular files, foreign ownership, hard
    links, and group/world-accessible paths. It never records page text, titles,
    or URLs. Hash chaining is tamper-evident, not tamper-proof.
    """

    def __init__(self, path: str | os.PathLike):
        self.path = Path(path).expanduser()
        parent = self.path.parent
        try:
            parent_info = parent.lstat()
        except OSError:
            raise AuditJournalError("audit directory is unavailable") from None
        if stat.S_ISLNK(parent_info.st_mode) or not stat.S_ISDIR(parent_info.st_mode):
            raise AuditJournalError("audit directory must be a real directory")
        if parent_info.st_mode & 0o077:
            raise AuditJournalError("audit directory permissions must be 0700 or stricter")
        if hasattr(os, "getuid") and parent_info.st_uid != os.getuid():
            raise AuditJournalError("audit directory owner mismatch")
        try:
            info = self.path.lstat()
        except FileNotFoundError:
            try:
                fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                os.close(fd)
                info = self.path.lstat()
            except OSError:
                raise AuditJournalError("audit journal creation failed") from None
        except OSError:
            raise AuditJournalError("audit journal path is unavailable") from None
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise AuditJournalError("audit journal must be a singly linked regular file")
        if info.st_mode & 0o077:
            raise AuditJournalError("audit journal permissions must be 0600 or stricter")
        if hasattr(os, "getuid") and info.st_uid != os.getuid():
            raise AuditJournalError("audit journal owner mismatch")
        self._initialize()

    def _connect(self):
        db = sqlite3.connect(str(self.path), timeout=5, isolation_level=None)
        db.execute("PRAGMA busy_timeout=5000")
        db.execute("PRAGMA synchronous=FULL")
        return db

    def _initialize(self):
        try:
            with closing(self._connect()) as db:
                db.execute("PRAGMA journal_mode=DELETE")
                db.execute("""CREATE TABLE IF NOT EXISTS audit_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_json TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE
                )""")
                db.execute("""CREATE TRIGGER IF NOT EXISTS audit_no_update
                    BEFORE UPDATE ON audit_events BEGIN
                    SELECT RAISE(ABORT, 'append-only audit journal');
                END""")
                db.execute("""CREATE TRIGGER IF NOT EXISTS audit_no_delete
                    BEFORE DELETE ON audit_events BEGIN
                    SELECT RAISE(ABORT, 'append-only audit journal');
                END""")
            os.chmod(self.path, 0o600)
        except (OSError, sqlite3.Error):
            raise AuditJournalError("audit journal initialization failed") from None

    def append(self, event: Mapping) -> None:
        encoded = _canonical_event(event)
        try:
            with closing(self._connect()) as db:
                db.execute("BEGIN IMMEDIATE")
                rows = db.execute(
                    "SELECT event_json, previous_hash, event_hash FROM audit_events ORDER BY seq"
                ).fetchall()
                valid, previous = _verify_rows(rows)
                if not valid:
                    db.execute("ROLLBACK")
                    raise AuditJournalError("audit journal integrity check failed")
                digest = hashlib.sha256((previous + "\n" + encoded).encode("utf-8")).hexdigest()
                db.execute(
                    "INSERT INTO audit_events(event_json, previous_hash, event_hash) VALUES (?, ?, ?)",
                    (encoded, previous, digest),
                )
                db.execute("COMMIT")
        except AuditJournalError:
            raise
        except (OSError, sqlite3.Error):
            raise AuditJournalError("audit journal write failed") from None

    def verify(self) -> bool:
        try:
            with closing(self._connect()) as db:
                rows = db.execute(
                    "SELECT event_json, previous_hash, event_hash FROM audit_events ORDER BY seq"
                ).fetchall()
            return _verify_rows(rows)[0]
        except (OSError, sqlite3.Error):
            return False

    def __call__(self, event: Mapping) -> None:
        self.append(event)
