import unittest

import tool_registry


class ToolRegistryTests(unittest.TestCase):
    def test_discovers_installed_tool_without_executing_it(self):
        calls = []
        def fake_which(name):
            calls.append(name)
            return f"/termux/bin/{name}" if name == "git" else None
        result = tool_registry.discover_tools(which=fake_which)
        git = next(item for item in result if item["id"] == "source_control.git")
        self.assertTrue(git["available"])
        self.assertEqual(git["path"], "/termux/bin/git")
        self.assertEqual(calls.count("git"), 1)

    def test_security_tools_are_never_autonomous_by_default(self):
        for item in tool_registry.TOOL_DEFINITIONS:
            if item["domain"] == "security":
                self.assertFalse(item["autonomous_default"])
            if item["id"].startswith("security."):
                self.assertIn(item["default_permission"], {
                    "authorized_target_only", "lab_or_explicit_approval"
                })

    def test_browser_operations_are_registered_but_not_enabled(self):
        operations = tool_registry.discover_browser_operations()
        self.assertEqual({item["id"] for item in operations}, {
            "browser.chromium.list_pages", "browser.chromium.read_page_text"
        })
        for item in operations:
            self.assertFalse(item["autonomous_default"])
            self.assertFalse(item["execution_enabled"])
            self.assertTrue(item["requires_policy_gate"])
            self.assertTrue(item["requires_audit_log"])
        read = next(item for item in operations if item["id"].endswith("read_page_text"))
        self.assertTrue(read["sensitive_output"])

    def test_python_modules_are_discovered_without_importing_them(self):
        seen = []
        def fake_find_spec(name):
            seen.append(name)
            return object() if name in {"requests", "bs4"} else None
        result = tool_registry.discover_python_modules(find_spec=fake_find_spec)
        self.assertEqual(seen, [item["module"] for item in tool_registry.PYTHON_MODULES])
        self.assertTrue(next(x for x in result if x["module"] == "requests")["available"])
        self.assertFalse(next(x for x in result if x["module"] == "websocket")["available"])

    def test_all_tool_definitions_have_explicit_permission_class(self):
        for item in tool_registry.TOOL_DEFINITIONS:
            self.assertTrue(item["id"])
            self.assertTrue(item["executable"])
            self.assertTrue(item["default_permission"])


if __name__ == "__main__":
    unittest.main()
