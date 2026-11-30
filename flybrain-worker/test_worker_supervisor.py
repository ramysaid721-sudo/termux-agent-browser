import fcntl
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from worker_supervisor import WorkerSupervisor, WorkerSupervisorError, CAPABILITY_ID, _run_bounded, _OutputLimitExceeded

class WorkerSupervisorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.worker_dir = root / "worker"
        self.worker_dir.mkdir()
        (self.worker_dir / "worker_cli.py").write_text("# test stub\n", encoding="utf-8")
        self.database = root / "flybrain.db"
        self.database.write_bytes(b"test-db-placeholder")
        self.events, self.requests = [], []
        self.runner = mock.Mock(return_value=subprocess.CompletedProcess(
            args=["python"], returncode=0,
            stdout="WORKER_RUN_ONCE: FINISH_TRANSITION_ACCEPTED\n", stderr=""))
        def policy(request):
            self.requests.append(dict(request))
            return True
        self.supervisor = WorkerSupervisor(worker_dir=self.worker_dir,
            database=self.database, policy_gate=policy,
            audit_log=self.events.append, runner=self.runner)

    def tearDown(self):
        self.tmp.cleanup()

    def test_runs_only_fixed_cli_and_explicit_database(self):
        result = self.supervisor.run_once(session_id="session-1", approval_id="approval-1")
        self.assertEqual(result["status"], "finish_transition_accepted")
        args, kwargs = self.runner.call_args
        self.assertEqual(args[0][-3:], ["--database", str(self.database), "run-once"])
        self.assertEqual(kwargs["output_limit"], 4096)
        self.assertEqual(kwargs["timeout"], 45)
        self.assertEqual(kwargs["env"]["FLYBRAIN_DB_PATH"], str(self.database))
        self.assertEqual(self.requests[0]["capability_id"], CAPABILITY_ID)
        self.assertIs(self.requests[0]["autonomous"], False)
        self.assertEqual([e["outcome"] for e in self.events], ["started", "finish_transition_accepted"])

    def test_policy_denial_never_starts_process(self):
        self.supervisor.policy_gate = lambda request: False
        with self.assertRaises(WorkerSupervisorError):
            self.supervisor.run_once(session_id="s", approval_id="a")
        self.runner.assert_not_called()
        self.assertEqual(self.events[-1]["outcome"], "denied")

    def test_audit_start_failure_prevents_process(self):
        def broken(event):
            raise OSError("disk unavailable")
        self.supervisor.audit_log = broken
        with self.assertRaises(WorkerSupervisorError):
            self.supervisor.run_once(session_id="s", approval_id="a")
        self.runner.assert_not_called()

    def test_nonzero_exit_is_not_reported_as_success(self):
        self.runner.return_value = subprocess.CompletedProcess(args=[], returncode=2, stdout="", stderr="")
        result = self.supervisor.run_once(session_id="s", approval_id="a")
        self.assertEqual(result["status"], "no_task_or_rejected")
        self.assertEqual(self.events[-1]["outcome"], "no_task_or_rejected")

    def test_output_is_bounded_and_redacted(self):
        self.runner.return_value = subprocess.CompletedProcess(args=[], returncode=1,
            stdout="token=secret-value " + "x" * 500,
            stderr="Authorization: Bearer abc123")
        result = self.supervisor.run_once(session_id="s", approval_id="a")
        self.assertNotIn("secret-value", result["stdout"])
        self.assertNotIn("abc123", result["stderr"])
        self.assertLessEqual(len(result["stdout"]), 4096)
        self.assertLessEqual(len(result["stderr"]), 4096)

    def test_missing_database_is_rejected(self):
        with self.assertRaises(ValueError):
            WorkerSupervisor(worker_dir=self.worker_dir,
                database=self.worker_dir / "missing.db",
                policy_gate=lambda r: True, audit_log=self.events.append)

    def test_empty_approval_context_is_rejected(self):
        with self.assertRaises(ValueError):
            self.supervisor.run_once(session_id="", approval_id="a")
        self.runner.assert_not_called()

    def test_existing_supervisor_lock_blocks_execution(self):
        lock_path = self.worker_dir / ".worker-v05-supervisor.lock"
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(WorkerSupervisorError):
                self.supervisor.run_once(session_id="s", approval_id="a")
            self.runner.assert_not_called()
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def test_policy_exception_is_audited_and_denied(self):
        def broken(request):
            raise RuntimeError("internal detail")
        self.supervisor.policy_gate = broken
        with self.assertRaises(WorkerSupervisorError):
            self.supervisor.run_once(session_id="s", approval_id="a")
        self.runner.assert_not_called()
        self.assertEqual(self.events[-1]["outcome"], "policy_error")

    def test_real_runner_enforces_output_limit_during_capture(self):
        with self.assertRaises(_OutputLimitExceeded):
            _run_bounded([sys.executable, "-c", "print('x' * 1000)"],
                cwd=str(self.worker_dir), env=os.environ.copy(), timeout=5, output_limit=128)

    def test_runner_timeout_is_audited(self):
        self.runner.side_effect = subprocess.TimeoutExpired(cmd="worker", timeout=45)
        with self.assertRaises(WorkerSupervisorError):
            self.supervisor.run_once(session_id="s", approval_id="a")
        self.assertEqual(self.events[-1]["outcome"], "timed_out")

if __name__ == "__main__":
    unittest.main(verbosity=2)
