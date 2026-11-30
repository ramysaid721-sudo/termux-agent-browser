"""End-to-end tests for the browser policy, toolset, and durable audit wiring."""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from audit_journal import AuditJournal
from browser_toolset import BrowserReadOnlyToolset, BrowserToolError
from policy_engine import BrowserPolicy, READ_PAGE_TEXT


class BrowserPolicyAuditIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        os.chmod(self.temp.name, 0o700)
        self.journal_path = Path(self.temp.name) / "browser-audit.sqlite3"
        self.journal = AuditJournal(self.journal_path)
        self.policy = BrowserPolicy()
        self.adapter_calls = []

    def tearDown(self):
        self.temp.cleanup()

    def make_toolset(self):
        def read_page(target_id):
            self.adapter_calls.append(target_id)
            return {
                "ok": True,
                "target_id": target_id,
                "title": "Private page title",
                "url": "https://example.invalid/private",
                "text": "PRIVATE PAGE BODY",
            }

        return BrowserReadOnlyToolset(
            session_id="integration-session",
            policy_gate=self.policy,
            audit_log=self.journal,
            read_page_text_fn=read_page,
        )

    def test_unapproved_request_is_denied_before_adapter_execution(self):
        toolset = self.make_toolset()

        with self.assertRaises(BrowserToolError):
            toolset.read_page_text("tab_1")

        self.assertEqual(self.adapter_calls, [])
        self.assertTrue(self.journal.verify())

        with sqlite3.connect(self.journal_path) as db:
            rows = db.execute(
                "SELECT event_json FROM audit_events ORDER BY seq"
            ).fetchall()
        events = [json.loads(row[0]) for row in rows]
        self.assertEqual([event["outcome"] for event in events], ["denied"])

    def test_approved_target_is_bounded_audited_and_not_logged_as_content(self):
        self.policy.grant(
            approval_id="integration-approval",
            session_id="integration-session",
            capabilities={READ_PAGE_TEXT},
            target_ids={"tab_1"},
            ttl_seconds=60,
            max_uses=1,
        )
        toolset = self.make_toolset()

        result = toolset.read_page_text("tab_1")
        self.assertEqual(result["text"], "PRIVATE PAGE BODY")
        self.assertEqual(self.adapter_calls, ["tab_1"])
        self.assertTrue(self.journal.verify())

        with sqlite3.connect(self.journal_path) as db:
            rows = db.execute(
                "SELECT event_json FROM audit_events ORDER BY seq"
            ).fetchall()
        serialized = "\n".join(row[0] for row in rows)
        self.assertNotIn("PRIVATE PAGE BODY", serialized)
        self.assertNotIn("Private page title", serialized)
        self.assertNotIn("https://example.invalid/private", serialized)

        events = [json.loads(row[0]) for row in rows]
        self.assertEqual(
            [event["outcome"] for event in events],
            ["started", "completed"],
        )
        self.assertTrue(all(event["target_id"] == "tab_1" for event in events))

        # The one-use approval cannot be replayed for a second read.
        with self.assertRaises(BrowserToolError):
            toolset.read_page_text("tab_1")
        self.assertEqual(self.adapter_calls, ["tab_1"])
        self.assertTrue(self.journal.verify())


if __name__ == "__main__":
    unittest.main()
