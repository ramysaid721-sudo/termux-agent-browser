import json
import unittest
from unittest import mock

import cdp_adapter as adapter


class FakeWebSocket:
    def __init__(self, response):
        self.response = response
        self.sent = None
        self.timeout = None
        self.closed = False

    def settimeout(self, value):
        self.timeout = value

    def send(self, value):
        self.sent = json.loads(value)

    def recv(self):
        return json.dumps(self.response)

    def close(self):
        self.closed = True


class CDPAdapterTests(unittest.TestCase):
    def setUp(self):
        self.target_id = "page_123-abc"
        self.ws_url = f"ws://127.0.0.1:9222/devtools/page/{self.target_id}"
        self.identity = {
            "Browser": "Chromium/158.0.8127.88",
            "Protocol-Version": "1.3",
            "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/browser/private-browser-token",
        }
        self.targets = [{
            "id": self.target_id,
            "type": "page",
            "title": "Example page",
            "url": "https://example.test/path?session=secret#fragment",
            "webSocketDebuggerUrl": self.ws_url,
        }, {
            "id": "devtools_target",
            "type": "other",
            "title": "DevTools",
            "url": "devtools://devtools/",
            "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/devtools_target",
        }]

    def _mock_discovery(self):
        return mock.patch.object(
            adapter, "_http_json", side_effect=[self.identity, self.targets]
        )

    def test_list_pages_exposes_only_safe_metadata(self):
        with self._mock_discovery():
            result = adapter.list_pages()
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["pages"]), 1)
        self.assertEqual(result["pages"][0]["id"], self.target_id)
        self.assertEqual(result["pages"][0]["url"], "https://example.test/path")
        serialized = json.dumps(result)
        self.assertNotIn("private-browser-token", serialized)
        self.assertNotIn("session=secret", serialized)
        self.assertNotIn("webSocketDebuggerUrl", serialized)

    def test_rejects_page_websocket_non_loopback_and_wrong_port(self):
        for endpoint in (
            f"ws://192.0.2.1:9222/devtools/page/{self.target_id}",
            f"ws://127.0.0.1:9223/devtools/page/{self.target_id}",
            f"ws://127.0.0.1:9222/devtools/page/{self.target_id}?token=x",
            f"ws://127.0.0.1:9222/devtools/page/other-id",
        ):
            with self.subTest(endpoint=endpoint):
                target = dict(self.targets[0], webSocketDebuggerUrl=endpoint)
                with mock.patch.object(
                    adapter, "_http_json", side_effect=[self.identity, [target]]
                ):
                    with self.assertRaises(adapter.AdapterError):
                        adapter.list_pages()

    def test_read_page_text_uses_fixed_expression_and_closes_socket(self):
        response = {
            "id": 1,
            "result": {"result": {"type": "string", "value": "Visible page text"}},
        }
        ws = FakeWebSocket(response)
        websocket_module = mock.Mock(create_connection=mock.Mock(return_value=ws))
        with self._mock_discovery():
            with mock.patch.dict("sys.modules", {"websocket": websocket_module}):
                result = adapter.read_page_text(self.target_id)
        self.assertTrue(result["ok"])
        self.assertEqual(result["text"], "Visible page text")
        self.assertEqual(ws.sent["method"], "Runtime.evaluate")
        self.assertEqual(ws.sent["params"]["expression"], adapter._VISIBLE_TEXT_EXPRESSION)
        self.assertNotIn("private-browser-token", json.dumps(result))
        self.assertTrue(ws.closed)
        websocket_module.create_connection.assert_called_once()
        self.assertEqual(
            websocket_module.create_connection.call_args.kwargs["http_no_proxy"], ["*"]
        )

    def test_read_page_text_ignores_events_before_command_response(self):
        class EventThenResponse(FakeWebSocket):
            def __init__(self):
                super().__init__({"id": 1, "result": {"result": {"value": "ok"}}})
                self.frames = [
                    json.dumps({"method": "Page.loadEventFired", "params": {}}),
                    json.dumps(self.response),
                ]

            def recv(self):
                return self.frames.pop(0)

        ws = EventThenResponse()
        with self._mock_discovery():
            with mock.patch.dict(
                "sys.modules",
                {"websocket": mock.Mock(create_connection=mock.Mock(return_value=ws))},
            ):
                result = adapter.read_page_text(self.target_id)
        self.assertEqual(result["text"], "ok")
        self.assertTrue(ws.closed)

    def test_read_page_text_rejects_unlisted_target_without_websocket(self):
        websocket_module = mock.Mock(create_connection=mock.Mock())
        with self._mock_discovery():
            with mock.patch.dict("sys.modules", {"websocket": websocket_module}):
                with self.assertRaises(adapter.AdapterError):
                    adapter.read_page_text("not-listed")
                websocket_module.create_connection.assert_not_called()

    def test_read_page_text_caps_returned_text(self):
        long_text = "x" * (adapter.MAX_TEXT_CHARS + 50)
        ws = FakeWebSocket({
            "id": 1,
            "result": {"result": {"type": "string", "value": long_text}},
        })
        with self._mock_discovery():
            with mock.patch.dict(
                "sys.modules",
                {"websocket": mock.Mock(create_connection=mock.Mock(return_value=ws))},
            ):
                result = adapter.read_page_text(self.target_id)
        self.assertEqual(len(result["text"]), adapter.MAX_TEXT_CHARS)
        self.assertTrue(result["text_truncated"])

    def test_rejects_non_loopback_config_before_http(self):
        with self.assertRaises(adapter.AdapterError):
            adapter._validate_host_port("192.0.2.1", 9222)

    def test_safe_url_drops_query_fragment_and_credentials(self):
        self.assertEqual(
            adapter._safe_url("https://user:pass@example.test/a?token=secret#x"),
            "",
        )
        self.assertEqual(
            adapter._safe_url("https://example.test/a?token=secret#x"),
            "https://example.test/a",
        )
        self.assertEqual(adapter._safe_url("file:///data/user/0/private.txt"), "")


if __name__ == "__main__":
    unittest.main()
