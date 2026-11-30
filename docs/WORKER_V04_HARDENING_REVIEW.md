# Worker v0.4 Hardening Review

Status: source review based on the complete 275-line `worker_v04.py` supplied by the project owner on 2026-11-30. This document is a review artifact, not a replacement implementation and not evidence of deployment to the Android/Termux runtime.

## Scope and invariants

The worker is responsible for queue claiming, lease ownership, retries, and task lifecycle. Tool authorization, tool execution, browser access, and audit policy remain separate layers.

Required invariants:

1. A task has at most one current owner generation.
2. Only the current owner, with an unexpired lease, may renew or finish a running task.
3. Task status, worker lease state, and lifecycle event must commit atomically.
4. Recovery may transition only rows it successfully changed.
5. A worker must not call completion while its heartbeat thread can still renew the lease.
6. Invalid task payloads and execution failures must fail closed and must not leak credentials into persistent logs.

## Findings in the supplied v0.4 source

### W-01 — Heartbeat join is bounded (high)

In `run_once()`, `thread.join(timeout=2)` does not establish that the heartbeat thread has terminated. The worker may proceed to `finish_task()` while a renewal attempt is still in progress.

Recommended correction: signal stop and join without a timeout before completion. The renewal operation already has a bounded SQLite busy timeout, so the join may wait for an in-flight database operation, but it must not allow overlapping heartbeat and finish logic. The heartbeat body should catch unexpected exceptions, set the ownership-lost/error signal, and terminate; otherwise a daemon-thread exception can leave the main thread unaware of the renewal failure.

### W-02 — Completion does not verify the lease-release update (high)

`finish_task()` checks worker ID, generation, and lease expiry, then updates the task row. It subsequently updates `worker_state.lease_until` but ignores that update's rowcount.

Required correction: perform both guarded updates inside the same `BEGIN IMMEDIATE` transaction; require exactly one affected row for each; if either condition fails, roll back the entire transition. Append the completion/failure event in that same transaction. Never return a failure after an earlier write unless the transaction has explicitly been rolled back.

### W-03 — Recovery counters/events are not conditioned on successful state transitions (medium)

`recover_tasks()` updates task status and then logs an event/increments a counter without checking the task update rowcount. The immediate transaction serializes SQLite writers, which reduces contention, but rowcount checks remain necessary to keep counters and the event journal consistent with actual transitions.

Required correction: for every expired or orphaned task, require exactly one guarded status update before changing worker state, appending the event, or incrementing a counter. Keep all corresponding writes in the same transaction.

### W-04 — Retry exhaustion claim path does not verify the guarded update (medium)

The exhausted-attempt branch in `claim_task()` logs `retry_exhausted` after a guarded pending-to-failed update without checking its rowcount. Check that exactly one row transitioned before appending the event.

### W-05 — Renewal input validation is incomplete (medium)

`claim_task()` rejects non-positive lease durations, but `renew_lease()` does not. Validate renewal duration as a positive finite number. Validate `max_attempts` as a positive integer (explicitly reject booleans, which are integers in Python). Validate numeric durations against NaN/infinity as well.

### W-06 — Heartbeat exceptions are not propagated to the main worker (medium)

The heartbeat thread handles a false return from `renew_lease()`, but an exception from SQLite or event logging can terminate the thread without setting `lost`. Catch exceptions inside the heartbeat thread, set a failure/ownership-uncertain signal, and do not attempt task completion on an uncertain lease.

### W-07 — Payload and error boundaries need hardening (medium)

`execute_task()` assumes decoded JSON is an object. Validate that the payload is a dictionary and enforce bounded input sizes before dispatch. Bound and sanitize persisted exception text; avoid recording tokens, passwords, session material, or full request/response bodies. Keep detailed diagnostics local and access-controlled.

## Transactional completion algorithm

Within one `BEGIN IMMEDIATE` transaction:

1. Read the worker state for the task.
2. Require matching `worker_id`, matching `generation`, and `lease_until > now`.
3. Conditionally release the lease with a WHERE clause matching task ID, worker ID, generation, and unexpired lease; require rowcount = 1.
4. Conditionally update the task from `running` to the intended terminal state; require rowcount = 1.
5. Append the lifecycle event.
6. Commit only after all steps succeed. Any failed guard or write must roll back all preceding writes.

The task update and lease release are deliberately in the same transaction. Do not use a success-shaped early return after partial writes.

## Recovery algorithm

Within one `BEGIN IMMEDIATE` transaction:

- Select expired running tasks.
- For each candidate, conditionally transition `running` to `pending` or `failed` according to the persisted attempt limit.
- If and only if the task transition affected one row, clear its lease using a task/owner/generation guard, append the matching event, and increment the matching result counter.
- If the lease clear or event insert fails, roll back the transaction.
- Mark running tasks with no worker-state row as orphaned only after a successful guarded transition.
- Preserve generation; a future claim increments it, fencing off stale workers.

## Required regression tests

1. Heartbeat thread has terminated before `finish_task()` is entered.
2. Renewal exception marks ownership uncertain and prevents completion.
3. A stale generation cannot renew or finish after a newer claim.
4. An expired lease cannot finish even if worker ID and generation still match.
5. Failure to release the lease rolls back the task terminal-state update.
6. Failure to append the event rolls back both task and worker-state changes.
7. Recovery logs/counts only successful guarded transitions.
8. Concurrent recovery calls do not duplicate transitions or events.
9. Concurrent claims cannot assign the same pending task to two workers.
10. Retry exhaustion transitions exactly once.
11. Invalid lease values (zero, negative, NaN, infinity, booleans) are rejected.
12. Non-object JSON payloads fail safely.
13. Persisted error strings are bounded and pass through secret redaction.
14. SQLite busy/locked errors during heartbeat never result in a false completion.

## Integration boundary

The worker must not directly execute arbitrary shell commands, browser navigation, security scanners, or Moodle submissions. It should dispatch only registered task types to bounded adapters. Each adapter must independently enforce scope and authorization; browser actions must pass the browser policy gate and durable audit journal. Tool discovery does not imply execution permission.

## Deployment gate

This review does not authorize replacing the local worker or running recovery against the live database. Before deployment:

- implement the corrections in a versioned candidate;
- run the regression suite against isolated temporary SQLite databases;
- run static compilation and the existing worker tests;
- verify schema compatibility with the actual local `core.py` and database schema;
- stop the worker cleanly and make a verified backup;
- install atomically with rollback on any failed check;
- start exactly one worker version and verify task/lease/event consistency.

The supplied local source is not currently present in this repository, so this review does not claim that the repository contains or builds the phone's exact worker.
