"""Interactive, local-only approval host for FlyBrain's read-only browser agent.

The only outbound request is the explicitly acknowledged model-planning call.
Browser actions remain loopback-only and independently policy-gated.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import stat
import sys
import unicodedata
import uuid
import warnings
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BROWSER_DIR = ROOT / "flybrain-browser"
for candidate in (str(HERE), str(BROWSER_DIR)):
    if candidate not in sys.path:
        sys.path.insert(0, candidate)

from model_gateway import OpenAICompatibleModelGateway
from orchestrator import FlyBrainOrchestrator, OrchestratorError
from audit_journal import AuditJournal
from browser_toolset import BrowserReadOnlyToolset
from policy_engine import BrowserPolicy


def _private_directory(path: Path) -> None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        path.mkdir(mode=0o700)
        info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise RuntimeError("FlyBrain private directory is not a real directory")
    if info.st_mode & 0o077:
        raise RuntimeError("FlyBrain private directory permissions must be 0700")
    if hasattr(os, "getuid") and info.st_uid != os.getuid():
        raise RuntimeError("FlyBrain private directory owner mismatch")


ANSI_ESCAPE_RE = re.compile(chr(27) + r"\[[0-?]*[ -/]*[@-~]")


def _safe_console_text(value: Any, limit: int = 400) -> str:
    if not isinstance(value, str):
        return ""
    value = ANSI_ESCAPE_RE.sub("", value)
    clean = "".join(ch for ch in value if not unicodedata.category(ch).startswith("C"))
    return clean[:limit] + ("…" if len(clean) > limit else "")


class InteractiveApproval:
    """Prompt for exact step approval, then issue a one-use browser grant."""

    def __init__(self, *, policy: BrowserPolicy, input_fn: Callable[[str], str] = input,
                 output_fn: Callable[[str], None] = print) -> None:
        self.policy = policy
        self.input_fn = input_fn
        self.output_fn = output_fn

    def __call__(self, request: dict[str, Any]) -> bool:
        capability = request.get("capability_id")
        session_id = request.get("session_id")
        step_id = request.get("step_id")
        arguments = request.get("arguments")
        if (capability not in {"browser.chromium.list_pages", "browser.chromium.read_page_text"}
                or not isinstance(session_id, str) or not session_id
                or not isinstance(step_id, str) or not step_id
                or not isinstance(arguments, dict)
                or request.get("permission") != "browser_read"
                or request.get("autonomous") is not False
                or request.get("requires_approval") is not True):
            return False
        target_ids = set()
        if capability == "browser.chromium.read_page_text":
            target_id = arguments.get("target_id")
            if not isinstance(target_id, str):
                return False
            target_ids.add(target_id)
        self.output_fn("")
        self.output_fn("FlyBrain requests one read-only browser operation:")
        self.output_fn("  User goal: " + _safe_console_text(request.get("user_goal", "")))
        self.output_fn("  Proposed plan goal: " + _safe_console_text(request.get("plan_goal", "")))
        self.output_fn("  Step: " + _safe_console_text(step_id, 64))
        self.output_fn("  Capability: " + capability)
        if target_ids:
            self.output_fn("  Browser target: " + _safe_console_text(next(iter(target_ids)), 128))
        answer = self.input_fn("Approve this exact operation? Type YES: ")
        if answer != "YES":
            return False
        approval_id = str(uuid.uuid4())
        try:
            self.policy.grant(
                approval_id=approval_id,
                session_id=session_id,
                capabilities={capability},
                target_ids=target_ids,
                ttl_seconds=90,
                max_uses=1,
            )
        except Exception:
            return False
        return True


def confirm_model_transfer(
    gateway: OpenAICompatibleModelGateway,
    *,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], None] = print,
) -> bool:
    """Show the exact configured model destination before sending the task goal."""
    endpoint = _safe_console_text(gateway.base_url, 512)
    model = _safe_console_text(gateway.model, 256)
    if not endpoint or not model:
        return False
    output_fn("")
    output_fn("Model request destination:")
    output_fn("  Endpoint: " + endpoint)
    output_fn("  Model: " + model)
    output_fn("The task goal will be sent to this endpoint. API credentials are not displayed.")
    try:
        return input_fn("Continue with this model transfer? Type YES: ") == "YES"
    except (EOFError, KeyboardInterrupt):
        return False


def read_goal(*, input_fn: Callable[[str], str] | None = None) -> str | None:
    """Read a bounded task goal without echoing it or placing it in argv."""
    try:
        if input_fn is None:
            # Treat getpass fallback warnings as failure: never silently echo a goal.
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                value = getpass.getpass("Task goal (input hidden): ")
        else:
            value = input_fn("Task goal (input hidden): ")
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        return None
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or len(value) > 4000:
        return None
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run one explicitly approved FlyBrain read-only browser plan."
    )
    parser.add_argument(
        "--confirm-model-transfer", action="store_true",
        help="Acknowledge that the hidden task goal will be sent to the displayed model endpoint",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.confirm_model_transfer:
        print("Refusing model request: rerun with --confirm-model-transfer after reviewing the configured endpoint.")
        return 2

    try:
        gateway = OpenAICompatibleModelGateway()
        if not confirm_model_transfer(gateway):
            print("MODEL_TRANSFER: NOT_AUTHORIZED")
            return 2
        goal = read_goal()
        if goal is None:
            print("GOAL_INPUT: NOT_ACCEPTED")
            return 2

        private_root = Path.home() / ".flybrain"
        audit_dir = private_root / "audit"
        _private_directory(private_root)
        _private_directory(audit_dir)
        journal = AuditJournal(audit_dir / "events.sqlite3")
        browser_policy = BrowserPolicy()
        session_id = str(uuid.uuid4())
        browser_tools = BrowserReadOnlyToolset(
            session_id=session_id,
            policy_gate=browser_policy,
            audit_log=journal,
        )
        approval = InteractiveApproval(policy=browser_policy)
        agent = FlyBrainOrchestrator(
            model_gateway=gateway,
            browser_tools=browser_tools,
            approval_gate=approval,
            audit_log=journal,
        )
        result = agent.run(goal=goal, session_id=session_id)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        print("AUDIT_CHAIN_VALID: " + ("YES" if journal.verify() else "NO"))
        return 0 if result["status"] == "completed" else 1
    except (ValueError, RuntimeError, OrchestratorError) as exc:
        print("FLYBRAIN_ERROR: " + str(exc))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
