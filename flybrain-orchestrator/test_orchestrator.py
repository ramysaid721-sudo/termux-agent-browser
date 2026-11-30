import unittest

from orchestrator import FlyBrainOrchestrator, OrchestratorError


def proposal(capability="browser.chromium.list_pages", arguments=None, dependencies=None):
    return {"goal": "Inspect local page", "steps": [{
        "step_id": "s1", "capability_id": capability,
        "arguments": {} if arguments is None else arguments,
        "depends_on": [] if dependencies is None else dependencies,
    }]}


class FakeModel:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.goals = result, error, []
    def propose_plan(self, goal):
        self.goals.append(goal)
        if self.error:
            raise self.error
        return self.result


class FakeBrowser:
    def __init__(self):
        self.calls = []
    def list_pages(self):
        self.calls.append(("list_pages",))
        return {"ok": True, "pages": [{"id": "tab_1"}]}
    def read_page_text(self, target_id):
        self.calls.append(("read_page_text", target_id))
        return {"ok": True, "text": "visible text"}


class OrchestratorTests(unittest.TestCase):
    def build(self, model, browser=None, approval=True, audit=None, max_result_chars=12000):
        events = []
        def audit_fn(event):
            if audit == "fail":
                raise RuntimeError("private detail")
            events.append(dict(event))
        gate_requests = []
        def gate(request):
            gate_requests.append(dict(request))
            return approval
        instance = FlyBrainOrchestrator(
            model_gateway=model, browser_tools=browser or FakeBrowser(),
            approval_gate=gate, audit_log=audit_fn, max_result_chars=max_result_chars,
        )
        return instance, events, gate_requests

    def test_executes_only_approved_read_only_capability(self):
        browser = FakeBrowser()
        instance, events, requests = self.build(FakeModel(proposal()), browser)
        result = instance.run(goal="Inspect", session_id="trusted-session")
        self.assertEqual(result["status"], "completed")
        self.assertEqual(browser.calls, [("list_pages",)])
        self.assertEqual(requests[0]["session_id"], "trusted-session")
        self.assertFalse(requests[0]["autonomous"])
        self.assertEqual([e["outcome"] for e in events],
                         ["plan_accepted", "step_started", "step_completed"])

    def test_denial_does_not_call_adapter(self):
        browser = FakeBrowser()
        instance, events, _ = self.build(FakeModel(proposal()), browser, approval=False)
        result = instance.run(goal="Inspect", session_id="s")
        self.assertEqual(result["steps"]["s1"]["status"], "approval_required")
        self.assertEqual(browser.calls, [])
        self.assertEqual(events[-1]["outcome"], "approval_required")

    def test_rejects_unknown_capability_before_execution(self):
        browser = FakeBrowser()
        instance, events, _ = self.build(FakeModel(proposal("shell.execute")), browser)
        with self.assertRaises(OrchestratorError):
            instance.run(goal="Inspect", session_id="s")
        self.assertEqual(browser.calls, [])
        self.assertEqual(events[-1]["outcome"], "plan_rejected")

    def test_requires_audit_before_execution(self):
        browser = FakeBrowser()
        instance, _, _ = self.build(FakeModel(proposal()), browser, audit="fail")
        with self.assertRaises(OrchestratorError):
            instance.run(goal="Inspect", session_id="s")
        self.assertEqual(browser.calls, [])

    def test_model_failure_is_sanitized(self):
        instance, events, _ = self.build(FakeModel(error=RuntimeError("api-key-secret")))
        with self.assertRaisesRegex(OrchestratorError, "Planning failed") as caught:
            instance.run(goal="Inspect", session_id="s")
        self.assertNotIn("api-key-secret", str(caught.exception))
        self.assertEqual(events[-1]["outcome"], "plan_rejected")

    def test_read_page_text_uses_validated_target(self):
        browser = FakeBrowser()
        instance, _, _ = self.build(
            FakeModel(proposal("browser.chromium.read_page_text", {"target_id": "tab_9"})), browser)
        result = instance.run(goal="Read", session_id="s")
        self.assertEqual(browser.calls, [("read_page_text", "tab_9")])
        self.assertEqual(result["steps"]["s1"]["result"]["text"], "visible text")

    def test_caps_returned_tool_data(self):
        browser = FakeBrowser()
        browser.list_pages = lambda: {"ok": True, "text": "x" * 2000}
        instance, _, _ = self.build(FakeModel(proposal()), browser, max_result_chars=256)
        result = instance.run(goal="Inspect", session_id="s")
        self.assertEqual(result["steps"]["s1"]["result"]["status"], "result_truncated")

    def test_rejects_adapter_result_without_success_marker(self):
        browser = FakeBrowser()
        browser.list_pages = lambda: {"ok": False, "error": "not trusted"}
        instance, events, _ = self.build(FakeModel(proposal()), browser)
        result = instance.run(goal="Inspect", session_id="s")
        self.assertEqual(result["steps"]["s1"]["status"], "failed")
        self.assertEqual(events[-1]["outcome"], "step_failed")

    def test_approval_exception_fails_closed(self):
        browser = FakeBrowser()
        instance, events, _ = self.build(FakeModel(proposal()), browser)
        instance.approval_gate = lambda request: (_ for _ in ()).throw(RuntimeError("secret"))
        with self.assertRaises(OrchestratorError):
            instance.run(goal="Inspect", session_id="s")
        self.assertEqual(browser.calls, [])
        self.assertEqual(events[-1]["outcome"], "step_failed")

    def test_adapter_failure_does_not_run_dependent_step(self):
        model = FakeModel({"goal": "Inspect", "steps": [
            {"step_id": "a", "capability_id": "browser.chromium.list_pages", "arguments": {}, "depends_on": []},
            {"step_id": "b", "capability_id": "browser.chromium.list_pages", "arguments": {}, "depends_on": ["a"]},
        ]})
        browser = FakeBrowser()
        browser.list_pages = lambda: (_ for _ in ()).throw(RuntimeError("secret"))
        instance, events, _ = self.build(model, browser)
        result = instance.run(goal="Inspect", session_id="s")
        self.assertEqual(result["steps"]["a"]["status"], "failed")
        self.assertEqual(result["steps"]["b"]["status"], "skipped")
        self.assertEqual(events[-1]["outcome"], "step_skipped")

    def test_audit_completion_failure_withholds_result(self):
        browser = FakeBrowser()
        calls = []
        def audit(event):
            calls.append(event)
            if event["outcome"] == "step_completed":
                raise RuntimeError("disk failure")
        instance = FlyBrainOrchestrator(
            model_gateway=FakeModel(proposal()), browser_tools=browser,
            approval_gate=lambda request: True, audit_log=audit,
        )
        with self.assertRaises(OrchestratorError):
            instance.run(goal="Inspect", session_id="s")
        self.assertEqual(browser.calls, [("list_pages",)])

    def test_rejects_invalid_session_before_model_call(self):
        model = FakeModel(proposal())
        instance, _, _ = self.build(model)
        with self.assertRaises(ValueError):
            instance.run(goal="Inspect", session_id="")
        self.assertEqual(model.goals, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
