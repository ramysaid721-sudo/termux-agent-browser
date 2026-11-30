"""Strict, provider-neutral validation for model-proposed FlyBrain plans.

This module validates plans only. It never executes tools, grants approvals,
reads credentials, or interprets model output as executable code.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping

MAX_STEPS = 16
MAX_GOAL_CHARS = 1000
MAX_STEP_ID_CHARS = 64
MAX_SESSION_ID_CHARS = 128
TARGET_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
STEP_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

# Capability definitions are deliberately narrow. Discovery of a tool does
# not make it executable; these are planning contracts, not runtime grants.
CAPABILITIES = {
    "worker.v05.run_once": {
        "permission": "worker_execute",
        "arguments": frozenset(),
        "required": frozenset(),
        "autonomous": False,
    },
    "browser.chromium.list_pages": {
        "permission": "browser_read",
        "arguments": frozenset(),
        "required": frozenset(),
        "autonomous": False,
    },
    "browser.chromium.read_page_text": {
        "permission": "browser_read",
        "arguments": frozenset({"target_id"}),
        "required": frozenset({"target_id"}),
        "autonomous": False,
    },
}


class PlanValidationError(ValueError):
    """A proposed plan violates the orchestration contract."""


@dataclass(frozen=True)
class PlanStep:
    step_id: str
    capability_id: str
    permission: str
    arguments: Mapping[str, Any]
    depends_on: tuple[str, ...]
    requires_approval: bool = True
    autonomous: bool = False


@dataclass(frozen=True)
class ValidatedPlan:
    goal: str
    session_id: str
    steps: tuple[PlanStep, ...]
    execution_order: tuple[str, ...]


def _bounded_string(value: Any, name: str, maximum: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise PlanValidationError(f"{name} must be a non-empty string of at most {maximum} characters")
    return value.strip()


def _validate_json_value(value: Any, *, depth: int = 0) -> None:
    if depth > 4:
        raise PlanValidationError("argument nesting exceeds limit")
    if value is None or isinstance(value, (str, bool, int, float)):
        if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
            raise PlanValidationError("non-finite numbers are not allowed")
        if isinstance(value, str) and len(value) > 512:
            raise PlanValidationError("argument string exceeds limit")
        return
    if isinstance(value, list):
        if len(value) > 32:
            raise PlanValidationError("argument list exceeds limit")
        for item in value:
            _validate_json_value(item, depth=depth + 1)
        return
    if isinstance(value, dict):
        if len(value) > 32 or any(not isinstance(k, str) or len(k) > 64 for k in value):
            raise PlanValidationError("invalid argument object")
        for item in value.values():
            _validate_json_value(item, depth=depth + 1)
        return
    raise PlanValidationError("arguments must contain JSON-compatible values only")


def _topological_order(steps: tuple[PlanStep, ...]) -> tuple[str, ...]:
    by_id = {step.step_id: step for step in steps}
    pending = {step.step_id: set(step.depends_on) for step in steps}
    ordered: list[str] = []
    while pending:
        ready = [step.step_id for step in steps
                 if step.step_id in pending and not pending[step.step_id]]
        if not ready:
            raise PlanValidationError("plan dependencies contain a cycle")
        for step_id in ready:
            ordered.append(step_id)
            pending.pop(step_id)
            for dependencies in pending.values():
                dependencies.discard(step_id)
    return tuple(ordered)


def validate_plan(payload: Any, *, session_id: str) -> ValidatedPlan:
    """Validate an untrusted model proposal against a fixed capability allowlist.

    The session identity is supplied by trusted host code, never by the model.
    Approval IDs and permission grants are intentionally not accepted in plans.
    """
    session = _bounded_string(session_id, "session_id", MAX_SESSION_ID_CHARS)
    if not isinstance(payload, dict) or set(payload) != {"goal", "steps"}:
        raise PlanValidationError("plan must contain exactly goal and steps")
    goal = _bounded_string(payload["goal"], "goal", MAX_GOAL_CHARS)
    raw_steps = payload["steps"]
    if not isinstance(raw_steps, list) or not 1 <= len(raw_steps) <= MAX_STEPS:
        raise PlanValidationError(f"plan must contain 1..{MAX_STEPS} steps")

    parsed: list[PlanStep] = []
    seen: set[str] = set()
    for raw in raw_steps:
        if not isinstance(raw, dict) or set(raw) != {
            "step_id", "capability_id", "arguments", "depends_on"
        }:
            raise PlanValidationError("each step must contain exactly step_id, capability_id, arguments, depends_on")
        step_id = _bounded_string(raw["step_id"], "step_id", MAX_STEP_ID_CHARS)
        if not STEP_ID_RE.fullmatch(step_id) or step_id in seen:
            raise PlanValidationError("step identifiers must be unique safe identifiers")
        seen.add(step_id)

        capability_id = raw["capability_id"]
        definition = CAPABILITIES.get(capability_id) if isinstance(capability_id, str) else None
        if definition is None:
            raise PlanValidationError("capability is not registered for orchestration")
        arguments = raw["arguments"]
        if not isinstance(arguments, dict):
            raise PlanValidationError("step arguments must be an object")
        _validate_json_value(arguments)
        if set(arguments) != definition["arguments"]:
            raise PlanValidationError("step arguments do not match capability contract")
        if not definition["required"].issubset(arguments):
            raise PlanValidationError("required capability argument is missing")
        if capability_id == "browser.chromium.read_page_text":
            target_id = arguments["target_id"]
            if not isinstance(target_id, str) or not TARGET_ID_RE.fullmatch(target_id):
                raise PlanValidationError("invalid browser target identifier")

        dependencies = raw["depends_on"]
        if not isinstance(dependencies, list) or len(dependencies) > MAX_STEPS:
            raise PlanValidationError("depends_on must be a bounded list")
        if any(not isinstance(dep, str) for dep in dependencies):
            raise PlanValidationError("dependency identifiers must be strings")
        if len(set(dependencies)) != len(dependencies) or step_id in dependencies:
            raise PlanValidationError("dependencies must be unique and cannot include the step itself")

        parsed.append(PlanStep(
            step_id=step_id,
            capability_id=capability_id,
            permission=definition["permission"],
            arguments=dict(arguments),
            depends_on=tuple(dependencies),
            requires_approval=True,
            autonomous=False,
        ))

    for step in parsed:
        if any(dep not in seen for dep in step.depends_on):
            raise PlanValidationError("plan references an unknown dependency")

    steps = tuple(parsed)
    return ValidatedPlan(
        goal=goal,
        session_id=session,
        steps=steps,
        execution_order=_topological_order(steps),
    )
