# FlyBrain Bridge (local control API)

Version: 0.2.0

This is a local Termux control surface for the FlyBrain SQLite task queue. It is
intentionally separate from Chromium/CDP and does not expose a general shell.

## Capabilities

- Report database integrity and task counts.
- List the latest 50 tasks.
- Add a narrowly-scoped diagnostic task (levels 0-3).
- Invoke the fixed command `python worker.py run-once`; callers cannot supply
  a command, path, or arguments.

The worker endpoint remains wired to the legacy `worker.py` entry point.
It must not be redirected to Worker v0.4 until that exact source, CLI, and
disposable-database test suite have been recovered and verified.

## Security controls

- Binds only to loopback addresses.
- Uses constant-time bearer-token comparison.
- Creates the token with mode 0600 and the configuration directory with mode
  0700; refuses unsafe token ownership, permissions, file types, or symlinks.
- Applies a bounded request read timeout.
- Requires JSON content type and a valid bounded Content-Length for JSON posts.
- Rejects transfer-encoded, oversized, incomplete, malformed, and non-object
  JSON request bodies.
- Returns generic internal errors and does not return worker stdout/stderr.
- Does not accept arbitrary shell commands, file paths, browser commands, or
  caller-controlled executable arguments.

## Install into the existing FlyBrain directory

In Termux:

```bash
mkdir -p ~/flybrain
curl -fL 'https://raw.githubusercontent.com/ramysaid721-sudo/termux-agent-browser/flybrain-bridge-hardening-v2/flybrain-bridge/flybrain_bridge.py' -o ~/flybrain/flybrain_bridge.py
python -m py_compile ~/flybrain/flybrain_bridge.py
```

This downloads only the bridge source. It does not change the database or start
a service. Do not overwrite an active Bridge process; stop it first and retain
a backup of the current source.

## Start

```bash
cd ~/flybrain
python flybrain_bridge.py
```

The service binds only to `127.0.0.1:8765`. On first start it creates a random
bearer token at `~/.config/flybrain/bridge.token`. Keep that file private.
Never paste its contents into chat, GitHub, shell transcripts, or logs.

Stop with Ctrl+C.

## Verify

Health is intentionally unauthenticated and reveals no task data:

```bash
curl -fsS http://127.0.0.1:8765/health
```

Authenticated status:

```bash
curl -fsS http://127.0.0.1:8765/v1/status \
  -H "Authorization: Bearer $(cat ~/.config/flybrain/bridge.token)"
```

Add one diagnostic task:

```bash
curl -fsS -X POST http://127.0.0.1:8765/v1/tasks/diagnostic \
  -H "Authorization: Bearer $(cat ~/.config/flybrain/bridge.token)" \
  -H 'Content-Type: application/json' \
  --data '{"name":"bridge-smoke-test","level":1}'
```

## Tests

Run the isolated unit and HTTP tests from this directory:

```bash
python -m unittest -v test_flybrain_bridge.py
python -m py_compile flybrain_bridge.py test_flybrain_bridge.py
```

The HTTP tests bind only to an ephemeral loopback port and use a disposable
SQLite database. They do not start the worker or connect to a real network.

## Security boundary and limitation

Loopback is not a security boundary against a fully compromised Android device.
Do not expose port 8765 or Chromium's CDP port 9222 on the LAN or public internet.
This bridge has no remote relay and is not connected directly to a cloud ChatGPT
session: a cloud service cannot reach a phone's `127.0.0.1`. A future outbound,
authenticated relay is a separate component and requires independent review.

This change hardens the Bridge source only. It does not install packages,
configure Android boot, modify Chromium, change existing task records, or deploy
anything to the phone.
