"""Short-lived, session-scoped approval gate for Worker v0.5 execution."""
from __future__ import annotations
import threading
import time
from dataclasses import dataclass

CAPABILITY = "worker.v05.run_once"

@dataclass
class _Grant:
    session_id: str
    expires_at: float
    remaining_uses: int

class WorkerPolicy:
    """Fail-closed, in-memory grants; trusted orchestration must call grant().

    This is not an identity provider. Call grant only after independently
    recording explicit user approval for this exact capability and session.
    """
    def __init__(self, *, clock=time.time):
        self._clock = clock
        self._lock = threading.RLock()
        self._grants: dict[str, _Grant] = {}

    def grant(self, *, approval_id: str, session_id: str,
              ttl_seconds: int = 120, max_uses: int = 1) -> None:
        for value, name in ((approval_id, "approval_id"), (session_id, "session_id")):
            if not isinstance(value, str) or not value or len(value) > 128:
                raise ValueError(f"{name} must be a non-empty string of at most 128 characters")
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int) or not 1 <= ttl_seconds <= 900:
            raise ValueError("ttl_seconds must be an integer from 1 to 900")
        if isinstance(max_uses, bool) or not isinstance(max_uses, int) or not 1 <= max_uses <= 10:
            raise ValueError("max_uses must be an integer from 1 to 10")
        with self._lock:
            self._grants[approval_id] = _Grant(session_id, self._clock() + ttl_seconds, max_uses)

    def revoke(self, approval_id: str) -> bool:
        with self._lock:
            return self._grants.pop(approval_id, None) is not None

    def __call__(self, request: dict) -> bool:
        if not isinstance(request, dict):
            return False
        if (request.get("capability_id") != CAPABILITY
                or request.get("permission") != "worker_execute"
                or request.get("autonomous") is not False):
            return False
        session_id, approval_id = request.get("session_id"), request.get("approval_id")
        if not isinstance(session_id, str) or not isinstance(approval_id, str):
            return False
        with self._lock:
            now = self._clock()
            for key, grant in list(self._grants.items()):
                if now >= grant.expires_at or grant.remaining_uses <= 0:
                    self._grants.pop(key, None)
            grant = self._grants.get(approval_id)
            if not grant or grant.session_id != session_id or grant.remaining_uses <= 0:
                return False
            grant.remaining_uses -= 1
            return True
