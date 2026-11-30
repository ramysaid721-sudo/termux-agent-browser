import unittest

import browser_toolset


class BrowserToolsetTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.policy_requests = []
        self.pages = {"ok": True, "pages": [{"id": "page_1", "title": "Private title"}]}
        self.page_text = {"ok": True, "target_id": "page_1", "text": "PRIVATE PAGE BODY"}

    def make_toolset(self, decision=True, audit=None):
        def policy(request):
            self.policy_requests.append(dict(request))
            return decision
        def log(event):
            (audit if audit is not None else self.events).append(dict(event))
        return browser_toolset.BrowserReadOnlyToolset(
            session_id="session-1", policy_gate=policy, audit_log=log,
            list_pages_fn=lambda: dict(self.pages),
            read_page_text_fn=lambda target_id: dict(self.page_text),
        )

    def test_session_id_and_callbacks_are_mandatory(self):
        with self.assertRaises(TypeError):
            browser_toolset.BrowserReadOnlyToolset(session_id="", policy_gate=lambda r: True, audit_log=lambda e: None)
        with self.assertRaises(TypeError):
            browser_toolset.BrowserReadOnlyToolset(session_id="s", policy_gate=None, audit_log=lambda e: None)
        with self.assertRaises(TypeError):
            browser_toolset.BrowserReadOnlyToolset(session_id="s", policy_gate=lambda r: True, audit_log=None)

    def test_policy_denies_by_default_and_does_not_call_adapter(self):
        called = []
        toolset = browser_toolset.BrowserReadOnlyToolset(
            session_id="session-1", policy_gate=lambda request: False, audit_log=self.events.append,
            list_pages_fn=lambda: called.append(True),
        )
        with self.assertRaises(browser_toolset.BrowserToolError):
            toolset.list_pages()
        self.assertEqual(called, [])
        self.assertEqual(self.events[-1]["outcome"], "denied")

    def test_only_literal_true_authorizes(self):
        toolset = self.make_toolset(decision=1)
        with self.assertRaises(browser_toolset.BrowserToolError):
            toolset.list_pages()
        self.assertEqual(self.events[-1]["outcome"], "denied")

    def test_session_is_passed_to_policy(self):
        self.make_toolset().list_pages()
        self.assertEqual(self.policy_requests[0]["session_id"], "session-1")

    def test_list_pages_is_policy_gated_and_audited(self):
        result = self.make_toolset().list_pages()
        self.assertEqual(result["pages"][0]["id"], "page_1")
        self.assertEqual(self.policy_requests[0]["capability_id"], "browser.chromium.list_pages")
        self.assertFalse(self.policy_requests[0]["autonomous"])
        self.assertEqual([event["outcome"] for event in self.events], ["started", "completed"])

    def test_page_text_is_not_written_to_audit_log(self):
        result = self.make_toolset().read_page_text("page_1")
        self.assertEqual(result["text"], "PRIVATE PAGE BODY")
        serialized = repr(self.events)
        self.assertNotIn("PRIVATE PAGE BODY", serialized)
        self.assertNotIn("Private title", serialized)
        self.assertEqual(self.events[-1]["target_id"], "page_1")

    def test_invalid_target_is_rejected_before_policy_or_adapter(self):
        called = []
        toolset = browser_toolset.BrowserReadOnlyToolset(
            session_id="session-1",
            policy_gate=lambda request: called.append("policy") or True,
            audit_log=self.events.append,
            read_page_text_fn=lambda target_id: called.append("adapter"),
        )
        with self.assertRaises(browser_toolset.BrowserToolError):
            toolset.read_page_text("../cookies")
        self.assertEqual(called, [])
        self.assertEqual(self.events[-1]["outcome"], "invalid_target")

    def test_audit_failure_before_execution_halts_operation(self):
        called = []
        def fail_log(event):
            raise OSError("secret detail must not escape")
        toolset = browser_toolset.BrowserReadOnlyToolset(
            session_id="session-1", policy_gate=lambda request: True, audit_log=fail_log,
            list_pages_fn=lambda: called.append(True),
        )
        with self.assertRaisesRegex(browser_toolset.BrowserToolError, "audit logging failed"):
            toolset.list_pages()
        self.assertEqual(called, [])

    def test_policy_exception_is_denied_and_audited_without_details(self):
        def fail_policy(request):
            raise RuntimeError("sensitive exception")
        toolset = browser_toolset.BrowserReadOnlyToolset(
            session_id="session-1", policy_gate=fail_policy, audit_log=self.events.append,
        )
        with self.assertRaisesRegex(browser_toolset.BrowserToolError, "policy evaluation failed") as ctx:
            toolset.list_pages()
        self.assertNotIn("sensitive exception", str(ctx.exception))
        self.assertEqual(self.events[-1]["outcome"], "policy_error")


if __name__ == "__main__":
    unittest.main()
