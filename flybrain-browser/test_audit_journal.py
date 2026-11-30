import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from audit_journal import AuditJournal, AuditJournalError


class AuditJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        os.chmod(self.temp.name, 0o700)
        self.path = Path(self.temp.name) / "audit.sqlite3"

    def tearDown(self):
        self.temp.cleanup()

    def test_append_and_verify_hash_chain(self):
        journal = AuditJournal(self.path)
        journal.append({"timestamp": "2026-11-30T00:00:00+00:00",
                        "capability_id": "browser.chromium.list_pages",
                        "outcome": "started"})
        journal.append({"timestamp": "2026-11-30T00:00:01+00:00",
                        "capability_id": "browser.chromium.list_pages",
                        "outcome": "completed"})
        self.assertTrue(journal.verify())

    def test_page_content_fields_rejected(self):
        journal = AuditJournal(self.path)
        with self.assertRaises(AuditJournalError):
            journal.append({"timestamp": "now", "capability_id": "x",
                            "outcome": "ok", "page_text": "secret"})

    def test_update_and_delete_blocked(self):
        journal = AuditJournal(self.path)
        journal.append({"timestamp": "now", "capability_id": "x", "outcome": "ok"})
        db = sqlite3.connect(self.path)
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("UPDATE audit_events SET outcome='tampered'")
        db.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("DELETE FROM audit_events")
        db.rollback()
        db.close()
        self.assertTrue(journal.verify())

    def test_detects_modified_event(self):
        journal = AuditJournal(self.path)
        journal.append({"timestamp": "now", "capability_id": "x", "outcome": "ok"})
        db = sqlite3.connect(self.path)
        db.execute("DROP TRIGGER audit_no_update")
        db.execute("UPDATE audit_events SET event_json='{}'")
        db.commit()
        db.close()
        self.assertFalse(journal.verify())

    def test_rejects_private_path_violations(self):
        os.chmod(self.temp.name, 0o755)
        with self.assertRaises(AuditJournalError):
            AuditJournal(self.path)


if __name__ == "__main__":
    unittest.main()
