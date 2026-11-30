"""Opt-in end-to-end test against a fresh, isolated local Chromium process.

This test never attaches to the user's existing browser profile. It launches
Chromium with a temporary profile, opens only about:blank, and exercises the
real CDP adapter through the policy-gated toolset and durable audit journal.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

# Import the runtime host first; it adds the sibling browser package to sys.path.
from runtime_cli import InteractiveApproval
import cdp_adapter
from audit_journal import AuditJournal
from browser_toolset import BrowserReadOnlyToolset
from orchestrator import FlyBrainOrchestrator
from policy_engine import BrowserPolicy


class IsolatedChromiumModel:
    """Deterministic model stub; the test targets the real browser adapter."""

    def __init__(self):
        self.target_id = None

    def propose_plan(self, goal):
        if self.target_id is None:
            return {
                "goal": "List the isolated local Chromium tab",
                "steps": [{
                    "step_id": "list_tabs",
                    "capability_id": "browser.chromium.list_pages",
                    "arguments": {},
                    "depends_on": [],
                }],
            }
        return {
            "goal": "Read visible text from the isolated about:blank tab",
            "steps": [{
                "step_id": "read_blank",
                "capability_id": "browser.chromium.read_page_text",
                "arguments": {"target_id": self.target_id},
                "depends_on": [],
            }],
        }


@unittest.skipUnless(
    os.environ.get("FLYBRAIN_RUN_REAL_CDP_TESTS") == "YES"
    and os.environ.get("FLYBRAIN_REAL_CDP_TEST_APPROVAL") == "YES",
    "set both FLYBRAIN_RUN_REAL_CDP_TESTS=YES and "
    "FLYBRAIN_REAL_CDP_TEST_APPROVAL=YES to launch isolated Chromium",
)
class RealChromiumIntegrationTests(unittest.TestCase):
    def _chromium_binary(self):
        configured = os.environ.get("FLYBRAIN_CHROMIUM_BIN")
        if configured:
            candidate = Path(configured).expanduser()
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
            self.fail("FLYBRAIN_CHROMIUM_BIN is not an executable file")
        for name in ("chromium", "chromium-browser", "chrome", "google-chrome"):
            found = shutil.which(name)
            if found:
                return found
        self.skipTest("no Chromium executable found on PATH")

    def _start_isolated_chromium(self, binary, profile):
        command = [
            binary,
            "--headless=new",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-default-apps",
            "--disable-extensions",
            "--disable-sync",
            "--no-first-run",
            "--no-default-browser-check",
            "--remote-debugging-address=127.0.0.1",
            "--remote-debugging-port=0",
            f"--user-data-dir={profile}",
            "about:blank",
        ]
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                start_new_session=True,
            )
        except OSError as exc:
            self.fail("isolated Chromium could not start (" + type(exc).__name__ + ")")

        port_file = profile / "DevToolsActivePort"
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if process.poll() is not None:
                self._stop_process(process)
                self.fail("isolated Chromium exited before CDP became ready")
            if port_file.is_file():
                try:
                    lines = port_file.read_text(encoding="ascii").splitlines()
                    port = int(lines[0])
                except (OSError, UnicodeError, ValueError, IndexError):
                    self._stop_process(process)
                    self.fail("isolated Chromium published an invalid CDP port")
                if 1024 <= port <= 65535:
                    return process, port
            time.sleep(0.1)

        self._stop_process(process)
        self.fail("isolated Chromium did not publish a CDP endpoint within 20 seconds")

    @staticmethod
    def _stop_process(process):
        # Kill the whole isolated process group, including Chromium children,
        # even if the initial browser process has already exited.
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        if process.poll() is None:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass

    def test_real_chromium_cdp_policy_orchestrator_audit_path(self):
        binary = self._chromium_binary()
        with tempfile.TemporaryDirectory(prefix="flybrain-cdp-e2e-") as temporary:
            root = Path(temporary)
            os.chmod(root, 0o700)
            profile = root / "chromium-profile"
            profile.mkdir(mode=0o700)
            process = None
            try:
                process, port = self._start_isolated_chromium(binary, profile)
                session_id = "real-cdp-e2e-session"
                policy = BrowserPolicy()
                journal = AuditJournal(root / "events.sqlite3")
                model = IsolatedChromiumModel()
                approval_prompts = []
                approval = InteractiveApproval(
                    policy=policy,
                    input_fn=lambda prompt: approval_prompts.append(prompt) or "YES",
                    output_fn=lambda _: None,
                )
                tools = BrowserReadOnlyToolset(
                    session_id=session_id,
                    policy_gate=policy,
                    audit_log=journal,
                    list_pages_fn=lambda: cdp_adapter.list_pages(
                        host="127.0.0.1", port=port
                    ),
                    read_page_text_fn=lambda target_id: cdp_adapter.read_page_text(
                        target_id, host="127.0.0.1", port=port
                    ),
                )
                agent = FlyBrainOrchestrator(
                    model_gateway=model,
                    browser_tools=tools,
                    approval_gate=approval,
                    audit_log=journal,
                )

                listed = agent.run(
                    goal="List the isolated local Chromium page targets",
                    session_id=session_id,
                )
                self.assertEqual(listed["status"], "completed")
                pages = listed["steps"]["list_tabs"]["result"]["pages"]
                blank_pages = [page for page in pages if page.get("url") == "about:blank"]
                self.assertEqual(len(blank_pages), 1)
                target_id = blank_pages[0]["id"]
                model.target_id = target_id

                read = agent.run(
                    goal="Read the empty visible body of the isolated about:blank page",
                    session_id=session_id,
                )
                self.assertEqual(read["status"], "completed")
                page_result = read["steps"]["read_blank"]["result"]
                self.assertEqual(page_result["target_id"], target_id)
                self.assertEqual(page_result["text"], "")
                self.assertFalse(page_result["text_truncated"])
                self.assertEqual(len(approval_prompts), 2)
                self.assertTrue(journal.verify())

                with sqlite3.connect(journal.path) as db:
                    events = [
                        json.loads(row[0])
                        for row in db.execute(
                            "SELECT event_json FROM audit_events ORDER BY seq"
                        )
                    ]
                self.assertEqual(
                    [event["outcome"] for event in events],
                    [
                        "plan_accepted", "step_started", "started", "completed",
                        "step_completed", "plan_accepted", "step_started",
                        "started", "completed", "step_completed",
                    ],
                )
                serialized = json.dumps(events, sort_keys=True)
                self.assertNotIn("about:blank", serialized)
                self.assertNotIn("\\\"text\\\":", serialized)
            finally:
                if process is not None:
                    self._stop_process(process)


if __name__ == "__main__":
    unittest.main(verbosity=2)
