# FlyBrain Worker v0.5 Supervisor — integration contract

This package adds a policy-gated, one-shot supervisor around the existing Worker v0.5 CLI. It is an integration candidate, not a background service.

## Execution boundary

- Invokes only the fixed `worker_cli.py --database <existing-db> run-once` command.
- Uses an argument vector with `shell=False`; no arbitrary command, executable, argument, task-payload, or working-directory input is exposed by `run_once`.
- Requires an existing worker directory, CLI file, and database file. It does not create, migrate, recover, or inspect the database.
- Uses a private advisory lock file to prevent overlapping supervisor invocations.
- Requires literal `True` from an injected policy callback and a durable audit callback. Failure to record the `started` event prevents process launch.
- Runs non-autonomously, with a bounded timeout and per-stream output limits enforced during capture, followed by redaction.
- Does not start runit, create a daemon, or enable browser, network, security-scanner, Moodle, or shell operations.

## Approval model

`WorkerPolicy.grant()` is an in-memory, short-lived, session-scoped, bounded-use grant. Trusted orchestration must call it only after independently recording explicit user approval for this exact capability and session. The class is not an identity provider and does not itself collect user approval. Default grant lifetime is 120 seconds and default use count is one. Grants disappear on process restart.

## Audit model

Pass `AuditJournal` (or another durable metadata-only callback) as `audit_log`. The journal records only timestamp, capability ID, and outcome; it does not record database paths, task payloads, stdout, stderr, credentials, or page content. Hash chaining is tamper-evident, not tamper-proof.

## Usage sketch

```python
from audit_journal import AuditJournal
from worker_policy import WorkerPolicy
from worker_supervisor import WorkerSupervisor

policy = WorkerPolicy()
# Only after trusted orchestration has recorded the user's explicit approval:
policy.grant(approval_id="approval-123", session_id="session-abc")
journal = AuditJournal("/private/flybrain-audit/worker-audit.sqlite3")
supervisor = WorkerSupervisor(
    worker_dir="/path/to/flybrain-worker",
    database="/path/to/flybrain.db",
    policy_gate=policy,
    audit_log=journal,
)
result = supervisor.run_once(session_id="session-abc", approval_id="approval-123")
```

Do not point this candidate at the live database until installed and reviewed on-device. Do not run it alongside another worker version against the same database.

## Tests

```sh
python -m py_compile worker_supervisor.py worker_policy.py test_worker_supervisor.py test_worker_policy.py
python -m unittest -v test_worker_supervisor.py test_worker_policy.py
```
