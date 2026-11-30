import unittest
from worker_policy import WorkerPolicy, CAPABILITY

class WorkerPolicyTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.policy = WorkerPolicy(clock=lambda: self.now)
        self.request = {"capability_id": CAPABILITY, "permission": "worker_execute",
                        "autonomous": False, "session_id": "s1", "approval_id": "a1"}

    def test_exact_session_approval_is_single_use_by_default(self):
        self.policy.grant(approval_id="a1", session_id="s1")
        self.assertIs(self.policy(self.request), True)
        self.assertIs(self.policy(self.request), False)

    def test_wrong_session_denied(self):
        self.policy.grant(approval_id="a1", session_id="s1")
        self.assertIs(self.policy({**self.request, "session_id": "other"}), False)

    def test_autonomous_or_wrong_capability_denied(self):
        self.policy.grant(approval_id="a1", session_id="s1")
        self.assertIs(self.policy({**self.request, "autonomous": True}), False)
        self.assertIs(self.policy({**self.request, "capability_id": "shell.execute"}), False)

    def test_expired_grant_denied(self):
        self.policy.grant(approval_id="a1", session_id="s1", ttl_seconds=1)
        self.now += 1
        self.assertIs(self.policy(self.request), False)

    def test_revoke_and_validation(self):
        self.policy.grant(approval_id="a1", session_id="s1")
        self.assertTrue(self.policy.revoke("a1"))
        self.assertFalse(self.policy.revoke("a1"))
        with self.assertRaises(ValueError):
            self.policy.grant(approval_id="a2", session_id="s1", max_uses=True)

if __name__ == "__main__":
    unittest.main(verbosity=2)
