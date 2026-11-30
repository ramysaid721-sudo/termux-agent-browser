"""Declarative capability registry for tools detected in Termux.

Discovery only: this module never executes a registered tool. The orchestrator
must enforce scope, permissions, argument schemas, timeouts, and audit logging.
"""
from __future__ import annotations

import shutil

TOOL_DEFINITIONS = (
    {
        "id": "source_control.git",
        "executable": "git",
        "domain": "software",
        "default_permission": "workspace_write",
        "autonomous_default": False,
        "description": "Inspect and manage repositories in an explicitly selected workspace.",
    },
    {
        "id": "http.client",
        "executable": "curl",
        "domain": "web",
        "default_permission": "read_only",
        "autonomous_default": False,
        "description": "Fetch explicitly supplied HTTP resources; enforce URL and redirect policy in the adapter.",
    },
    {
        "id": "crypto.tls_inspection",
        "executable": "openssl",
        "domain": "security",
        "default_permission": "read_only",
        "autonomous_default": False,
        "description": "Inspect TLS certificates and protocol configuration for authorized endpoints.",
    },
    {
        "id": "database.sqlite",
        "executable": "sqlite3",
        "domain": "data",
        "default_permission": "read_only",
        "autonomous_default": False,
        "description": "Inspect SQLite databases; writes require a separate staging adapter.",
    },
    {
        "id": "browser.chromium",
        "executable": "chromium-browser",
        "alternates": ["chromium"],
        "domain": "browser",
        "default_permission": "browser_scoped",
        "autonomous_default": False,
        "description": "Use the isolated local Chromium profile through the loopback CDP adapter.",
    },
    {
        "id": "service.runit",
        "executable": "sv",
        "domain": "runtime",
        "default_permission": "service_control",
        "autonomous_default": False,
        "description": "Inspect and manage named Termux services; state changes require approval.",
    },
    {
        "id": "security.network_inventory",
        "executable": "nmap",
        "domain": "security",
        "default_permission": "authorized_target_only",
        "autonomous_default": False,
        "description": "Bounded inventory of explicitly authorized hosts and networks.",
    },
    {
        "id": "security.web_audit",
        "executable": "nikto",
        "domain": "security",
        "default_permission": "authorized_target_only",
        "autonomous_default": False,
        "description": "Web-server assessment on an explicitly authorized target.",
    },
    {
        "id": "security.web_templates",
        "executable": "nuclei",
        "domain": "security",
        "default_permission": "authorized_target_only",
        "autonomous_default": False,
        "description": "Template-based checks with safe templates and explicit target scope.",
    },
    {
        "id": "security.web_injection_audit",
        "executable": "sqlmap",
        "domain": "security",
        "default_permission": "lab_or_explicit_approval",
        "autonomous_default": False,
        "description": "Use only in a lab or under explicit written authorization and bounded settings.",
    },
)

BROWSER_OPERATION_DEFINITIONS = (
    {
        "id": "browser.chromium.list_pages",
        "adapter": "flybrain-browser/browser_toolset.py",
        "permission": "browser_read",
        "autonomous_default": False,
        "sensitive_output": False,
        "execution_enabled": False,
        "requires_policy_gate": True,
        "requires_audit_log": True,
        "description": "List local Chromium page targets with sanitized metadata.",
    },
    {
        "id": "browser.chromium.read_page_text",
        "adapter": "flybrain-browser/browser_toolset.py",
        "permission": "browser_read",
        "autonomous_default": False,
        "sensitive_output": True,
        "execution_enabled": False,
        "requires_policy_gate": True,
        "requires_audit_log": True,
        "description": "Read bounded visible text from one explicitly selected local Chromium tab.",
    },
)


PYTHON_MODULES = (
    {"id": "python.requests", "module": "requests", "domain": "http"},
    {"id": "python.beautifulsoup", "module": "bs4", "domain": "html_parsing"},
    {"id": "python.websocket_client", "module": "websocket", "domain": "websocket"},
    {"id": "python.sqlite", "module": "sqlite3", "domain": "database"},
)


def discover_tools(which=shutil.which) -> list[dict]:
    discovered = []
    for definition in TOOL_DEFINITIONS:
        candidates = [definition["executable"], *definition.get("alternates", [])]
        resolved = None
        for name in candidates:
            path = which(name)
            if path:
                resolved = (name, path)
                break
        discovered.append({
            **definition,
            "available": resolved is not None,
            "resolved_executable": resolved[0] if resolved else None,
            "path": resolved[1] if resolved else None,
        })
    return discovered

def discover_browser_operations() -> list[dict]:
    """Return declarations only; these operations are not executable yet."""
    return [dict(item) for item in BROWSER_OPERATION_DEFINITIONS]


def discover_python_modules(find_spec=None) -> list[dict]:
    """Report Python library availability without importing or executing modules."""
    import importlib.util

    finder = find_spec or importlib.util.find_spec
    discovered = []
    for definition in PYTHON_MODULES:
        try:
            available = finder(definition["module"]) is not None
        except (ImportError, ValueError, AttributeError):
            available = False
        discovered.append({
            **definition,
            "available": available,
            "default_permission": "library_only",
            "autonomous_default": False,
        })
    return discovered
