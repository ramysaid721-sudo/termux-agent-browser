"""Lease-fenced SQLite worker v0.5 for FlyBrain.
Compatible with the existing tasks/events and worker_state v0.4 schemas.
Diagnostic jobs only; tool execution remains delegated to authorized adapters.
"""
from __future__ import annotations
import json, math, os, re, sqlite3, threading, time, uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DB = Path(os.environ.get("FLYBRAIN_DB_PATH", str(ROOT.parent / "flybrain.db"))).expanduser().resolve()
WORKER_ID = str(uuid.uuid4())
SQLITE_TIMEOUT = 15
BUSY_TIMEOUT_MS = 15000
HEARTBEAT_INTERVAL = 20
ERROR_LIMIT = 1000
_SECRET_PATTERNS = (
    (re.compile(r"(?i)(authorization\s*:\s*bearer\s+)[^\s,;]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(password|passwd|token|api[_-]?key|secret)(\s*[=:]\s*)[^\s,;]+"), r"\1\2[REDACTED]"),
)

def connect() -> sqlite3.Connection:
    db = sqlite3.connect(str(DB), timeout=SQLITE_TIMEOUT)
    db.row_factory = sqlite3.Row
    db.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
    return db

@contextmanager
def session():
    """Commit on success, roll back on error, and always close the connection."""
    db = connect()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

def initialize_worker_schema() -> None:
    with session() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS worker_state (
            task_id TEXT PRIMARY KEY, worker_id TEXT,
            lease_until REAL NOT NULL DEFAULT 0,
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 3,
            updated REAL NOT NULL,
            generation INTEGER NOT NULL DEFAULT 0)""")
        columns = {row["name"] for row in db.execute("PRAGMA table_info(worker_state)")}
        if "generation" not in columns:
            db.execute("ALTER TABLE worker_state ADD COLUMN generation INTEGER NOT NULL DEFAULT 0")

def _positive_finite_number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a positive finite number")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{name} must be a positive finite number")
    return number

def _positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value

def _safe_error(error: Any) -> str:
    value = str(error)
    for pattern, replacement in _SECRET_PATTERNS:
        value = pattern.sub(replacement, value)
    return value[:ERROR_LIMIT]

def log_event(db: sqlite3.Connection, task_id: str, event: str, details: str | None = None) -> None:
    db.execute("INSERT INTO events(task_id,event,timestamp,details) VALUES(?,?,?,?)",
               (task_id, event, time.time(), details))

def claim_task(lease_seconds: float = 60, worker_id: str | None = None,
               max_attempts: int = 3) -> dict[str, Any] | None:
    lease_seconds = _positive_finite_number(lease_seconds, "lease_seconds")
    max_attempts = _positive_int(max_attempts, "max_attempts")
    initialize_worker_schema()
    if worker_id is None:
        worker_id = WORKER_ID
    if not isinstance(worker_id, str) or not worker_id.strip():
        raise ValueError("worker_id must be a non-empty string")
    with session() as db:
        db.execute("BEGIN IMMEDIATE")
        pending = db.execute("SELECT * FROM tasks WHERE status='pending' ORDER BY created ASC").fetchall()
        for task in pending:
            state = db.execute("SELECT attempts,max_attempts,generation FROM worker_state WHERE task_id=?",
                               (task["id"],)).fetchone()
            attempts = int(state["attempts"]) if state else 0
            limit = int(state["max_attempts"]) if state else max_attempts
            generation = int(state["generation"]) if state else 0
            if attempts >= limit:
                changed = db.execute("UPDATE tasks SET status='failed',updated=? WHERE id=? AND status='pending'",
                                     (time.time(), task["id"])).rowcount
                if changed != 1:
                    raise RuntimeError("retry exhaustion transition lost")
                log_event(db, task["id"], "retry_exhausted")
                continue
            now = time.time()
            attempts += 1
            generation += 1
            changed = db.execute("UPDATE tasks SET status='running',updated=? WHERE id=? AND status='pending'",
                                 (now, task["id"])).rowcount
            if changed != 1:
                raise RuntimeError("task claim transition lost")
            db.execute("""INSERT INTO worker_state
                (task_id,worker_id,lease_until,attempts,max_attempts,updated,generation)
                VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(task_id) DO UPDATE SET
                  worker_id=excluded.worker_id, lease_until=excluded.lease_until,
                  attempts=excluded.attempts, max_attempts=excluded.max_attempts,
                  updated=excluded.updated, generation=excluded.generation""",
                (task["id"], worker_id, now + lease_seconds, attempts, limit, now, generation))
            log_event(db, task["id"], "claimed",
                      f"worker={worker_id}; generation={generation}; attempt={attempts}")
            result = dict(task)
            result.update(worker_id=worker_id, generation=generation)
            return result
        return None

def renew_lease(task_id: str, worker_id: str, generation: int, lease_seconds: float = 60) -> bool:
    if not isinstance(task_id, str) or not task_id.strip():
        raise ValueError("task_id must be a non-empty string")
    if not isinstance(worker_id, str) or not worker_id.strip():
        raise ValueError("worker_id must be a non-empty string")
    _positive_int(generation, "generation")
    lease_seconds = _positive_finite_number(lease_seconds, "lease_seconds")
    now = time.time()
    with session() as db:
        db.execute("BEGIN IMMEDIATE")
        changed = db.execute("""UPDATE worker_state SET lease_until=?,updated=?
            WHERE task_id=? AND worker_id=? AND generation=? AND lease_until>?
              AND EXISTS (SELECT 1 FROM tasks WHERE id=? AND status='running')""",
            (now + lease_seconds, now, task_id, worker_id, generation, now, task_id)).rowcount
        if changed != 1:
            return False
        log_event(db, task_id, "lease_renewed", f"generation={generation}")
        return True

def finish_task(task_id: str, worker_id: str, generation: int, result: Any = None, error: Any = None) -> bool:
    if not isinstance(task_id, str) or not task_id.strip():
        raise ValueError("task_id must be a non-empty string")
    if not isinstance(worker_id, str) or not worker_id.strip():
        raise ValueError("worker_id must be a non-empty string")
    _positive_int(generation, "generation")
    now = time.time()
    status = "completed" if error is None else "failed"
    value = result if error is None else {"error": _safe_error(error)}
    encoded = json.dumps(value, ensure_ascii=False)
    with session() as db:
        db.execute("BEGIN IMMEDIATE")
        state = db.execute("SELECT worker_id,generation,lease_until FROM worker_state WHERE task_id=?",
                           (task_id,)).fetchone()
        if (not state or state["worker_id"] != worker_id or state["generation"] != generation
                or state["lease_until"] <= now):
            return False
        released = db.execute("""UPDATE worker_state SET lease_until=0,updated=?
            WHERE task_id=? AND worker_id=? AND generation=? AND lease_until>?""",
            (now, task_id, worker_id, generation, now)).rowcount
        if released != 1:
            raise RuntimeError("lease release transition lost")
        changed = db.execute("""UPDATE tasks SET status=?,result=?,updated=?
            WHERE id=? AND status='running'""", (status, encoded, now, task_id)).rowcount
        if changed != 1:
            raise RuntimeError("task completion transition lost")
        log_event(db, task_id, status, _safe_error(error) if error is not None else None)
        return True

def recover_tasks() -> dict[str, int]:
    initialize_worker_schema()
    now = time.time()
    recovered = failed = orphaned = 0
    with session() as db:
        db.execute("BEGIN IMMEDIATE")
        expired = db.execute("""SELECT t.id,s.attempts,s.max_attempts,s.worker_id,s.generation
            FROM tasks t JOIN worker_state s ON s.task_id=t.id
            WHERE t.status='running' AND s.lease_until<=?""", (now,)).fetchall()
        for task in expired:
            exhausted = task["attempts"] >= task["max_attempts"]
            next_status = "failed" if exhausted else "pending"
            changed = db.execute("UPDATE tasks SET status=?,updated=? WHERE id=? AND status='running'",
                                 (next_status, now, task["id"])).rowcount
            if changed != 1:
                raise RuntimeError("recovery task transition lost")
            released = db.execute("""UPDATE worker_state SET lease_until=0,updated=?
                WHERE task_id=? AND worker_id IS ? AND generation=? AND lease_until<=?""",
                (now, task["id"], task["worker_id"], task["generation"], now)).rowcount
            if released != 1:
                raise RuntimeError("recovery lease transition lost")
            log_event(db, task["id"], "retry_exhausted" if exhausted else "lease_expired_requeued")
            if exhausted: failed += 1
            else: recovered += 1
        missing = db.execute("""SELECT t.id FROM tasks t LEFT JOIN worker_state s ON s.task_id=t.id
            WHERE t.status='running' AND s.task_id IS NULL""").fetchall()
        for task in missing:
            changed = db.execute("UPDATE tasks SET status='failed',updated=? WHERE id=? AND status='running'",
                                 (now, task["id"])).rowcount
            if changed != 1:
                raise RuntimeError("orphan recovery transition lost")
            log_event(db, task["id"], "orphaned_running_without_worker_state")
            orphaned += 1
    return {"recovered": recovered, "failed": failed, "orphaned": orphaned}

def execute_task(task: dict[str, Any]) -> Any:
    raw_payload = task["payload"]
    if not isinstance(raw_payload, str) or len(raw_payload.encode("utf-8")) > 262144:
        raise ValueError("Task payload exceeds the 256 KiB limit")
    payload = json.loads(raw_payload)
    if not isinstance(payload, dict):
        raise ValueError("Task payload must be a JSON object")
    if payload.get("type") == "diagnostic":
        return {"result": "diagnostic_completed", "task_name": task["name"],
                "worker": "FlyBrain Worker v0.5", "worker_id": task["worker_id"],
                "generation": task["generation"]}
    raise ValueError("Unsupported task type")

def run_once() -> bool:
    task = claim_task()
    if task is None:
        print("No pending tasks available.")
        return False
    stop = threading.Event()
    lost = threading.Event()
    def heartbeat() -> None:
        while not stop.wait(HEARTBEAT_INTERVAL):
            try:
                if not renew_lease(task["id"], task["worker_id"], task["generation"]):
                    lost.set()
                    return
            except Exception:
                lost.set()
                return
    thread = threading.Thread(target=heartbeat, name="flybrain-heartbeat", daemon=True)
    thread.start()
    result = None
    error = None
    try:
        result = execute_task(task)
    except Exception as exc:
        error = _safe_error(exc)
    finally:
        stop.set()
        thread.join()
    if lost.is_set():
        print("Task ownership uncertain; completion rejected.")
        return False
    ok = finish_task(task["id"], task["worker_id"], task["generation"], result=result, error=error)
    print("Task status:", "completed" if ok and error is None else "failed" if ok else "completion rejected")
    return ok
