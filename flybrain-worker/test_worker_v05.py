import importlib.util, json, sqlite3, tempfile, threading, unittest
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location("worker_v05", Path(__file__).with_name("worker_v05.py"))
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)

class WorkerV05Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db = w.DB
        w.DB = Path(self.tmp.name) / "test.db"
        with w.session() as db:
            db.executescript("""
                CREATE TABLE tasks(id TEXT PRIMARY KEY,name TEXT NOT NULL,payload TEXT NOT NULL,
                    status TEXT NOT NULL,created REAL NOT NULL,updated REAL NOT NULL,result TEXT);
                CREATE TABLE events(id INTEGER PRIMARY KEY AUTOINCREMENT,task_id TEXT,
                    event TEXT NOT NULL,timestamp REAL NOT NULL,details TEXT);
            """)
        w.initialize_worker_schema()

    def tearDown(self):
        w.DB = self.old_db
        self.tmp.cleanup()

    def add(self, payload=None, status="pending", task_id="t1"):
        with w.session() as db:
            db.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?,NULL)",
                (task_id,"test",json.dumps(payload if payload is not None else {"type":"diagnostic"}),status,1,1))
            db.execute("INSERT INTO events(task_id,event,timestamp) VALUES(?,?,?)",(task_id,"created",1))

    def row(self, table, task_id="t1"):
        with w.session() as db:
            return db.execute(f"SELECT * FROM {table} WHERE " +
                ("id=?" if table=="tasks" else "task_id=?"),(task_id,)).fetchone()

    def test_claim_finish_and_atomic_state(self):
        self.add()
        task=w.claim_task(worker_id="w1")
        self.assertEqual(task["generation"],1)
        self.assertTrue(w.finish_task("t1","w1",1,result={"ok":True}))
        self.assertEqual(self.row("tasks")["status"],"completed")
        self.assertEqual(self.row("worker_state")["lease_until"],0)

    def test_stale_generation_fenced(self):
        self.add()
        old=w.claim_task(worker_id="old")
        with w.session() as db: db.execute("UPDATE worker_state SET lease_until=0")
        w.recover_tasks()
        new=w.claim_task(worker_id="new")
        self.assertGreater(new["generation"],old["generation"])
        self.assertFalse(w.finish_task("t1","old",old["generation"],result="stale"))

    def test_expired_owner_cannot_finish(self):
        self.add()
        t=w.claim_task(worker_id="w")
        with w.session() as db: db.execute("UPDATE worker_state SET lease_until=0")
        self.assertFalse(w.finish_task("t1","w",t["generation"],result="late"))

    def test_claim_contention_has_unique_owners(self):
        for i in range(8): self.add(task_id=f"t{i}")
        got=[]; lock=threading.Lock()
        def claim(i):
            item=w.claim_task(worker_id=f"w{i}")
            if item:
                with lock: got.append(item["id"])
        threads=[threading.Thread(target=claim,args=(i,)) for i in range(16)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(len(got),8); self.assertEqual(len(set(got)),8)

    def test_recovery_requeues_expired_once(self):
        self.add(); w.claim_task(worker_id="w")
        with w.session() as db: db.execute("UPDATE worker_state SET lease_until=0")
        self.assertEqual(w.recover_tasks(),{"recovered":1,"failed":0,"orphaned":0})
        self.assertEqual(w.recover_tasks(),{"recovered":0,"failed":0,"orphaned":0})

    def test_retry_exhaustion(self):
        self.add(); w.claim_task(worker_id="w",max_attempts=1)
        with w.session() as db: db.execute("UPDATE worker_state SET lease_until=0")
        self.assertEqual(w.recover_tasks()["failed"],1)
        self.assertEqual(self.row("tasks")["status"],"failed")

    def test_exhausted_oldest_task_does_not_block_next_pending_task(self):
        self.add(task_id="exhausted")
        self.add(task_id="available")
        with w.session() as db:
            db.execute("""INSERT INTO worker_state
                (task_id,worker_id,lease_until,attempts,max_attempts,updated,generation)
                VALUES('exhausted','old',0,3,3,1,3)""")
        claimed=w.claim_task(worker_id="new")
        self.assertEqual(claimed["id"],"available")
        self.assertEqual(self.row("tasks","exhausted")["status"],"failed")
        self.assertEqual(self.row("tasks","available")["status"],"running")

    def test_orphaned_running_fails(self):
        self.add(status="running")
        self.assertEqual(w.recover_tasks()["orphaned"],1)
        self.assertEqual(self.row("tasks")["status"],"failed")

    def test_invalid_lease_attempt_and_fencing_inputs(self):
        for v in (0,-1,float("nan"),float("inf"),True):
            with self.assertRaises(ValueError): w.renew_lease("x","w",1,v)
        for v in (0,-1,True,1.5):
            with self.assertRaises(ValueError): w.claim_task(max_attempts=v)
        for generation in (0,-1,True,1.5):
            with self.assertRaises(ValueError): w.renew_lease("t1","w",generation)
            with self.assertRaises(ValueError): w.finish_task("t1","w",generation)
        for task_id, worker_id in (("", "w"), ("t1", "")):
            with self.assertRaises(ValueError): w.renew_lease(task_id,worker_id,1)
            with self.assertRaises(ValueError): w.finish_task(task_id,worker_id,1)

    def test_empty_worker_id_is_rejected_not_replaced(self):
        self.add()
        with self.assertRaises(ValueError):
            w.claim_task(worker_id="")
        self.assertEqual(self.row("tasks")["status"],"pending")

    def test_default_database_path_targets_project_root(self):
        self.assertEqual(self.old_db, Path(w.__file__).resolve().parent.parent / "flybrain.db")

    def test_non_object_and_oversized_payload_rejected(self):
        self.add(payload=[1,2]); t=w.claim_task(worker_id="w")
        with self.assertRaises(ValueError): w.execute_task(t)
        with w.session() as db: db.execute("UPDATE tasks SET status='pending',payload=? WHERE id='t1'",(json.dumps({"type":"diagnostic","p":"x"*270000}),))
        t=w.claim_task(worker_id="w2")
        with self.assertRaisesRegex(ValueError,"256 KiB"): w.execute_task(t)

    def test_event_failure_rolls_back_task_and_lease(self):
        self.add(); w.claim_task(worker_id="w")
        with w.session() as db:
            db.execute("CREATE TRIGGER fail_event BEFORE INSERT ON events WHEN NEW.event='completed' BEGIN SELECT RAISE(ABORT,'blocked'); END")
        with self.assertRaises(sqlite3.IntegrityError): w.finish_task("t1","w",1,result="ok")
        self.assertEqual(self.row("tasks")["status"],"running")
        self.assertGreater(self.row("worker_state")["lease_until"],0)

    def test_task_update_failure_rolls_back_lease_release(self):
        self.add(); w.claim_task(worker_id="w")
        with w.session() as db:
            db.execute("CREATE TRIGGER fail_task BEFORE UPDATE OF status ON tasks WHEN NEW.status='completed' BEGIN SELECT RAISE(ABORT,'blocked'); END")
        with self.assertRaises(sqlite3.IntegrityError): w.finish_task("t1","w",1,result="ok")
        self.assertGreater(self.row("worker_state")["lease_until"],0)

    def test_heartbeat_exception_fails_closed(self):
        self.add()
        with (mock.patch.object(w,"HEARTBEAT_INTERVAL",0.01),
              mock.patch.object(w,"renew_lease",side_effect=sqlite3.OperationalError("busy")),
              mock.patch.object(w,"execute_task",side_effect=lambda t: __import__("time").sleep(.05) or {"ok":True}),
              mock.patch("builtins.print")):
            self.assertFalse(w.run_once())
        self.assertEqual(self.row("tasks")["status"],"running")

    def test_heartbeat_join_is_unbounded(self):
        self.add()
        original=threading.Thread.join; observed=[]
        def join(thread,*args,**kwargs):
            observed.append(kwargs.get("timeout"))
            return original(thread,*args,**kwargs)
        with (mock.patch.object(w,"HEARTBEAT_INTERVAL",.01),
              mock.patch.object(w,"renew_lease",return_value=True),
              mock.patch.object(w,"execute_task",return_value={"ok":True}),
              mock.patch.object(threading.Thread,"join",join),
              mock.patch("builtins.print")):
            w.run_once()
        self.assertEqual(observed,[None])

    def test_v03_schema_migration(self):
        with w.session() as db:
            db.execute("DROP TABLE worker_state")
            db.execute("""CREATE TABLE worker_state(task_id TEXT PRIMARY KEY,worker_id TEXT,
                lease_until REAL NOT NULL DEFAULT 0,attempts INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL DEFAULT 3,updated REAL NOT NULL)""")
        w.initialize_worker_schema()
        with w.session() as db:
            cols={r["name"] for r in db.execute("PRAGMA table_info(worker_state)")}
        self.assertIn("generation",cols)

    def test_error_redaction_and_limit(self):
        value=w._safe_error("token=abc Authorization: Bearer xyz "+"x"*2000)
        self.assertNotIn("abc",value); self.assertNotIn("xyz",value)
        self.assertLessEqual(len(value),w.ERROR_LIMIT)

if __name__=="__main__":
    unittest.main(verbosity=2)
