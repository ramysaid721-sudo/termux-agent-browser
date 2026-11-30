"""Real loopback HTTP integration test for the OpenAI-compatible Model Gateway."""
from __future__ import annotations

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from model_gateway import OpenAICompatibleModelGateway
from plan_gate import validate_plan


class ModelGatewayHTTPIntegrationTests(unittest.TestCase):
    def test_real_http_request_returns_plan_accepted_by_plan_gate(self):
        received = []
        plan = {
            "goal": "Inspect one local browser tab",
            "steps": [{
                "step_id": "list_tabs",
                "capability_id": "browser.chromium.list_pages",
                "arguments": {},
                "depends_on": [],
            }],
        }

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                if self.path != "/v1/chat/completions":
                    self.send_error(404)
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 65536:
                        self.send_error(413)
                        return
                    payload = json.loads(self.rfile.read(length).decode("utf-8"))
                    received.append({
                        "path": self.path,
                        "authorization": self.headers.get("Authorization"),
                        "payload": payload,
                    })
                    body = json.dumps({
                        "choices": [{
                            "message": {
                                "content": json.dumps(plan, separators=(",", ":"))
                            }
                        }]
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except Exception:
                    self.send_error(400)

            def log_message(self, format, *args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            host, port = server.server_address[:2]
            self.assertEqual(host, "127.0.0.1")
            gateway = OpenAICompatibleModelGateway(
                base_url=f"http://127.0.0.1:{port}/v1",
                model="flybrain-local-test",
                timeout_seconds=5,
                environ={},
            )
            proposal = gateway.propose_plan("List the current local Chromium tabs")
            validated = validate_plan(proposal, session_id="http-integration-session")

            self.assertEqual(validated.goal, plan["goal"])
            self.assertEqual(validated.execution_order, ("list_tabs",))
            self.assertEqual(len(received), 1)
            request = received[0]
            self.assertEqual(request["path"], "/v1/chat/completions")
            self.assertIsNone(request["authorization"])
            self.assertEqual(request["payload"]["model"], "flybrain-local-test")
            self.assertEqual(request["payload"]["temperature"], 0)
            self.assertEqual(request["payload"]["response_format"], {"type": "json_object"})
            messages = request["payload"]["messages"]
            self.assertEqual([item["role"] for item in messages], ["system", "user"])
            self.assertEqual(messages[1]["content"], "List the current local Chromium tabs")
            self.assertIn("browser.chromium.list_pages", messages[0]["content"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)
            self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main(verbosity=2)
