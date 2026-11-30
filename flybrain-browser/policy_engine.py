"""In-process, fail-closed approval gate for read-only browser capabilities."""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass

LIST_PAGES = "browser.chromium.list_pages"
READ_PAGE_TEXT = "browser.chromium.read_page_text"
ALLOWED_CAPABILITIES = frozenset({LIST_PAGES, READ_PAGE_TEXT})
TARGET_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


@dataclass
class _Grant:
    session_id: str
    capabilities: frozenset[str]
    target_ids: frozenset[str]
    expires_at: float
    remaining_uses: int


class BrowserPolicy:
    """Callable policy gate with short-lived, bounded, session-scoped grants.

    Only trusted orchestration code may call grant(), after it has recorded
    explicit user approval. This object is not an identity provider.
    """

    def __init__(self, *, clock=time.time):
        self._clock = clock
        self._lock = threading.RLock()
        self._grants: dict[str, _Grant] = {}

    def grant(
        self, *, approval_id: str, session_id: str,
        capabilities: set[str] | frozenset[str],
        target_ids: set[str] | frozenset[str] = frozenset(),
        ttl_seconds: int = 300, max_uses: int = 10,
    ) -> None:
        if not isinstance(approval_id, str) or not approval_id or len(approval_id) > 128:
            raise ValueError("invalid approval identifier")
        if not isinstance(session_id, str) or not session_id or len(session_id) > 128:
            raise ValueError("invalid session identifier")
        if isinstance(capabilities, str) or isinstance(target_ids, str):
            raise ValueError("capabilities and target IDs must be collections")
        caps = frozenset(capabilities)
        targets = frozenset(target_ids)
        if not caps or not caps.issubset(ALLOWED_CAPABILITIES):
            raise ValueError("unsupported browser capability")
        if READ_PAGE_TEXT in caps and not targets:
            raise ValueError("page-text approval requires explicit target IDs")
        if any(not isinstance(x, str) or not TARGET_ID_RE.fullmatch(x) for x in targets):
            raise ValueError("invalid target identifier")
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int) or not 1 <= ttl_seconds <= 900:
            raise ValueError("approval lifetime must be 1..900 seconds")
        if isinstance(max_uses, bool) or not isinstance(max_uses, int) or not 1 <= max_uses <= 100:
            raise ValueError("approval use limit must be 1..100")
        with self._lock:
            self._grants[approval_id] = _Grant(
                session_id, caps, targets, self._clock() + ttl_seconds, max_uses
            )

    def revoke(self, approval_id: str) -> bool:
        with self._lock:
            return self._grants.pop(approval_id, None) is not None

    def __call__(self, request: dict) -> bool:
        if not isinstance(request, dict):
            return False
        capability = request.get("capability_id")
        session_id = request.get("session_id")
        target_id = request.get("target_id")
        if not isinstance(capability, str) or capability not in ALLOWED_CAPABILITIES:
            return False
        if request.get("permission") != "browser_read" or request.get("autonomous") is not False:
            return False
        if not isinstance(session_id, str) or not session_id:
            return False
        if capability == READ_PAGE_TEXT and (
            not isinstance(target_id, str) or not TARGET_ID_RE.fullmatch(target_id)
        ):
            return False
        with self._lock:
            now = self._clock()
            for approval_id, grant in list(self._grants.items()):
                if now >= grant.expires_at or grant.remaining_uses <= 0:
                    self._grants.pop(approval_id, None)
                    continue
                if grant.session_id != session_id or capability not in grant.capabilities:
                    continue
                if capability == READ_PAGE_TEXT and target_id not in grant.target_ids:
                    continue
                grant.remaining_uses -= 1
                return True
        return False
