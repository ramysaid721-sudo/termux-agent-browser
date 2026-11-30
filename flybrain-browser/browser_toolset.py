"""Policy-gated, read-only tool boundary for the local Chromium adapter."""
from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable, Mapping
from typing import Any

import cdp_adapter

TARGET_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


class BrowserToolError(RuntimeError):
    """Sanitized error from the policy-gated browser tool boundary."""


class BrowserReadOnlyToolset:
    """Expose only page listing and visible-text reading behind policy/audit."""

    def __init__(
        self,
        *,
        session_id: str,
        policy_gate: Callable[[Mapping[str, Any]], bool],
        audit_log: Callable[[Mapping[str, Any]], None],
        list_pages_fn: Callable[[], dict] | None = None,
        read_page_text_fn: Callable[[str], dict] | None = None,
    ) -> None:
        if not isinstance(session_id, str) or not session_id or len(session_id) > 128:
            raise TypeError("a valid session_id is required")
        if not callable(policy_gate) or not callable(audit_log):
            raise TypeError("policy_gate and audit_log callbacks are required")
        self._session_id = session_id
        self._policy_gate = policy_gate
        self._audit_log = audit_log
        self._list_pages = list_pages_fn if list_pages_fn is not None else cdp_adapter.list_pages
        self._read_page_text = read_page_text_fn if read_page_text_fn is not None else cdp_adapter.read_page_text

    @staticmethod
    def _timestamp() -> str:
        return dt.datetime.now(dt.timezone.utc).isoformat()

    def _audit(self, action: str, outcome: str, target_id: str | None = None) -> None:
        event = {"timestamp": self._timestamp(), "capability_id": action, "outcome": outcome}
        if target_id is not None:
            event["target_id"] = target_id
        try:
            self._audit_log(event)
        except Exception:
            raise BrowserToolError("Browser audit logging failed; operation halted") from None

    def _authorize(self, action: str, target_id: str | None = None) -> None:
        request = {
            "capability_id": action,
            "permission": "browser_read",
            "autonomous": False,
            "session_id": self._session_id,
            "target_id": target_id,
        }
        try:
            allowed = self._policy_gate(request)
        except Exception:
            self._audit(action, "policy_error", target_id)
            raise BrowserToolError("Browser policy evaluation failed; operation denied") from None
        if allowed is not True:
            self._audit(action, "denied", target_id)
            raise BrowserToolError("Browser operation was not authorized")

    def list_pages(self) -> dict:
        action = "browser.chromium.list_pages"
        self._authorize(action)
        self._audit(action, "started")
        try:
            result = self._list_pages()
            if not isinstance(result, dict) or result.get("ok") is not True:
                raise BrowserToolError("Browser page listing failed")
        except BrowserToolError:
            self._audit(action, "failed")
            raise
        except Exception:
            self._audit(action, "failed")
            raise BrowserToolError("Browser page listing failed") from None
        self._audit(action, "completed")
        return result

    def read_page_text(self, target_id: str) -> dict:
        action = "browser.chromium.read_page_text"
        if not isinstance(target_id, str) or not TARGET_ID_RE.fullmatch(target_id):
            self._audit(action, "invalid_target")
            raise BrowserToolError("Invalid browser target identifier")
        self._authorize(action, target_id)
        self._audit(action, "started", target_id)
        try:
            result = self._read_page_text(target_id)
            if not isinstance(result, dict) or result.get("ok") is not True:
                raise BrowserToolError("Browser page reading failed")
        except BrowserToolError:
            self._audit(action, "failed", target_id)
            raise
        except Exception:
            self._audit(action, "failed", target_id)
            raise BrowserToolError("Browser page reading failed") from None
        self._audit(action, "completed", target_id)
        return result
