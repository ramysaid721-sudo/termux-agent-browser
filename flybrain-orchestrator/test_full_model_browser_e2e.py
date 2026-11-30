"""Opt-in full-path test: real HTTP model gateway -> plan gate -> Chromium CDP.

Uses a deterministic local model server and a fresh isolated Chromium profile.
No external network, API key, user browser profile, or production database.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from runtime_cli import InteractiveApproval
import cdp_adapter
from audit_journal import AuditJournal
from browser_toolset import BrowserReadOnlyToolset
from model_gateway import OpenAICompatibleModelGateway
from orchestrator import FlyBrainOrchestrator
from policy_engine import BrowserPolicy


@unittest.skipUnless(
    os.environ.get("FLYBRAIN_RUN_FULL_E2E_TESTS") == "YES"
    and os.environ.get("FLYBRAIN_FULL_E2E_APPROVAL") == "YES",
    "set both FLYBRAIN_RUN_FULL_E2E_TESTS=YES and "
    "FLYBRAIN_FULL_E2E_APPROVAL=YES to launch isolated Chromium",
)
class FullModelToBrowserE2ETests(unittest.TestCase):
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

    @staticmethod
    def _stop_process(process):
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

    def _start_chromium(self, binary, profile):
        command = [
            binary, "--headless=new", "--no-sandbox",
            "--disable-dev-shm-usage", "--disable-gpu",
            "--disable-background-networking", "--disable-component-update",
            "--disable-default-apps", "--disable-extensions", "--disable-sync",
            "--no-first-run", "--no-default-browser-check",
            "--remote-debugging-address=127.0.0.1",
            "--remote-debugging-port=0", f"--user-data-dir={profile}",
            "about:blank",
        ]
        process = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, close_fds=True, start_new_session=True,
        )
        port_file = profile / "DevToolsActivePort"
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if process.poll() is not None:
                self._stop_process(process)
                self.fail("isolated Chromium exited before CDP became ready")
            if port_file.is_file():
                try:
                    port = int(port_file.read_text(encoding="ascii").splitlines()[0])
                except (OSError, UnicodeError, ValueError, IndexError):
                    self._stop_process(process)
                    self.fail("isolated Chromium published an invalid CDP port")
                if 1024 <= port <= 65535:
                    return process, port
            time.sleep(0.1)
        self._stop_process(process)
        self.fail("isolated Chromium did not publish a CDP endpoint within 20 seconds")

    def test_real_model_http_to_plan_gate_approval_browser_and_audit(self):
        binary = self._chromium_binary()
        plans = [{
            "goal": "List the isolated local Chromium tab",
            "steps": [{
                "step_id": "list_tabs",
                "capability_id": "browser.chromium.list_pages",
                "arguments": {},
                "depends_on": [],
            }],
        }]
        received = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path != "/v1/chat/completions" or not plans:
                    self.send_error(404)
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 65536:
                        self.send_error(413)
                        return
                    request_payload = json.loads(self.rfile.read(length).decode("utf-8"))
                    received.append({
                        "path": self.path,
                        "authorization": self.headers.get("Authorization"),
                        "payload": request_payload,
                    })
                    plan = plans.pop(0)
                    body = json.dumps({
                        "choices": [{"message": {"content": json.dumps(plan, separators=(",", ":"))}}]
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except Exception:
                    self.send_error(400)

            def log_message(self, format, *args):
                return

        http_server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        http_server.daemon_threads = True
        http_thread = threading.Thread(target=http_server.serve_forever, daemon=True)
        http_thread.start()

        with tempfile.TemporaryDirectory(prefix="flybrain-full-e2e-") as temporary:
            root = Path(temporary)
            os.chmod(root, 0o700)
            profile = root / "chromium-profile"
            profile.mkdir(mode=0o700)
            process = None
            try:
                process, cdp_port = self._start_chromium(binary, profile)
                session_id = "full-model-browser-e2e"
                policy = BrowserPolicy()
                journal = AuditJournal(root / "events.sqlite3")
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
                    list_pages_fn=lambda: cdp_adapter.list_pages(host="127.0.0.1", port=cdp_port),
                    read_page_text_fn=lambda target_id: cdp_adapter.read_page_text(
                        target_id, host="127.0.0.1", port=cdp_port
                    ),
                )
                http_host, http_port = http_server.server_address[:2]
                self.assertEqual(http_host, "127.0.0.1")
                gateway = OpenAICompatibleModelGateway(
                    base_url=f"http://127.0.0.1:{http_port}/v1",
                    model="flybrain-full-e2e-local",
                    timeout_seconds=5,
                    environ={},
                )
                agent = FlyBrainOrchestrator(
                    model_gateway=gateway, browser_tools=tools,
                    approval_gate=approval, audit_log=journal,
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

                plans.append({
                    "goal": "Read visible text from the isolated blank tab",
                    "steps": [{
                        "step_id": "read_blank",
                        "capability_id": "browser.chromium.read_page_text",
                        "arguments": {"target_id": target_id},
                        "depends_on": [],
                    }],
                })
                read = agent.run(
                    goal="Read visible text from the isolated local Chromium tab",
                    session_id=session_id,
                )
                self.assertEqual(read["status"], "completed")
                page_result = read["steps"]["read_blank"]["result"]
                self.assertEqual(page_result["target_id"], target_id)
                self.assertEqual(page_result["text"], "")
                self.assertEqual(len(received), 2)
                self.assertEqual(len(approval_prompts), 2)
                self.assertTrue(all(item["path"] == "/v1/chat/completions" for item in received))
                self.assertTrue(all(item["authorization"] is None for item in received))
                self.assertTrue(all(
                    item["payload"]["model"] == "flybrain-full-e2e-local"
                    and item["payload"]["temperature"] == 0
                    and item["payload"]["response_format"] == {"type": "json_object"}
                    for item in received
                ))
                self.assertTrue(all(
                    [message["role"] for message in item["payload"]["messages"]]
                    == ["system", "user"]
                    for item in received
                ))
                self.assertEqual(
                    received[0]["payload"]["messages"][1]["content"],
                    "List the isolated local Chromium page targets",
                )
                self.assertEqual(
                    received[1]["payload"]["messages"][1]["content"],
                    "Read visible text from the isolated local Chromium tab",
                )
                self.assertTrue(all(
                    "browser.chromium.list_pages" in item["payload"]["messages"][0]["content"]
                    or "browser.chromium.read_page_text" in item["payload"]["messages"][0]["content"]
                    for item in received
                ))
                self.assertTrue(journal.verify())

                with sqlite3.connect(journal.path) as db:
                    events = [
                        json.loads(row[0])
                        for row in db.execute(
                            "SELECT event_json FROM audit_events ORDER BY seq"
                        )
                    ]
                outcomes = [event["outcome"] for event in events]
                self.assertEqual(outcomes.count("plan_accepted"), 2)
                self.assertEqual(outcomes.count("step_completed"), 2)
                self.assertNotIn("about:blank", json.dumps(events, sort_keys=True))
                self.assertNotIn('"text":', json.dumps(events, sort_keys=True))
                self.assertEqual(plans, [])
            finally:
                if process is not None:
                    self._stop_process(process)
                http_server.shutdown()
                http_server.server_close()
                http_thread.join(timeout=3)
                self.assertFalse(http_thread.is_alive())


if __name__ == "__main__":
    unittest.main(verbosity=2)
