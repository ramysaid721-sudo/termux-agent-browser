# Local Runtime v0.4 Integration Contract

## Purpose

Specify a safe adapter boundary between the local SQLite worker, the loopback Bridge, Chromium CDP, and the future network-auth diagnostic agent. This contract does not claim that the local Worker v0.4 source is present in this repository.

## Existing local contract observed during review

The phone-side implementation supplied for review uses:

- `tasks` and `events` tables in `flybrain.db`.
- A `worker_state` row keyed by `task_id`.
- `worker_id`, `lease_until`, `attempts`, `max_attempts`, `updated`, and `generation`.
- Generation-fenced `claim_task`, `renew_lease`, and `finish_task` operations.
- `recover_tasks` for expired leases and orphaned running tasks.
- A diagnostic-only task handler at the reviewed stage.

The local Bridge currently invokes the legacy `worker.py run-once` command. Do not switch that route until the v0.4 CLI exists and passes the acceptance checks below.

## Required worker lifecycle

1. Claim exactly one pending task inside a write transaction.
2. Increment the generation and persist worker ownership and lease expiry atomically.
3. Renew only when task ID, worker ID, generation, running status, and unexpired lease all match.
4. Stop and join the heartbeat before attempting completion; completion must not race a still-running heartbeat.
5. Complete or fail only when the same ownership tuple remains valid.
6. Verify affected-row counts for both task and worker-state updates. Roll back on mismatch.
7. Recover only expired leases. Never requeue a live lease.
8. Mark a running task without a worker-state row as orphaned/failed with an auditable event.
9. Enforce bounded retries and ensure a stale generation cannot complete a newer execution.

## Bridge requirements

- Bind only to loopback addresses.
- Require constant-time bearer-token comparison for all operational endpoints.
- Check token file permissions when loading an existing token.
- Reject invalid or oversized Content-Length, unexpected Content-Type, malformed JSON, and short reads.
- Apply a socket read timeout.
- Return generic client errors; keep detailed exceptions out of API responses.
- Use a fixed executable and fixed argument vector; no caller-controlled shell or executable arguments.
- Invoke the v0.4 CLI only after the v0.4 entry point and test suite are verified.

## Browser adapter requirements

- Connect only to the local CDP endpoint.
- Confirm the browser debugger endpoint is loopback-bound.
- Apply explicit URL allowlisting before navigation.
- Do not expose arbitrary JavaScript execution through the Bridge.
- Keep browser profile data separate from personal browsing data.
- Start tests with `about:blank` and a local fixture page.

## Network-auth diagnostic policy

Permitted by default: passive discovery, bounded non-destructive checks, portal structure inspection, and authentication-flow validation using a dedicated test account with authorization.

Prohibited by default: brute force, bypassing authentication, harvesting subscriber records, testing other users' credentials, service disruption, router configuration changes, and persistence or privilege escalation.

## Disposable-database acceptance matrix

| Test | Required outcome |
|---|---|
| Schema migration | Idempotent; no loss of existing rows |
| Claim | One worker obtains one task |
| Concurrent claim | No duplicate ownership |
| Lease renewal | Current generation only |
| Expired lease | Recoverable within retry budget |
| Live lease | Never recovered |
| Stale generation | Cannot renew or finish |
| Retry exhaustion | Task becomes failed |
| Heartbeat shutdown | Thread is stopped before finish |
| DB integrity | `PRAGMA integrity_check` returns `ok` |
| Bridge auth | Missing/invalid token rejected |
| Bridge body validation | Oversize, malformed, wrong media type and short reads rejected |
| Error handling | No exception internals or secrets returned |

## Release gate

Do not point the phone's Bridge at v0.4 until all lifecycle and Bridge tests pass against a disposable database, a backup of the real database is verified, and the exact CLI invocation has been confirmed from source.
