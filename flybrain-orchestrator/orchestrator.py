"""Approval-gated executor for validated FlyBrain browser plans.

The model is only a planner. This module exposes no shell, filesystem, network,
service-management, or generic worker dispatch capability.
"""
from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable, Mapping
from typing import Any

from plan_gate import PlanValidationError, validate_plan


class OrchestratorError(RuntimeError):
    """Sanitized orchestration failure."""


class FlyBrainOrchestrator:
    """Execute only the fixed read-only browser capabilities in plan_gate.

    browser_tools must be an already constructed BrowserReadOnlyToolset, whose
    own policy gate and audit callback remain mandatory. approval_gate is a
    separate trusted host callback and must return literal True per step.
    """

    def __init__(
        self,
        *,
        model_gateway: Any,
        browser_tools: Any,
        approval_gate: Callable[[Mapping[str, Any]], bool],
        audit_log: Callable[[Mapping[str, str]], None],
        max_result_chars: int = 12000,
    ) -> None:
        if not callable(getattr(model_gateway, "propose_plan", None)):
            raise TypeError("model_gateway must provide propose_plan")
        if not callable(getattr(browser_tools, "list_pages", None)) or not callable(
            getattr(browser_tools, "read_page_text", None)
        ):
            raise TypeError("browser_tools must provide the constrained browser methods")
        if not callable(approval_gate) or not callable(audit_log):
            raise TypeError("approval_gate and audit_log callbacks are required")
        if isinstance(max_result_chars, bool) or not isinstance(max_result_chars, int) or not 256 <= max_result_chars <= 50000:
            raise ValueError("max_result_chars must be an integer from 256 to 50000")
        self.model_gateway = model_gateway
        self.browser_tools = browser_tools
        self.approval_gate = approval_gate
        self.audit_log = audit_log
        self.max_result_chars = max_result_chars

    @staticmethod
    def _timestamp() -> str:
        return dt.datetime.now(dt.timezone.utc).isoformat()

    def _audit(self, capability_id: str, outcome: str, step_id: str | None = None) -> None:
        event = {"timestamp": self._timestamp(), "capability_id": capability_id, "outcome": outcome}
        if step_id is not None:
            event["step_id"] = step_id
        try:
            self.audit_log(event)
        except Exception:
            raise OrchestratorError("Durable audit logging failed; orchestration halted") from None

    def _bounded_result(self, value: Any) -> Any:
        if not isinstance(value, dict) or value.get("ok") is not True:
            raise OrchestratorError("Browser adapter returned an invalid result")
        try:
            encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
        except Exception:
            return {"status": "result_unavailable"}
        if len(encoded) > self.max_result_chars:
            return {"status": "result_truncated", "preview": encoded[:self.max_result_chars]}
        try:
            return json.loads(encoded)
        except json.JSONDecodeError:
            return {"status": "result_unavailable"}

    def run(self, *, goal: str, session_id: str) -> dict[str, Any]:
        if not isinstance(session_id, str) or not session_id.strip() or len(session_id) > 128:
            raise ValueError("a trusted session_id is required")
        try:
            proposed = self.model_gateway.propose_plan(goal)
            plan = validate_plan(proposed, session_id=session_id)
        except Exception:
            self._audit("orchestrator.plan", "plan_rejected")
            raise OrchestratorError("Planning failed validation or the model gateway failed") from None

        # No step can start unless this durable record succeeds.
        self._audit("orchestrator.plan", "plan_accepted")
        steps = {step.step_id: step for step in plan.steps}
        results: dict[str, dict[str, Any]] = {}

        for step_id in plan.execution_order:
            step = steps[step_id]
            if any(results[dep]["status"] != "completed" for dep in step.depends_on):
                self._audit("orchestrator.step", "step_skipped", step_id)
                results[step_id] = {"status": "skipped", "reason": "dependency_not_completed"}
                continue

            approval_request = {
                "capability_id": step.capability_id,
                "permission": step.permission,
                "session_id": plan.session_id,
                "user_goal": goal,
                "plan_goal": plan.goal,
                "step_id": step.step_id,
                "arguments": dict(step.arguments),
                "autonomous": False,
                "requires_approval": True,
            }
            try:
                approved = self.approval_gate(approval_request)
            except Exception:
                self._audit("orchestrator.step", "step_failed", step_id)
                raise OrchestratorError("Step approval evaluation failed; execution halted") from None
            if approved is not True:
                self._audit("orchestrator.step", "approval_required", step_id)
                results[step_id] = {"status": "approval_required"}
                continue

            self._audit("orchestrator.step", "step_started", step_id)
            try:
                if step.capability_id == "browser.chromium.list_pages":
                    output = self.browser_tools.list_pages()
                elif step.capability_id == "browser.chromium.read_page_text":
                    output = self.browser_tools.read_page_text(step.arguments["target_id"])
                else:
                    # Defense in depth if the registry and dispatcher drift.
                    raise OrchestratorError("Capability has no execution adapter")
                bounded = self._bounded_result(output)
            except Exception:
                self._audit("orchestrator.step", "step_failed", step_id)
                results[step_id] = {"status": "failed", "reason": "adapter_failed"}
                continue
            # If completion cannot be durably audited, withhold output and stop:
            # the side effect may have happened but its journal record is absent.
            self._audit("orchestrator.step", "step_completed", step_id)
            results[step_id] = {"status": "completed", "result": bounded}

        return {
            "status": "completed" if all(v["status"] == "completed" for v in results.values()) else "partial",
            "goal": plan.goal,
            "execution_order": list(plan.execution_order),
            "steps": results,
        }
