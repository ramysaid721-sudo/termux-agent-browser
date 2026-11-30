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

    def event(self, outcome="started"):
        return {"timestamp": "2026-11-30T00:00:00+00:00",
                "capability_id": "browser.chromium.list_pages",
                "outcome": outcome}

    def test_append_and_verify_hash_chain(self):
        journal = AuditJournal(self.path)
        journal.append(self.event("started"))
        journal.append(self.event("completed"))
        self.assertTrue(journal.verify())

    def test_worker_supervisor_metadata_is_supported(self):
        journal = AuditJournal(self.path)
        event = {"timestamp": "2026-11-30T00:00:00+00:00",
                 "capability_id": "worker.v05.run_once",
                 "outcome": "started"}
        journal.append(event)
        journal.append({**event, "outcome": "no_task_or_rejected"})
        journal.append({**event, "outcome": "timed_out"})
        journal.append({**event, "outcome": "output_limit_exceeded"})
        journal.append({**event, "outcome": "finish_transition_accepted"})
        self.assertTrue(journal.verify())

    def test_orchestrator_plan_and_step_metadata_is_supported(self):
        journal = AuditJournal(self.path)
        plan = {"timestamp": "2026-11-30T00:00:00+00:00",
                "capability_id": "orchestrator.plan", "outcome": "plan_accepted"}
        step = {"timestamp": "2026-11-30T00:00:00+00:00",
                "capability_id": "orchestrator.step", "outcome": "step_started",
                "step_id": "step_1"}
        journal.append(plan)
        journal.append(step)
        journal.append({**step, "outcome": "step_completed"})
        self.assertTrue(journal.verify())

    def test_orchestrator_audit_rejects_sensitive_and_invalid_step_fields(self):
        journal = AuditJournal(self.path)
        event = {"timestamp": "2026-11-30T00:00:00+00:00",
                 "capability_id": "orchestrator.step", "outcome": "step_started"}
        with self.assertRaises(AuditJournalError):
            journal.append({**event, "prompt": "private"})
        with self.assertRaises(AuditJournalError):
            journal.append({**event, "step_id": "../secret"})
        with self.assertRaises(AuditJournalError):
            journal.append({**event, "outcome": "free-form error"})

    def test_sensitive_or_unknown_fields_rejected(self):
        journal = AuditJournal(self.path)
        with self.assertRaises(AuditJournalError):
            journal.append({**self.event(), "page_text": "secret"})
        with self.assertRaises(AuditJournalError):
            journal.append({**self.event(), "outcome": "secret-bearing free text"})

    def test_update_and_delete_blocked(self):
        journal = AuditJournal(self.path)
        journal.append(self.event())
        db = sqlite3.connect(self.path)
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("UPDATE audit_events SET event_json='tampered'")
        db.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("DELETE FROM audit_events")
        db.rollback()
        db.close()
        self.assertTrue(journal.verify())

    def test_detects_modified_event_and_refuses_to_extend_chain(self):
        journal = AuditJournal(self.path)
        journal.append(self.event())
        db = sqlite3.connect(self.path)
        db.execute("DROP TRIGGER audit_no_update")
        db.execute("UPDATE audit_events SET event_json='{}'")
        db.commit()
        db.close()
        self.assertFalse(journal.verify())
        with self.assertRaises(AuditJournalError):
            journal.append(self.event("completed"))

    def test_rejects_private_path_violations(self):
        os.chmod(self.temp.name, 0o755)
        with self.assertRaises(AuditJournalError):
            AuditJournal(self.path)


if __name__ == "__main__":
    unittest.main()
