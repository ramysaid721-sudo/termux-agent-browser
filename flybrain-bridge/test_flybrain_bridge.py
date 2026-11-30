import importlib.util
import json
import socket
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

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

    def test_reject_boolean_level_without_writing(self):
        with self.assertRaises(ValueError):
            bridge.add_diagnostic_task(self.db_path, "bad-level", True)
        with sqlite3.connect(self.db_path) as db:
            count = db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        self.assertEqual(count, 0)

    def test_status_reports_integrity_and_counts(self):
        bridge.add_diagnostic_task(self.db_path, "status-test", 1)
        status = bridge.task_status(self.db_path)
        self.assertEqual(status["integrity"], "ok")
        self.assertEqual(status["counts"], {"pending": 1})
        self.assertEqual(len(status["recent_tasks"]), 1)


class BridgeTokenTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.config = root / "config"
        self.token_file = self.config / "bridge.token"
        self.config.mkdir(mode=0o700)
        self.config.chmod(0o700)
        self.config_patcher = mock.patch.object(bridge, "CONFIG_DIR", self.config)
        self.token_patcher = mock.patch.object(bridge, "TOKEN_FILE", self.token_file)
        self.config_patcher.start()
        self.token_patcher.start()

    def tearDown(self):
        self.token_patcher.stop()
        self.config_patcher.stop()
        self.tmp.cleanup()

    def test_creates_private_token(self):
        token = bridge.load_or_create_token()
        self.assertGreaterEqual(len(token), 40)
        self.assertEqual(self.token_file.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o700)

    def test_rejects_group_or_world_readable_existing_token(self):
        self.token_file.write_text("x" * 48, encoding="utf-8")
        self.token_file.chmod(0o644)
        with self.assertRaises(RuntimeError):
            bridge.load_or_create_token()

    def test_rejects_short_existing_token(self):
        self.token_file.write_text("short", encoding="utf-8")
        self.token_file.chmod(0o600)
        with self.assertRaises(RuntimeError):
            bridge.load_or_create_token()

    def test_rejects_token_symlink(self):
        target = self.config / "target"
        target.write_text("x" * 48, encoding="utf-8")
        target.chmod(0o600)
        self.token_file.symlink_to(target)
        with self.assertRaises(RuntimeError):
            bridge.load_or_create_token()

    def test_rejects_config_directory_symlink(self):
        real_config = self.config.with_name("real-config")
        self.config.rename(real_config)
        self.config.symlink_to(real_config, target_is_directory=True)
        with self.assertRaises(RuntimeError):
            bridge.load_or_create_token()


class BridgeHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "http.db"
        with sqlite3.connect(self.db_path) as db:
            db.execute("""
                CREATE TABLE tasks (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, payload TEXT NOT NULL,
                    status TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL,
                    result TEXT
                )
            """)
        self.token = "T" * 48
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), bridge.Handler)
        self.server.token = self.token
        self.server.db_path = self.db_path
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.tmp.cleanup()

    def request(self, path, *, method="GET", body=None, headers=None):
        req = urllib.request.Request(
            self.base + path, data=body, headers=headers or {}, method=method
        )
        try:
            with urllib.request.urlopen(req, timeout=3) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def auth(self):
        return {"Authorization": f"Bearer {self.token}"}

    def test_health_is_minimal_and_unauthenticated(self):
        status, body = self.request("/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["service"], "flybrain-bridge")
        self.assertNotIn("tasks", body)

    def test_operational_endpoint_requires_token(self):
        status, body = self.request("/v1/status")
        self.assertEqual(status, 401)
        self.assertEqual(body, {"error": "unauthorized"})

    def test_valid_diagnostic_post(self):
        headers = self.auth()
        headers["Content-Type"] = "application/json"
        status, body = self.request(
            "/v1/tasks/diagnostic", method="POST",
            body=b'{"name":"http-test","level":1}', headers=headers
        )
        self.assertEqual(status, 201)
        self.assertEqual(body["task"]["status"], "pending")

    def test_wrong_content_type_rejected(self):
        headers = self.auth()
        headers["Content-Type"] = "text/plain"
        status, body = self.request(
            "/v1/tasks/diagnostic", method="POST", body=b'{}', headers=headers
        )
        self.assertEqual(status, 400)
        self.assertEqual(body["error"], "invalid_request")

    def test_malformed_json_rejected(self):
        headers = self.auth()
        headers["Content-Type"] = "application/json"
        status, _ = self.request(
            "/v1/tasks/diagnostic", method="POST", body=b'{bad', headers=headers
        )
        self.assertEqual(status, 400)

    def test_non_object_json_rejected(self):
        headers = self.auth()
        headers["Content-Type"] = "application/json"
        status, _ = self.request(
            "/v1/tasks/diagnostic", method="POST", body=b'[]', headers=headers
        )
        self.assertEqual(status, 400)

    def test_oversized_body_rejected(self):
        headers = self.auth()
        headers["Content-Type"] = "application/json"
        body = b'{"x":"' + (b"a" * (bridge.MAX_BODY + 1)) + b'"}'
        status, _ = self.request(
            "/v1/tasks/diagnostic", method="POST", body=body, headers=headers
        )
        self.assertEqual(status, 400)

    def test_duplicate_content_length_rejected(self):
        request = (
            "POST /v1/tasks/diagnostic HTTP/1.1\r\n"
            "Host: 127.0.0.1\r\n"
            f"Authorization: Bearer {self.token}\r\n"
            "Content-Type: application/json\r\n"
            "Content-Length: 2\r\n"
            "Content-Length: 2\r\n"
            "Connection: close\r\n\r\n"
            "{}"
        ).encode("ascii")
        with socket.create_connection(("127.0.0.1", self.server.server_port), timeout=3) as client:
            client.sendall(request)
            response = client.recv(4096)
        self.assertIn(b"400", response.split(b"\\r\\n", 1)[0])

    def test_error_response_does_not_leak_exception(self):
        with mock.patch.object(bridge, "task_status", side_effect=RuntimeError("secret-path")):
            status, body = self.request("/v1/status", headers=self.auth())
        self.assertEqual(status, 500)
        self.assertEqual(body, {"error": "internal_error"})


if __name__ == "__main__":
    unittest.main()
