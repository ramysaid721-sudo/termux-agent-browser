"""Policy-gated, one-shot supervisor for FlyBrain Worker v0.5.

Starts only the fixed worker CLI command. No daemon, recovery, service control,
arbitrary command interface, or task creation is exposed.
"""
from __future__ import annotations
import datetime as dt
import fcntl
import os
import re
import selectors
import subprocess
import sys
import time
from pathlib import Path
from collections.abc import Callable, Mapping
from typing import Any

CAPABILITY_ID = "worker.v05.run_once"
_PERMISSION = "worker_execute"
_SECRET_PATTERNS = (
    (re.compile(r"(?i)(authorization\s*:\s*bearer\s+)[^\s,;]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(password|passwd|token|api[_-]?key|secret)(\s*[=:]\s*)[^\s,;]+"), r"\1\2[REDACTED]"),
)

class WorkerSupervisorError(RuntimeError):
    """Sanitized supervisor failure."""

class _OutputLimitExceeded(RuntimeError):
    pass

def _run_bounded(command, *, cwd, env, timeout, output_limit):
    """Run the fixed CLI while enforcing per-stream byte limits during capture."""
    process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=False, close_fds=True)
    selector = selectors.DefaultSelector()
    buffers = {"stdout": bytearray(), "stderr": bytearray()}
    selector.register(process.stdout, selectors.EVENT_READ, "stdout")
    selector.register(process.stderr, selectors.EVENT_READ, "stderr")
    deadline = time.monotonic() + timeout
    try:
        while selector.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                process.kill()
                process.wait()
                raise subprocess.TimeoutExpired(command, timeout)
            for key, _ in selector.select(min(remaining, 0.2)):
                stream = key.data
                room = output_limit - len(buffers[stream])
                chunk = os.read(key.fileobj.fileno(), min(4096, room + 1))
                if not chunk:
                    selector.unregister(key.fileobj)
                    key.fileobj.close()
                    continue
                if len(chunk) > room:
                    process.kill()
                    process.wait()
                    raise _OutputLimitExceeded()
                buffers[stream].extend(chunk)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            process.kill()
            process.wait()
            raise subprocess.TimeoutExpired(command, timeout)
        returncode = process.wait(timeout=remaining)
        return subprocess.CompletedProcess(command, returncode,
            buffers["stdout"].decode("utf-8", errors="replace"),
            buffers["stderr"].decode("utf-8", errors="replace"))
    finally:
        selector.close()
        for pipe in (process.stdout, process.stderr):
            if pipe and not pipe.closed:
                pipe.close()
        if process.poll() is None:
            process.kill()
            process.wait()

def _nonempty(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise ValueError(f"{name} must be a non-empty string of at most 128 characters")
    return value

def _safe_output(value: Any, limit: int) -> str:
    text = str(value or "")
    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text[:limit]

class WorkerSupervisor:
    """Run one explicitly approved Worker v0.5 iteration.

    policy_gate must return literal True. audit_log must durably record metadata
    and raise on failure. Both callbacks are mandatory. The database must exist;
    this class never creates, migrates, or recovers it.
    """
    def __init__(self, *, worker_dir: str | os.PathLike,
                 database: str | os.PathLike,
                 policy_gate: Callable[[Mapping[str, Any]], bool],
                 audit_log: Callable[[Mapping[str, str]], None],
                 timeout_seconds: int = 45, output_limit: int = 4096,
                 runner: Callable[..., Any] = _run_bounded,
                 clock: Callable[[], float] = time.time) -> None:
        if not callable(policy_gate) or not callable(audit_log):
            raise TypeError("policy_gate and audit_log callbacks are required")
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int) or not 1 <= timeout_seconds <= 300:
            raise ValueError("timeout_seconds must be an integer from 1 to 300")
        if isinstance(output_limit, bool) or not isinstance(output_limit, int) or not 128 <= output_limit <= 8192:
            raise ValueError("output_limit must be an integer from 128 to 8192")
        directory = Path(worker_dir).expanduser()
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError("worker_dir must be an existing real directory")
        self.worker_dir = directory.resolve(strict=True)
        self.cli = self.worker_dir / "worker_cli.py"
        if self.cli.is_symlink() or not self.cli.is_file():
            raise ValueError("worker_cli.py must be an existing regular file")
        db_path = Path(database).expanduser()
        if db_path.is_symlink() or not db_path.is_file():
            raise ValueError("database must be an existing regular file")
        self.database = db_path.resolve(strict=True)
        self.lock_path = self.worker_dir / ".worker-v05-supervisor.lock"
        self.policy_gate, self.audit_log = policy_gate, audit_log
        self.timeout_seconds, self.output_limit = timeout_seconds, output_limit
        self.runner, self.clock = runner, clock

    def _audit(self, outcome: str) -> None:
        event = {"timestamp": dt.datetime.fromtimestamp(
            self.clock(), dt.timezone.utc).isoformat(),
            "capability_id": CAPABILITY_ID, "outcome": outcome}
        try:
            self.audit_log(event)
        except Exception:
            raise WorkerSupervisorError("Worker audit logging failed; operation halted") from None

    def _lock(self) -> int:
        flags = os.O_CREAT | os.O_RDWR
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        fd = None
        try:
            fd = os.open(self.lock_path, flags, 0o600)
            os.fchmod(fd, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            if fd is not None:
                os.close(fd)
            raise WorkerSupervisorError("Another Worker v0.5 supervisor operation is active") from None
        except OSError:
            if fd is not None:
                os.close(fd)
            raise WorkerSupervisorError("Worker supervisor lock is unavailable") from None

    def run_once(self, *, session_id: str, approval_id: str) -> dict[str, Any]:
        session_id = _nonempty(session_id, "session_id")
        approval_id = _nonempty(approval_id, "approval_id")
        fd = self._lock()
        try:
            request = {"capability_id": CAPABILITY_ID, "permission": _PERMISSION,
                       "autonomous": False, "session_id": session_id,
                       "approval_id": approval_id}
            try:
                allowed = self.policy_gate(request)
            except Exception:
                self._audit("policy_error")
                raise WorkerSupervisorError("Worker policy evaluation failed; operation denied") from None
            if allowed is not True:
                self._audit("denied")
                raise WorkerSupervisorError("Worker operation was not authorized")
            # Fail closed: no process starts unless the start event is durable.
            self._audit("started")
            env = os.environ.copy()
            env["FLYBRAIN_DB_PATH"] = str(self.database)
            command = [sys.executable, str(self.cli), "--database",
                       str(self.database), "run-once"]
            try:
                completed = self.runner(command, cwd=str(self.worker_dir), env=env,
                    timeout=self.timeout_seconds, output_limit=self.output_limit)
            except _OutputLimitExceeded:
                self._audit("output_limit_exceeded")
                raise WorkerSupervisorError("Worker v0.5 output limit exceeded") from None
            except subprocess.TimeoutExpired:
                self._audit("timed_out")
                raise WorkerSupervisorError("Worker v0.5 execution timed out") from None
            except Exception:
                self._audit("failed")
                raise WorkerSupervisorError("Worker v0.5 could not be started") from None
            code = int(completed.returncode)
            outcome = "finish_transition_accepted" if code == 0 else "no_task_or_rejected" if code == 2 else "failed"
            self._audit(outcome)
            return {"status": "finish_transition_accepted" if code == 0 else outcome,
                    "returncode": code,
                    "stdout": _safe_output(completed.stdout, self.output_limit),
                    "stderr": _safe_output(completed.stderr, self.output_limit)}
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)
