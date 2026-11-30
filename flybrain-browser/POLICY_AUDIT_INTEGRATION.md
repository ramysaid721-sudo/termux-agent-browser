# Browser policy and durable audit journal

This milestone adds two standard-library components:

- `BrowserPolicy`: short-lived, session-scoped grants for only page listing and
  visible-text reading. Grants are bounded by expiry and use count. Reading
  text requires an explicit allowlist of page target IDs.
- `AuditJournal`: metadata-only SQLite journal with private path checks,
  append-only triggers, full synchronous commits, and a SHA-256 hash chain.

## Trust boundary

Only trusted orchestration code may call `BrowserPolicy.grant()`, and only
after it has obtained an explicit user approval for the current session and
scope. The policy class is not an identity provider and cannot independently
prove that a user approved anything. Do not expose the policy object or grant
method to model-generated code or untrusted plugins.

Use a private directory (0700) and a journal file (0600), for example
`~/.config/flybrain/browser-audit.sqlite3`. The journal rejects symlinks,
non-regular files, ownership mismatches, and group/world-accessible paths.
Its append-only triggers deter accidental edits; the hash chain detects
content alteration. This is tamper-evident, not tamper-proof against an actor
who can replace the database and its schema.

## BrowserReadOnlyToolset wiring

Construct one policy instance and one journal in the trusted local runtime.
Pass the policy callable and journal callable to `BrowserReadOnlyToolset`.
The toolset must be bound to the active session ID. Do not enable registry
execution until the actual worker/orchestrator has a verified session model,
approval UX, journal lifecycle, and integration tests.

The browser operations remain non-autonomous. No navigation, clicking,
form-filling, form submission, downloads, cookies, or arbitrary JavaScript
are introduced by this milestone.

## Verification

```bash
cd flybrain-browser
python -m py_compile policy_engine.py audit_journal.py test_policy_engine.py test_audit_journal.py
python -m unittest -v test_policy_engine.py test_audit_journal.py
```

Tests use temporary directories and synthetic events. They do not connect to
Chromium, inspect personal browser content, or modify the FlyBrain task DB.
