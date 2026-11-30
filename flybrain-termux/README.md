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

```bash
python flybrain-termux/runtime_inventory.py --pretty
bash scripts/flybrain-termux-doctor.sh
```

The output is JSON. Review it locally before sharing it; package names and
filesystem paths may reveal details about the device environment.

## Safety and registry semantics

Discovery is read-only: no packages are installed, services are changed, task
databases or token files are modified, or security scanners executed. Tool
discovery checks executable presence only and does not authorize execution.

Browser page listing and text reading remain disabled in the registry until
the actual orchestrator connects a verified session model, explicit approval,
the policy gate, and durable audit journal. Reading page text is sensitive
output. Security tools are never autonomous by default and require authorized
targets and bounded settings.

## Tests

```bash
cd flybrain-termux
python -m py_compile runtime_inventory.py tool_registry.py test_runtime_inventory.py test_tool_registry.py
python -m unittest -v test_runtime_inventory.py test_tool_registry.py
```

This layer does not yet connect Termux to a cloud model, expose browser actions
through the Bridge, or replace TinyFish. Those require the policy-enforced
orchestrator, a verified worker interface, and a separate authenticated
task-delivery channel.
