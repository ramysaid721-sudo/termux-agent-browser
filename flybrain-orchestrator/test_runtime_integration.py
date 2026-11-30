import json
import os
import tempfile
import unittest
from pathlib import Path

# Import the runtime host first: it adds the sibling browser package to sys.path.
from runtime_cli import InteractiveApproval
from audit_journal import AuditJournal
from browser_toolset import BrowserReadOnlyToolset, BrowserToolError
from orchestrator import FlyBrainOrchestrator
from policy_engine import BrowserPolicy


class FixedModel:
    def __init__(self, plan):
        self.plan = plan
    def propose_plan(self, goal):
        return self.plan


class RuntimeIntegrationTests(unittest.TestCase):
    def test_model_to_real_policy_toolset_audit_end_to_end(self):
        with tempfile.TemporaryDirectory() as temp:
            os.chmod(temp, 0o700)
            journal = AuditJournal(Path(temp) / "events.sqlite3")
            policy = BrowserPolicy()
            adapter_calls = []

            def read_page(target_id):
                adapter_calls.append(target_id)
                return {
                    "ok": True,
                    "target_id": target_id,
                    "title": "Confidential example title",
                    "url": "https://example.invalid/private?token=secret",
                    "text": "Confidential page body",
                }

            tools = BrowserReadOnlyToolset(
                session_id="integration-session",
                policy_gate=policy,
                audit_log=journal,
                read_page_text_fn=read_page,
            )
            approval = InteractiveApproval(
                policy=policy, input_fn=lambda _: "YES", output_fn=lambda _: None,
            )
            plan = {
                "goal": "Read one explicitly approved local tab",
                "steps": [{
                    "step_id": "read_1",
                    "capability_id": "browser.chromium.read_page_text",
                    "arguments": {"target_id": "tab_7"},
                    "depends_on": [],
                }],
            }
            agent = FlyBrainOrchestrator(
                model_gateway=FixedModel(plan),
                browser_tools=tools,
                approval_gate=approval,
                audit_log=journal,
            )
            result = agent.run(
                goal="Read the content of the selected tab",
                session_id="integration-session",
            )

            self.assertEqual(result["status"], "completed")
            self.assertEqual(adapter_calls, ["tab_7"])
            self.assertEqual(result["steps"]["read_1"]["result"]["text"], "Confidential page body")
            self.assertTrue(journal.verify())

            import sqlite3
            with sqlite3.connect(journal.path) as db:
                events = [json.loads(row[0]) for row in db.execute(
                    "SELECT event_json FROM audit_events ORDER BY seq"
                )]
            self.assertEqual(
                [event["outcome"] for event in events],
                ["plan_accepted", "step_started", "started", "completed",
                 "step_completed"],
            )
            serialized = json.dumps(events)
            for secret in ("Confidential page body", "Confidential example title",
                           "https://example.invalid/private", "token=secret"):
                self.assertNotIn(secret, serialized)

            # The one-use grant is consumed; direct replay is denied and audited.
            with self.assertRaises(BrowserToolError):
                tools.read_page_text("tab_7")
            self.assertEqual(adapter_calls, ["tab_7"])
            self.assertTrue(journal.verify())


if __name__ == "__main__":
    unittest.main(verbosity=2)
