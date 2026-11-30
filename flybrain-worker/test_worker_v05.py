import importlib.util
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

MODULE_PATH = Path(__file__).with_name("worker_v05.py")
spec = importlib.util.spec_from_file_location("worker_v05", MODULE_PATH)
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)

class WorkerV05Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db = w.DB
        w.DB = Path(self.tmp.name) / "test.db"
        with w.session() as db:
            db.executescript("""
                CREATE TABLE tasks (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, payload TEXT NOT NULL,
                    status TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL, result TEXT
                );
                CREATE TABLE events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT,
                    event TEXT NOT NULL, timestamp REAL NOT NULL, details TEXT
                );
            """)
        w.initialize_worker_schema()

    def tearDown(self):
        w.DB = self.old_db
        self.tmp.cleanup()

    def add(self, payload=None, status="pending", task_id="t1"):
        with w.session() as db:
            db.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?,NULL)",
                       (task_id, "test", json.dumps(payload or {"type":"diagnostic"}), status, 1.0, 1.0))
            db.execute("INSERT INTO events(task_id,event,timestamp,details) VALUES(?,?,?,?)",
                       (task_id, "created", 1.0, None))

    def state(self, task_id="t1"):
        with w.session() as db:
            return db.execute("SELECT * FROM worker_state WHERE task_id=?", (task_id,)).fetchone()

    def task(self, task_id="t1"):
        with w.session() as db:
            return db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()

    def events(self, task_id="t1"):
        with w.session() as db:
            return db.execute("SELECT event FROM events WHERE task_id=? ORDER BY id", (task_id,)).fetchall()

    def test_claim_and_finish_atomic(self):
        self.add()
        task = w.claim_task(worker_id="w1")
        self.assertEqual(task["generation"], 1)
        self.assertTrue(w.finish_task("t1", "w1", 1, result={"ok": True}))
        self.assertEqual(self.task()["status"], "completed")
        self.assertEqual(self.state()["lease_until"], 0)
        self.assertEqual(self.events()[-1][0], "completed")

    def test_stale_generation_cannot_finish(self):
        self.add()
        old = w.claim_task(worker_id="w1")
        with w.session() as db:
            db.execute("UPDATE worker_state SET lease_until=0 WHERE task_id='t1'")
        self.assertEqual(w.recover_tasks()["recovered"], 1)
        new = w.claim_task(worker_id="w2")
        self.assertGreater(new["generation"], old["generation"])
        self.assertFalse(w.finish_task("t1", "w1", old["generation"], result="stale"))
        self.assertEqual(self.task()["status"], "running")

    def test_expired_lease_cannot_finish(self):
        self.add()
        task = w.claim_task(worker_id="w1")
        with w.session() as db:
            db.execute("UPDATE worker_state SET lease_until=0 WHERE task_id='t1'")
        self.assertFalse(w.finish_task("t1", "w1", task["generation"], result="late"))

    def test_renew_rejects_invalid_durations(self):
        for value in (0, -1, float("nan"), float("inf"), True):
            with self.assertRaises(ValueError):
                w.renew_lease("t1", "w", 1, value)

    def test_claim_rejects_invalid_attempt_limit(self):
        for value in (0, -1, True, 1.5):
            with self.assertRaises(ValueError):
                w.claim_task(max_attempts=value)

    def test_claim_contention_unique_ownership(self):
        for i in range(8):
            self.add(task_id=f"t{i}")
        claimed = []
        lock = threading.Lock()
        def run(i):
            item = w.claim_task(worker_id=f"w{i}")
            if item:
                with lock:
                    claimed.append(item["id"])
        threads = [threading.Thread(target=run, args=(i,)) for i in range(16)]
        for t in threads: t.start()
        for t in threads: t.join()
        self.assertEqual(len(claimed), 8)
        self.assertEqual(len(set(claimed)), 8)

    def test_recovery_requeues_expired_once(self):
        self.add()
        w.claim_task(worker_id="w1")
        with w.session() as db:
            db.execute("UPDATE worker_state SET lease_until=0 WHERE task_id='t1'")
        self.assertEqual(w.recover_tasks(), {"recovered":1,"failed":0,"orphaned":0})
        self.assertEqual(w.recover_tasks(), {"recovered":0,"failed":0,"orphaned":0})
        self.assertEqual(self.task()["status"], "pending")

    def test_retry_exhaustion(self):
        self.add()
        w.claim_task(worker_id="w1", max_attempts=1)
        with w.session() as db:
            db.execute("UPDATE worker_state SET lease_until=0 WHERE task_id='t1'")
        self.assertEqual(w.recover_tasks()["failed"], 1)
        self.assertEqual(self.task()["status"], "failed")

    def test_orphaned_running_is_failed(self):
        self.add(status="running")
        self.assertEqual(w.recover_tasks()["orphaned"], 1)
        self.assertEqual(self.task()["status"], "failed")

    def test_non_object_payload_rejected(self):
        self.add(payload=[1,2,3])
        item = w.claim_task(worker_id="w")
        with self.assertRaises(ValueError):
            w.execute_task(item)

    def test_error_redaction_and_bound(self):
        value = w._safe_error("token=abc123 Authorization: Bearer secret-value " + "x"*2000)
        self.assertNotIn("abc123", value)
        self.assertNotIn("secret-value", value)
        self.assertLessEqual(len(value), w.ERROR_LIMIT)

    def test_event_failure_rolls_back_completion(self):
        self.add()
        w.claim_task(worker_id="w1")
        with w.session() as db:
            db.execute("CREATE TRIGGER fail_event BEFORE INSERT ON events WHEN NEW.event='completed' BEGIN SELECT RAISE(ABORT,'blocked'); END;")
        with self.assertRaises(sqlite3.IntegrityError):
            w.finish_task("t1", "w1", 1, result="ok")
        self.assertEqual(self.task()["status"], "running")
        self.assertGreater(self.state()["lease_until"], 0)

    def test_task_update_failure_rolls_back_lease_release(self):
        self.add()
        w.claim_task(worker_id="w1")
        with w.session() as db:
            db.execute("CREATE TRIGGER block_task_update BEFORE UPDATE OF status ON tasks WHEN NEW.status='completed' BEGIN SELECT RAISE(ABORT,'blocked'); END;")
        with self.assertRaises(sqlite3.IntegrityError):
            w.finish_task("t1", "w1", 1, result="ok")
        self.assertEqual(self.task()["status"], "running")
        self.assertGreater(self.state()["lease_until"], 0)

    def test_heartbeat_exception_marks_ownership_lost(self):
        self.add()
        with mock.patch.object(w, "HEARTBEAT_INTERVAL", 0.01), \\
             mock.patch.object(w, "renew_lease", side_effect=sqlite3.OperationalError("simulated busy")), \\
             mock.patch.object(w, "execute_task", side_effect=lambda task: __import__("time").sleep(0.05) or {"ok":True}), \\
             mock.patch("builtins.print"):
            self.assertFalse(w.run_once())
        self.assertEqual(self.task()["status"], "running")

    def test_thread_join_has_no_timeout(self):
        self.add()
        original_join = threading.Thread.join
        joined = []
        def observed_join(thread, *args, **kwargs):
            joined.append(kwargs.get("timeout"))
            return original_join(thread, *args, **kwargs)
        with mock.patch.object(w, "HEARTBEAT_INTERVAL", 0.01), \\
             mock.patch.object(w, "renew_lease", return_value=True), \\
             mock.patch.object(w, "execute_task", return_value={"ok":True}), \\
             mock.patch.object(threading.Thread, "join", observed_join), \\
             mock.patch("builtins.print"):
            w.run_once()
        self.assertEqual(joined, [None])

    def test_v03_worker_state_migration_adds_generation(self):
        with w.session() as db:
            db.execute("DROP TABLE worker_state")
            db.execute("""CREATE TABLE worker_state (
                task_id TEXT PRIMARY KEY, worker_id TEXT, lease_until REAL NOT NULL DEFAULT 0,
                attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL DEFAULT 3,
                updated REAL NOT NULL)""")
        w.initialize_worker_schema()
        with w.session() as db:
            columns = {row["name"] for row in db.execute("PRAGMA table_info(worker_state)")}
        self.assertIn("generation", columns)

    def test_payload_size_limit(self):
        self.add(payload={"type":"diagnostic", "padding":"x"*270000})
        item = w.claim_task(worker_id="w")
        with self.assertRaisesRegex(ValueError, "256 KiB"):
            w.execute_task(item)

if __name__ == "__main__":
    unittest.main(verbosity=2)
