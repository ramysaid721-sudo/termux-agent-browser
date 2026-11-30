import unittest

from policy_engine import BrowserPolicy, LIST_PAGES, READ_PAGE_TEXT


class PolicyTests(unittest.TestCase):
    def test_no_grant_denies(self):
        self.assertFalse(BrowserPolicy()({
            "capability_id": LIST_PAGES, "permission": "browser_read",
            "autonomous": False, "session_id": "s1",
        }))

    def test_exact_session_capability_and_target_required(self):
        policy = BrowserPolicy()
        policy.grant(approval_id="a1", session_id="s1",
                     capabilities={READ_PAGE_TEXT}, target_ids={"tab_1"}, max_uses=1)
        base = {"capability_id": READ_PAGE_TEXT, "permission": "browser_read",
                "autonomous": False, "session_id": "s1"}
        self.assertFalse(policy({**base, "target_id": "tab_2"}))
        self.assertFalse(policy({**base, "target_id": "tab_1", "session_id": "s2"}))
        self.assertTrue(policy({**base, "target_id": "tab_1"}))
        self.assertFalse(policy({**base, "target_id": "tab_1"}))

    def test_expiry_and_revocation(self):
        now = [1000.0]
        policy = BrowserPolicy(clock=lambda: now[0])
        policy.grant(approval_id="a", session_id="s",
                     capabilities={LIST_PAGES}, ttl_seconds=2, max_uses=2)
        req = {"capability_id": LIST_PAGES, "permission": "browser_read",
               "autonomous": False, "session_id": "s"}
        self.assertTrue(policy(req))
        now[0] = 1003.0
        self.assertFalse(policy(req))
        policy.grant(approval_id="b", session_id="s", capabilities={LIST_PAGES})
        self.assertTrue(policy.revoke("b"))
        self.assertFalse(policy(req))

    def test_rejects_autonomous_and_unknown_capabilities(self):
        policy = BrowserPolicy()
        policy.grant(approval_id="a", session_id="s", capabilities={LIST_PAGES})
        req = {"capability_id": LIST_PAGES, "permission": "browser_read",
               "autonomous": True, "session_id": "s"}
        self.assertFalse(policy(req))
        req["autonomous"] = False
        req["capability_id"] = "browser.chromium.navigate"
        self.assertFalse(policy(req))

    def test_invalid_grants_rejected(self):
        policy = BrowserPolicy()
        with self.assertRaises(ValueError):
            policy.grant(approval_id="a", session_id="s", capabilities={READ_PAGE_TEXT})
        with self.assertRaises(ValueError):
            policy.grant(approval_id="a", session_id="s",
                         capabilities={LIST_PAGES}, ttl_seconds=9999)
        with self.assertRaises(ValueError):
            policy.grant(approval_id="a", session_id="s",
                         capabilities={READ_PAGE_TEXT}, target_ids="../cookies")


if __name__ == "__main__":
    unittest.main()
