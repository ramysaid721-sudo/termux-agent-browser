import json
import subprocess
import tempfile
from pathlib import Path
import unittest
from unittest import mock

import runtime_inventory as inventory


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit=-1):
        return self.payload[:limit]


class FakeOpener:
    def __init__(self, response):
        self.response = response

    def open(self, request, timeout):
        self.request = request
        self.timeout = timeout
        return self.response


class RuntimeInventoryTests(unittest.TestCase):
    def test_cdp_health_validates_loopback_and_redacts_websocket_url(self):
        secret = "browser-session-secret"
        payload = {
            "Browser": "Chromium/158.0",
            "Protocol-Version": "1.3",
            "webSocketDebuggerUrl":
                f"ws://127.0.0.1:9222/devtools/browser/{secret}",
        }
        opener = FakeOpener(FakeResponse(json.dumps(payload).encode()))
        with mock.patch.object(inventory.urllib.request, "build_opener", return_value=opener):
            result = inventory.cdp_health()
        self.assertTrue(result["available"])
        self.assertTrue(result["websocket_url_redacted"])
        self.assertNotIn(secret, json.dumps(result))
        self.assertEqual(opener.timeout, inventory.CDP_TIMEOUT)

    def test_cdp_health_rejects_non_loopback_websocket(self):
        payload = {
            "Browser": "Chromium/158.0",
            "Protocol-Version": "1.3",
            "webSocketDebuggerUrl":
                "ws://192.0.2.10:9222/devtools/browser/token",
        }
        opener = FakeOpener(FakeResponse(json.dumps(payload).encode()))
        with mock.patch.object(inventory.urllib.request, "build_opener", return_value=opener):
            result = inventory.cdp_health()
        self.assertFalse(result["available"])
        self.assertEqual(result["reason"], "invalid_endpoint_identity")

    def test_cdp_health_rejects_redirect_or_unavailable_endpoint(self):
        with mock.patch.object(
            inventory.urllib.request, "build_opener",
            side_effect=inventory.urllib.error.URLError("redirect blocked"),
        ):
            result = inventory.cdp_health()
        self.assertFalse(result["available"])

    def test_package_inventory_parses_dpkg_output(self):
        completed = subprocess.CompletedProcess(
            args=["dpkg-query"], returncode=0,
            stdout="python/stable\t3.14.10\ngit/stable\t2.56.1\n",
            stderr="",
        )
        with mock.patch.object(inventory.shutil, "which", return_value="/usr/bin/dpkg-query"):
            with mock.patch.object(inventory, "_run", return_value=completed):
                result = inventory.package_inventory()
        self.assertTrue(result["available"])
        self.assertEqual(result["packages"][0], {"name": "python/stable", "version": "3.14.10"})
        self.assertEqual(len(result["packages"]), 2)

    def test_package_inventory_fails_closed_when_dpkg_missing(self):
        with mock.patch.object(inventory.shutil, "which", return_value=None):
            result = inventory.package_inventory()
        self.assertFalse(result["available"])
        self.assertEqual(result["packages"], [])

    def test_executable_inventory_reports_presence_without_running_tools(self):
        def fake_which(name):
            return f"/termux/bin/{name}" if name in {"python", "git", "curl"} else None
        with mock.patch.object(inventory.shutil, "which", side_effect=fake_which):
            result = inventory.executable_inventory()
        self.assertTrue(result["git"]["available"])
        self.assertFalse(result["nmap"]["available"])
        self.assertEqual(result["curl"]["path"], "/termux/bin/curl")

    def test_service_health_discovers_actual_chromium_service_name(self):
        with tempfile.TemporaryDirectory() as prefix:
            service_dir = Path(prefix) / "var" / "service"
            service_dir.mkdir(parents=True)
            (service_dir / "chromium").mkdir()
            (service_dir / "ssh-agent").mkdir()
            completed = subprocess.CompletedProcess(
                args=["sv", "status", "chromium"], returncode=0,
                stdout="run: chromium: (pid 123) 4s",
                stderr="",
            )
            with mock.patch.object(inventory.shutil, "which", return_value="/termux/bin/sv"):
                with mock.patch.object(inventory, "_run", return_value=completed) as run:
                    with mock.patch.dict(inventory.os.environ, {"PREFIX": prefix, "HOME": prefix}):
                        result = inventory.service_health()
            self.assertEqual(result["chromium_headless"], "running")
            self.assertEqual(result["chromium_candidates"], [{"name": "chromium", "service_directory": str(service_dir), "status": "running"}])
            self.assertIn("ssh-agent", result["service_directories"][0]["service_names"])
            self.assertEqual(run.call_args.args[0][-1], "chromium")
            self.assertEqual(run.call_args.kwargs["env"]["SVDIR"], str(service_dir))

    def test_service_health_uses_home_service_directory_for_status(self):
        with tempfile.TemporaryDirectory() as root:
            prefix = Path(root) / "prefix"
            home = Path(root) / "home"
            prefix_services = prefix / "var" / "service"
            home_services = home / ".termux" / "service"
            prefix_services.mkdir(parents=True)
            home_services.mkdir(parents=True)
            (home_services / "chromium-user").mkdir()
            completed = subprocess.CompletedProcess(
                args=["sv", "status", "chromium-user"], returncode=0,
                stdout="run: chromium-user: (pid 456) 8s",
                stderr="",
            )
            with mock.patch.object(inventory.shutil, "which", return_value="/termux/bin/sv"):
                with mock.patch.object(inventory, "_run", return_value=completed) as run:
                    with mock.patch.dict(inventory.os.environ, {
                        "PREFIX": str(prefix), "HOME": str(home)
                    }):
                        result = inventory.service_health()
            self.assertEqual(result["chromium_headless"], "running")
            self.assertEqual(result["chromium_candidates"][0]["name"], "chromium-user")
            self.assertEqual(
                run.call_args.kwargs["env"]["SVDIR"], str(home_services)
            )

    def test_service_health_reports_no_chromium_service_without_guessing(self):
        with tempfile.TemporaryDirectory() as prefix:
            (Path(prefix) / "var" / "service").mkdir(parents=True)
            with mock.patch.object(inventory.shutil, "which", return_value="/termux/bin/sv"):
                with mock.patch.object(inventory, "_run") as run:
                    with mock.patch.dict(inventory.os.environ, {"PREFIX": prefix, "HOME": prefix}):
                        result = inventory.service_health()
        self.assertEqual(result["chromium_headless"], "unknown")
        self.assertEqual(result["chromium_candidates"], [])
        run.assert_not_called()

    def test_report_marks_all_operations_read_only(self):
        with mock.patch.object(inventory, "executable_inventory", return_value={}):
            with mock.patch.object(inventory, "module_inventory", return_value={}):
                with mock.patch.object(inventory, "package_inventory", return_value={"available": False, "packages": []}):
                    with mock.patch.object(inventory, "service_health", return_value={"manager_available": False}):
                        with mock.patch.object(inventory, "cdp_health", return_value={"available": False}):
                            result = inventory.build_report()
        self.assertTrue(result["safety"]["read_only"])
        self.assertFalse(result["safety"]["package_installation"])
        self.assertFalse(result["safety"]["network_scanning"])
        self.assertFalse(result["safety"]["secrets_inspected"])
        operations = result["registered_browser_operations"]
        self.assertEqual(
            {item["id"] for item in operations},
            {"browser.chromium.list_pages", "browser.chromium.read_page_text"},
        )
        self.assertTrue(all(not item["execution_enabled"] for item in operations))


if __name__ == "__main__":
    unittest.main()
