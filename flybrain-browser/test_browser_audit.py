import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from browser_audit import BrowserAuditError, SQLiteBrowserAuditJournal


class BrowserAuditJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "private" / "audit.sqlite3"
        self.journal = SQLiteBrowserAuditJournal(self.path)
        self.event = {
            "timestamp": "2026-11-30T15:00:00+00:00",
            "capability_id": "browser.chromium.read_page_text",
            "outcome": "completed",
            "target_id": "tab_123",
        }

    def tearDown(self):
        self.temp.cleanup()

    def rows(self):
        with sqlite3.connect(self.path) as db:
            return db.execute("SELECT timestamp, capability_id, outcome, target_id FROM browser_audit ORDER BY id").fetchall()

    def test_persists_only_allowlisted_metadata(self):
        self.journal(self.event)
        self.assertEqual(self.rows(), [(self.event["timestamp"], self.event["capability_id"], "completed", "tab_123")])
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_rejects_page_content_and_unknown_fields(self):
        with self.assertRaises(BrowserAuditError):
            self.journal({**self.event, "text": "private page content"})
        self.assertEqual(self.rows(), [])

    def test_rejects_unknown_capability_and_outcome(self):
        for changes in ({"capability_id": "browser.anything"}, {"outcome": "approved"}):
            with self.subTest(changes=changes), self.assertRaises(BrowserAuditError):
                self.journal({**self.event, **changes})

    def test_rejects_malformed_target_and_timestamp(self):
        for changes in ({"target_id": "../secret"}, {"timestamp": "bad"}):
            with self.subTest(changes=changes), self.assertRaises(BrowserAuditError):
                self.journal({**self.event, **changes})

    def test_rejects_symlink_path(self):
        link = Path(self.temp.name) / "linked.sqlite3"
        link.symlink_to(self.path)
        with self.assertRaises(BrowserAuditError):
            SQLiteBrowserAuditJournal(link)

    def test_appends_events_in_order(self):
        self.journal({**self.event, "outcome": "started"})
        self.journal(self.event)
        self.assertEqual([row[2] for row in self.rows()], ["started", "completed"])


if __name__ == "__main__":
    unittest.main()
