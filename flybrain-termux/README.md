# FlyBrain Termux Runtime Integration

This package is the read-only discovery layer between the existing Termux
installation and the FlyBrain orchestrator.

## What it detects

- Exact installed Termux packages and versions (via dpkg-query).
- Python runtime and modules: requests, BeautifulSoup (bs4), websocket-client,
  and sqlite3.
- Existing executables: Python, Git, curl, SQLite CLI, OpenSSL, Chromium,
  runit/Termux service tools, and selected security utilities if present.
- Registered capability adapters and their permission classes.
- Declared read-only Chromium operations and their policy/audit requirements.
- The named Chromium runit service state.
- The local Chromium CDP identity at 127.0.0.1:9222.

The CDP WebSocket URL is validated but never emitted. No cookies, browser
profiles, credentials, token files, task payloads, or subscriber records are
read.

## Run on the phone

From the repository root inside Termux:

```bash
python flybrain-termux/runtime_inventory.py --pretty
```

Or use the wrapper:

```bash
bash scripts/flybrain-termux-doctor.sh
```

The output is JSON. Review it locally before sharing it; package names and
filesystem paths may reveal details about the device environment.

## Safety

- Read-only: no package installation or upgrade.
- Does not start, stop, or restart services.
- Does not modify FlyBrain source, databases, token files, or Chromium profile.
- Does not run Nmap, SQLMap, Nikto, Nuclei, or any other scanner.
- Tool registry discovery checks executable presence only. It does not execute
  the tools.
- No network request is made except the bounded loopback-only CDP identity
  request to 127.0.0.1:9222/json/version.
- Uses only the Python standard library.

## Tool registry semantics

Each discovered tool is described by a stable capability ID, an executable,
a domain, and a permission class. Discovery does not authorize execution.
The future orchestrator must validate target scope, arguments, timeouts,
output limits, and approval policy before invoking an adapter.

Browser page listing and text reading are declared in the registry but remain disabled for execution until a real policy gate and durable audit writer are supplied. Reading page text is classified as sensitive output.\n\nSecurity tools are never autonomous by default. Network and web assessments
must be limited to authorized targets, with explicit scope and bounded settings.

## Tests

```bash
cd flybrain-termux
python -m py_compile runtime_inventory.py tool_registry.py test_runtime_inventory.py test_tool_registry.py
python -m unittest -v test_runtime_inventory.py test_tool_registry.py
```

Tests use mocks and synthetic responses. They do not require a live Chromium
instance, install packages, or contact external hosts.

## Current integration boundary

This is a local inventory and capability-discovery layer. It does not yet
connect the Termux runtime to a cloud model, expose browser actions through the
Bridge, or replace TinyFish. Those require the policy-enforced orchestrator,
a verified worker CLI, and a separate authenticated task-delivery channel.
