import contextlib
import io
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import worker_cli


class WorkerCliTests(unittest.TestCase):
    def test_parser_requires_explicit_command(self):
        with self.assertRaises(SystemExit):
            worker_cli.main([])

    def test_show_db_does_not_run_worker(self):
        fake = types.SimpleNamespace(DB=Path("/tmp/flybrain-test.db"),
                                     run_once=mock.Mock())
        output = io.StringIO()
        with mock.patch.dict(sys.modules, {"worker_v05": fake}):
            with contextlib.redirect_stdout(output):
                self.assertEqual(worker_cli.main(["show-db"]), 0)
        fake.run_once.assert_not_called()
        self.assertIn("/tmp/flybrain-test.db", output.getvalue())

    def test_run_once_invokes_exactly_one_worker_iteration(self):
        fake = types.SimpleNamespace(DB=Path("/tmp/flybrain-test.db"),
                                     run_once=mock.Mock(return_value=True))
        with mock.patch.dict(sys.modules, {"worker_v05": fake}):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(worker_cli.main(["run-once"]), 0)
        fake.run_once.assert_called_once_with()

    def test_database_override_is_set_before_worker_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = types.SimpleNamespace(DB=Path(tmp) / "custom.db",
                                         run_once=mock.Mock(return_value=True))
            with mock.patch.dict(sys.modules, {"worker_v05": fake}):
                with mock.patch.dict(os.environ, {}, clear=False):
                    os.environ.pop("FLYBRAIN_DB_PATH", None)
                    with contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(
                            worker_cli.main(["--database", str(Path(tmp) / "custom.db"), "show-db"]),
                            0,
                        )
                    self.assertEqual(
                        os.environ["FLYBRAIN_DB_PATH"],
                        str(Path(tmp) / "custom.db"),
                    )
            fake.run_once.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
