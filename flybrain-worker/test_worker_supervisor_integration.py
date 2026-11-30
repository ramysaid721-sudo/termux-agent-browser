"""Real one-shot E2E: policy -> supervisor -> CLI -> Worker -> SQLite + audit."""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
BROWSER_DIR = HERE.parent / "flybrain-browser"
sys.path.insert(0, str(BROWSER_DIR))

from audit_journal import AuditJournal
from worker_policy import WorkerPolicy
from worker_supervisor import WorkerSupervisor


class WorkerSupervisorE2ETests(unittest.TestCase):
    def test_approved_diagnostic_runs_once_and_audits_real_transition(self):
        with tempfile.TemporaryDirectory(prefix="flybrain-supervisor-e2e-") as tmp:
            root = Path(tmp)
            worker_dir = root / "worker"
            worker_dir.mkdir(mode=0o700)
            shutil.copy2(HERE / "worker_v05.py", worker_dir / "worker_v05.py")
            shutil.copy2(HERE / "worker_cli.py", worker_dir / "worker_cli.py")

            database = root / "isolated.db"
            with sqlite3.connect(database) as db:
                db.executescript("""
                    CREATE TABLE tasks (
                        id TEXT PRIMARY KEY, name TEXT NOT NULL, payload TEXT NOT NULL,
                        status TEXT NOT NULL, created REAL NOT NULL,
                        updated REAL NOT NULL, result TEXT
                    );
                    CREATE TABLE events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT,
                        event TEXT NOT NULL, timestamp REAL NOT NULL, details TEXT
                    );
                """)
                db.execute(
                    "INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ("supervisor-e2e-1", "Isolated supervisor E2E",
                     json.dumps({"type": "diagnostic"}), "pending", 1, 1, None),
                )

            audit_dir = root / "audit"
            audit_dir.mkdir(mode=0o700)
            os.chmod(audit_dir, 0o700)
            journal = AuditJournal(audit_dir / "events.sqlite")
            policy = WorkerPolicy()
            policy.grant(approval_id="approval-e2e-1",
                         session_id="session-e2e-1", ttl_seconds=60, max_uses=1)

            supervisor = WorkerSupervisor(
                worker_dir=worker_dir,
                database=database,
                policy_gate=policy,
                audit_log=journal,
                timeout_seconds=30,
                output_limit=2048,
            )
            result = supervisor.run_once(
                session_id="session-e2e-1", approval_id="approval-e2e-1"
            )

            self.assertEqual(result["status"], "finish_transition_accepted")
            self.assertEqual(result["returncode"], 0)
            self.assertIn("FINISH_TRANSITION_ACCEPTED", result["stdout"])
            with sqlite3.connect(database) as db:
                status = db.execute(
                    "SELECT status FROM tasks WHERE id=?", ("supervisor-e2e-1",)
                ).fetchone()
                events = [row[0] for row in db.execute(
                    "SELECT event FROM events WHERE task_id=? ORDER BY id",
                    ("supervisor-e2e-1",),
                )]
                integrity = db.execute("PRAGMA integrity_check").fetchone()[0]

            self.assertEqual(status, ("completed",))
            self.assertIn("claimed", events)
            self.assertIn("completed", events)
            self.assertEqual(integrity, "ok")
            self.assertTrue(journal.verify())
            with sqlite3.connect(audit_dir / "events.sqlite") as db:
                audit_outcomes = [
                    json.loads(row[0])["outcome"]
                    for row in db.execute(
                        "SELECT event_json FROM audit_events ORDER BY seq"
                    )
                ]
            self.assertEqual(
                audit_outcomes, ["started", "finish_transition_accepted"]
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
