import getpass
import unittest

from runtime_cli import InteractiveApproval, confirm_model_transfer, read_goal, build_parser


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
            "user_goal": "Read the page\u001b[31m now", "plan_goal": "Read one tab",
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



    def test_model_transfer_shows_exact_endpoint_and_model_before_yes(self):
        class Gateway:
            base_url = "https://models.example/v1"
            model = "planner-v2"
        shown = []
        accepted = confirm_model_transfer(
            Gateway(), input_fn=lambda _: "YES", output_fn=shown.append
        )
        self.assertTrue(accepted)
        joined = "\n".join(shown)
        self.assertIn("https://models.example/v1", joined)
        self.assertIn("planner-v2", joined)
        self.assertIn("task goal will be sent", joined)
        self.assertIn("API credentials are not displayed", joined)

    def test_model_transfer_rejects_non_exact_answer(self):
        class Gateway:
            base_url = "https://models.example/v1"
            model = "planner-v2"
        self.assertFalse(confirm_model_transfer(
            Gateway(), input_fn=lambda _: "yes", output_fn=lambda _: None
        ))

    def test_model_transfer_rejects_noninteractive_input(self):
        class Gateway:
            base_url = "http://127.0.0.1:11434/v1"
            model = "local-model"
        def no_input(_):
            raise EOFError()
        self.assertFalse(confirm_model_transfer(
            Gateway(), input_fn=no_input, output_fn=lambda _: None
        ))

    def test_model_transfer_sanitizes_terminal_control_characters(self):
        class Gateway:
            base_url = "https://models.example/\x1b[31mprivate\x1b[0m"
            model = "planner\x1b[31m-v2"
        shown = []
        self.assertTrue(confirm_model_transfer(
            Gateway(), input_fn=lambda _: "YES", output_fn=shown.append
        ))
        joined = "\n".join(shown)
        self.assertNotIn("\x1b", joined)
        self.assertIn("https://models.example/private", joined)


    def test_read_goal_uses_hidden_input_and_strips_whitespace(self):
        prompts = []
        goal = read_goal(input_fn=lambda prompt: (prompts.append(prompt) or "  summarize this page  "))
        self.assertEqual(goal, "summarize this page")
        self.assertEqual(prompts, ["Task goal (input hidden): "])

    def test_read_goal_rejects_empty_input(self):
        self.assertIsNone(read_goal(input_fn=lambda _: "   "))

    def test_read_goal_rejects_goal_over_limit(self):
        self.assertIsNone(read_goal(input_fn=lambda _: "x" * 4001))

    def test_read_goal_fails_closed_when_hidden_input_is_unavailable(self):
        def no_hidden_tty(_):
            raise getpass.GetPassWarning("no controlling terminal")
        self.assertIsNone(read_goal(input_fn=no_hidden_tty))

    def test_cli_does_not_accept_goal_as_command_line_argument(self):
        with self.assertRaises(SystemExit):
            build_parser().parse_args(["--goal", "private text", "--confirm-model-transfer"])

    def test_read_goal_rejects_keyboard_interrupt(self):
        def interrupted(_):
            raise KeyboardInterrupt()
        self.assertIsNone(read_goal(input_fn=interrupted))

if __name__ == "__main__":
    unittest.main(verbosity=2)
