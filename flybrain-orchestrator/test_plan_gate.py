import unittest

from plan_gate import PlanValidationError, validate_plan


def step(step_id="s1", capability="browser.chromium.list_pages",
         arguments=None, depends_on=None):
    return {
        "step_id": step_id,
        "capability_id": capability,
        "arguments": {} if arguments is None else arguments,
        "depends_on": [] if depends_on is None else depends_on,
    }


class PlanGateTests(unittest.TestCase):
    def valid(self, steps=None):
        return validate_plan(
            {"goal": "Inspect one local browser tab",
             "steps": [step()] if steps is None else steps},
            session_id="trusted-session-1",
        )

    def test_accepts_registered_read_only_capability(self):
        plan = self.valid()
        self.assertEqual(plan.execution_order, ("s1",))
        self.assertTrue(plan.steps[0].requires_approval)
        self.assertFalse(plan.steps[0].autonomous)

    def test_trusted_session_is_not_taken_from_payload(self):
        plan = self.valid()
        self.assertEqual(plan.session_id, "trusted-session-1")

    def test_accepts_explicit_browser_target(self):
        plan = self.valid([step(
            capability="browser.chromium.read_page_text",
            arguments={"target_id": "tab_123"},
        )])
        self.assertEqual(plan.steps[0].arguments["target_id"], "tab_123")

    def test_rejects_unscoped_worker_run_once(self):
        # A generic run-once can claim any pending queue task; model plans
        # must not invoke it without a task-scoped authorization contract.
        with self.assertRaises(PlanValidationError):
            self.valid([step(capability="worker.v05.run_once")])

    def test_rejects_unknown_capability(self):
        with self.assertRaises(PlanValidationError):
            self.valid([step(capability="shell.execute")])

    def test_rejects_extra_top_level_fields(self):
        with self.assertRaises(PlanValidationError):
            validate_plan({"goal": "x", "steps": [step()], "approval_id": "fake"},
                          session_id="trusted")

    def test_rejects_model_supplied_approval_fields(self):
        proposal = step()
        proposal["approval_id"] = "forged"
        with self.assertRaises(PlanValidationError):
            self.valid([proposal])

    def test_rejects_unknown_step_fields(self):
        proposal = step()
        proposal["command"] = "id"
        with self.assertRaises(PlanValidationError):
            self.valid([proposal])

    def test_rejects_missing_browser_target(self):
        with self.assertRaises(PlanValidationError):
            self.valid([step(capability="browser.chromium.read_page_text")])

    def test_rejects_malformed_browser_target(self):
        with self.assertRaises(PlanValidationError):
            self.valid([step(capability="browser.chromium.read_page_text",
                             arguments={"target_id": "tab;javascript"})])

    def test_rejects_duplicate_step_ids(self):
        with self.assertRaises(PlanValidationError):
            self.valid([step("same"), step("same")])

    def test_rejects_unknown_dependency(self):
        with self.assertRaises(PlanValidationError):
            self.valid([step(depends_on=["missing"])])

    def test_rejects_dependency_cycle(self):
        with self.assertRaises(PlanValidationError):
            self.valid([step("a", depends_on=["b"]),
                        step("b", depends_on=["a"])])

    def test_returns_stable_topological_order(self):
        plan = self.valid([step("a"), step("b", depends_on=["a"]),
                           step("c"), step("d", depends_on=["b", "c"])])
        self.assertEqual(plan.execution_order, ("a", "c", "b", "d"))

    def test_rejects_oversized_plan(self):
        with self.assertRaises(PlanValidationError):
            self.valid([step(f"s{i}") for i in range(17)])

    def test_rejects_invalid_session(self):
        with self.assertRaises(PlanValidationError):
            validate_plan({"goal": "x", "steps": [step()]}, session_id="")

    def test_rejects_oversized_or_blank_goal(self):
        with self.assertRaises(PlanValidationError):
            validate_plan({"goal": " " * 3, "steps": [step()]}, session_id="s")
        with self.assertRaises(PlanValidationError):
            validate_plan({"goal": "x" * 1001, "steps": [step()]}, session_id="s")

    def test_rejects_non_json_argument_types(self):
        with self.assertRaises(PlanValidationError):
            self.valid([step(arguments={"unexpected": object()})])


if __name__ == "__main__":
    unittest.main(verbosity=2)
