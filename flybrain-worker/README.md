# FlyBrain Worker v0.5 candidate

This directory contains an isolated Worker v0.5 candidate and its SQLite regression suite.

## Compatibility

The candidate targets the existing local schema recovered from the project's core module:

- `tasks(id, name, payload, status, created, updated, result)`
- `events(id, task_id, event, timestamp, details)`
- `worker_state(task_id, worker_id, lease_until, attempts, max_attempts, updated, generation)`

It performs the v0.3-to-v0.4 `generation` column migration if needed. No changes to `tasks` or `events` are required.

## Safety boundary

- The candidate is diagnostic-only. It does not execute shell commands, browser actions, network scans, or Moodle submissions.
- Tool adapters must remain separately registered, policy-gated, and audited.
- This code is not installed on the owner's Android/Termux device and must not be pointed at the live database until the candidate has been reviewed and tested on-device against a verified backup.
- Do not run `recover_tasks()` while another worker version is active on the same database.
- Run only one worker version against a given database.

## Tests

From this directory:

```sh
python -m py_compile worker_v05.py test_worker_v05.py
python -m unittest -v test_worker_v05.py
```

The suite uses a temporary SQLite database. It covers generation fencing, expiry, recovery idempotency, concurrent claims, transactional rollback, heartbeat shutdown/failure, input validation, payload limits, and v0.3 schema migration.

## Current status

Candidate implementation only. Passing tests in a development environment do not constitute Android/Termux installation or production approval.
