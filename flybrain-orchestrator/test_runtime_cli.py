import unittest

from runtime_cli import InteractiveApproval


class FakePolicy:
    def __init__(self):
        self.grants = []
    def grant(self, **kwargs):
        self.grants.append(kwargs)


class RuntimeCliTests(unittest.TestCase):
    def test_requires_exact_yes_and_grants_one_use_target_scoped_access(self):
        policy = FakePolicy()
        shown = []
        approval = InteractiveApproval(policy=policy, input_fn=lambda _: "YES", output_fn=shown.append)
        request = {
            "capability_id": "browser.chromium.read_page_text",
            "permission": "browser_read", "session_id": "session-1",
            "step_id": "step-1", "arguments": {"target_id": "tab_7"},
            "autonomous": False, "requires_approval": True,
            "user_goal": "Read the page\\u001b[31m now", "plan_goal": "Read one tab",
        }
        self.assertTrue(approval(request))
        self.assertTrue(any("User goal: Read the page now" in line for line in shown))
        self.assertEqual(len(policy.grants), 1)
        grant = policy.grants[0]
        self.assertEqual(grant["session_id"], "session-1")
        self.assertEqual(grant["capabilities"], {"browser.chromium.read_page_text"})
        self.assertEqual(grant["target_ids"], {"tab_7"})
        self.assertEqual(grant["max_uses"], 1)
        self.assertEqual(grant["ttl_seconds"], 90)

    def test_rejects_non_exact_confirmation(self):
        policy = FakePolicy()
        approval = InteractiveApproval(policy=policy, input_fn=lambda _: "yes", output_fn=lambda _: None)
        request = {
            "capability_id": "browser.chromium.list_pages",
            "session_id": "s", "step_id": "a", "arguments": {},
            "autonomous": False, "requires_approval": True,
        }
        self.assertFalse(approval(request))
        self.assertEqual(policy.grants, [])

    def test_rejects_autonomous_or_unknown_capability(self):
        policy = FakePolicy()
        approval = InteractiveApproval(policy=policy, input_fn=lambda _: "YES", output_fn=lambda _: None)
        base = {
            "capability_id": "shell.execute", "session_id": "s",
            "step_id": "a", "arguments": {},
            "autonomous": False, "requires_approval": True,
        }
        self.assertFalse(approval(base))
        base["capability_id"] = "browser.chromium.list_pages"
        base["autonomous"] = True
        self.assertFalse(approval(base))
        self.assertEqual(policy.grants, [])

    def test_rejects_missing_target(self):
        policy = FakePolicy()
        approval = InteractiveApproval(policy=policy, input_fn=lambda _: "YES", output_fn=lambda _: None)
        request = {
            "capability_id": "browser.chromium.read_page_text",
            "session_id": "s", "step_id": "a", "arguments": {},
            "autonomous": False, "requires_approval": True,
        }
        self.assertFalse(approval(request))
        self.assertEqual(policy.grants, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
