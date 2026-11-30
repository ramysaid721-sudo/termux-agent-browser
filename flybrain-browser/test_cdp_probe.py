import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import cdp_probe


class FixtureHandler(BaseHTTPRequestHandler):
    payload = {}
    status = 200
    location = None
    body_override = None

    def do_GET(self):
        if self.path != "/json/version":
            self.send_error(404)
            return
        self.send_response(self.status)
        if self.location:
            self.send_header("Location", self.location)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        if self.body_override is not None:
            self.wfile.write(self.body_override)
        else:
            self.wfile.write(json.dumps(self.payload).encode())

    def log_message(self, *args):
        pass


class CDPProbeTests(unittest.TestCase):
    def setUp(self):
        FixtureHandler.payload = {
            "Browser": "Chromium/158.0.0.0",
            "Protocol-Version": "1.3",
            "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/browser/private-token",
        }
        FixtureHandler.status = 200
        FixtureHandler.location = None
        FixtureHandler.body_override = None
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def test_success_returns_identity_but_redacts_websocket_path(self):
        FixtureHandler.payload["webSocketDebuggerUrl"] = (
            f"ws://127.0.0.1:{self.port}/devtools/browser/private-token"
        )
        result = cdp_probe.probe(port=self.port)
        self.assertTrue(result["ok"])
        self.assertEqual(result["browser"], "Chromium/158.0.0.0")
        self.assertTrue(result["websocket_available"])
        self.assertTrue(result["websocket_url_redacted"])
        self.assertNotIn("private-token", json.dumps(result))

    def test_rejects_non_loopback_host_before_network_access(self):
        with self.assertRaises(cdp_probe.ProbeError):
            cdp_probe.probe(host="192.0.2.1", port=self.port)

    def test_rejects_non_loopback_websocket_endpoint(self):
        FixtureHandler.payload["webSocketDebuggerUrl"] = (
            f"ws://192.0.2.1:{self.port}/devtools/browser/token"
        )
        with self.assertRaises(cdp_probe.ProbeError):
            cdp_probe.probe(port=self.port)

    def test_rejects_wrong_websocket_port(self):
        FixtureHandler.payload["webSocketDebuggerUrl"] = (
            "ws://127.0.0.1:9222/devtools/browser/token"
        )
        with self.assertRaises(cdp_probe.ProbeError):
            cdp_probe.probe(port=self.port)

    def test_rejects_redirect(self):
        FixtureHandler.status = 302
        FixtureHandler.location = "http://example.com/"
        with self.assertRaises(cdp_probe.ProbeError):
            cdp_probe.probe(port=self.port)

    def test_rejects_oversized_response(self):
        FixtureHandler.body_override = b"x" * (cdp_probe.MAX_RESPONSE_BYTES + 1)
        with self.assertRaises(cdp_probe.ProbeError):
            cdp_probe.probe(port=self.port)

    def test_rejects_invalid_json(self):
        FixtureHandler.body_override = b"{not-json"
        with self.assertRaises(cdp_probe.ProbeError):
            cdp_probe.probe(port=self.port)


if __name__ == "__main__":
    unittest.main()
