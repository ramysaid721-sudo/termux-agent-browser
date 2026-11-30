import importlib.util
import sqlite3
import tempfile
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).with_name("flybrain_bridge.py")
SPEC = importlib.util.spec_from_file_location("flybrain_bridge", MODULE_PATH)
bridge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bridge)


class BridgeDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test.db"
        with sqlite3.connect(self.db_path) as db:
            db.execute("""
                CREATE TABLE tasks (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created REAL NOT NULL,
                    updated REAL NOT NULL,
                    result TEXT
                )
            """)

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_diagnostic_task(self):
        task = bridge.add_diagnostic_task(self.db_path, "unit-test", 2)
        self.assertEqual(task["status"], "pending")
        with sqlite3.connect(self.db_path) as db:
            row = db.execute(
                "SELECT name,payload,status FROM tasks WHERE id=?",
                (task["id"],),
            ).fetchone()
        self.assertEqual(row[0], "unit-test")
        self.assertIn('"type": "diagnostic"', row[1])
        self.assertEqual(row[2], "pending")

    def test_reject_invalid_level_without_writing(self):
        with self.assertRaises(ValueError):
            bridge.add_diagnostic_task(self.db_path, "bad-level", 99)
        with sqlite3.connect(self.db_path) as db:
            count = db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        self.assertEqual(count, 0)

    def test_status_reports_integrity_and_counts(self):
        bridge.add_diagnostic_task(self.db_path, "status-test", 1)
        status = bridge.task_status(self.db_path)
        self.assertEqual(status["integrity"], "ok")
        self.assertEqual(status["counts"], {"pending": 1})
        self.assertEqual(len(status["recent_tasks"]), 1)


if __name__ == "__main__":
    unittest.main()
