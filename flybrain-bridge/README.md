# FlyBrain Bridge (local control API)

Version: 0.1.0

This is a local Termux control surface for the FlyBrain SQLite task queue. It is
intentionally separate from Chromium/CDP and does not expose a general shell.

## What it can do

- Report database integrity and task counts.
- List the latest 50 tasks.
- Add a narrowly-scoped diagnostic task (levels 0-3).
- Invoke the fixed command `python worker.py run-once` (no caller-supplied
  command, path, or arguments).

It cannot read arbitrary files, execute arbitrary shell commands, retrieve
browser cookies, or access your personal browser profile.

## Install into the existing FlyBrain directory

The user's current FlyBrain directory is `~/flybrain`. In Termux:

```bash
mkdir -p ~/flybrain
curl -fL 'https://raw.githubusercontent.com/ramysaid721-sudo/termux-agent-browser/flybrain/bridge-v0.1/flybrain-bridge/flybrain_bridge.py' -o ~/flybrain/flybrain_bridge.py
python -m py_compile ~/flybrain/flybrain_bridge.py
```

This downloads only the bridge source. It does not change the database or start
a service.

## Start

```bash
cd ~/flybrain
python flybrain_bridge.py
```

The service binds only to `127.0.0.1:8765`. On first start it creates a
random bearer token at `~/.config/flybrain/bridge.token`, with file mode 0600
and parent directory mode 0700. Keep that file private. Do not paste its
contents into chat, GitHub, shell transcripts, or logs.

Stop with Ctrl+C.

## Verify from a second Termux session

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

Run exactly one worker iteration:

```bash
curl -fsS -X POST http://127.0.0.1:8765/v1/worker/run-once \
  -H "Authorization: Bearer $(cat ~/.config/flybrain/bridge.token)"
```

Then query status again.

## Security boundary and current limitation

The bearer token protects the API from unauthenticated local callers, but
loopback is not a security boundary against a fully compromised Android device.
Do not expose port 8765 or Chromium's CDP port 9222 on the LAN or public
internet. This bridge has no remote relay and is not yet connected to ChatGPT:
a cloud ChatGPT session cannot reach a phone's `127.0.0.1`. A future outbound,
authenticated relay or user-controlled connector is a separate component and
must be reviewed before any remote access is enabled.

The bridge should be run only while needed. It does not install packages,
configure Android boot, modify Chromium, or change existing task records.
