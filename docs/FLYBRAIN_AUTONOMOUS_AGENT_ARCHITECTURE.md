# FlyBrain Autonomous Agent Architecture

Status: design baseline; implementation and device validation are pending.

## 1. Product objective

FlyBrain is intended to become a user-directed, multi-domain autonomous agent that can plan work, select tools, execute bounded actions, inspect outcomes, preserve useful project knowledge, and report evidence. The Android/Termux phone is one execution node, not the whole system.

Target capabilities:
- Browser research and interaction through a dedicated automation profile.
- Local project and repository operations through narrowly scoped adapters.
- Authorized security assessment and defensive learning labs.
- Structured research, document analysis, and project workflows.
- Moodle course navigation, reading, note creation, and learning assistance in the user's own authenticated session.
- Persistent, auditable task state, with resumable execution and explicit approval gates.

This document is an architecture target, not a claim that these capabilities are already implemented.

## 2. Proposed architecture

    User / ChatGPT / optional messaging interface
                        |
                 Intent & Planner
                        |
           Policy Engine + Approval Gate
                        |
            Task Queue / Event Journal
                        |
            Orchestrator / Agent Runtime
              |         |          |
           Browser    Security   Project & Data
           Adapter    Adapters    Adapters
              |         |          |
           Chromium   Lab tools   GitHub/files/
           CDP        & scanners  documents/APIs
              |
       Android / Termux execution node

Shared services: model gateway, encrypted secrets store, evidence store,
project memory, telemetry, and a restricted outbound relay (future).

### 2.1 Reasoning and orchestration

- Use a pluggable model interface; do not hard-code one model provider.
- Convert user requests into typed tasks with goals, scope, constraints, and acceptance criteria.
- Decompose independent subtasks and run them concurrently only when their side effects are isolated.
- Persist task state, tool inputs/outputs, evidence references, retries, and checkpoints.
- Require a verification step before marking consequential work complete.
- Distinguish observed facts, model inferences, and unresolved assumptions.

### 2.2 Policy and permissions

Every tool call must declare: capability, target, scope, read/write impact, data sensitivity, timeout, and approval class.

Default classes:
1. Read-only: may run automatically within configured scope.
2. Reversible low-impact writes: may run only in a designated staging/workspace and produce an audit record.
3. External or consequential actions: require a per-action user confirmation.
4. Disallowed actions: credential theft, unauthorized access, destructive testing, persistence, stealth, and attempts to bypass access controls.

No generic shell endpoint is exposed to a remote caller. Local command execution uses named adapters, fixed argument construction, strict validation, timeouts, output limits, and an allowlist. Secrets are never included in logs or model-visible tool output unless essential and explicitly permitted.

### 2.3 Task runtime

- Retain SQLite initially, with transactions, generation fencing, bounded leases, heartbeat shutdown before completion, retry budgets, and integrity checks.
- Keep the actual Worker v0.4 source and CLI as the authority for local runtime behavior; do not substitute a newly invented worker.
- Add a stable task envelope and versioned adapter contract before connecting new capabilities.
- Use disposable databases for concurrency, recovery, and migration tests.
- Never run old and new workers against the same live queue during migration.

### 2.4 Browser automation (TinyFish replacement path)

Preferred initial backend: the existing local Chromium instance controlled through CDP on loopback, with a dedicated automation profile. agent-browser may provide higher-level accessibility snapshots and element references when its Android build is verified.

The browser adapter should expose typed operations such as:
- open an allowlisted URL;
- inspect page title, URL, accessibility tree, and visible text;
- click or fill a uniquely identified element;
- wait for a navigation or a specific page condition;
- capture a screenshot and structured result;
- download a user-requested file into a designated workspace.

Do not expose arbitrary JavaScript evaluation, unrestricted downloads, browser profile access, or arbitrary CDP commands through the Bridge. CDP is a privileged interface and must remain loopback-only. Use a separate browser profile, not the user's personal browsing profile.

A cloud agent cannot reach the phone's 127.0.0.1 endpoint directly. Replacing TinyFish for cloud-originated tasks therefore requires either:
- a local agent runtime that receives the task and calls the model provider; or
- a separately designed outbound authenticated relay with device-bound credentials, replay protection, narrow task capabilities, rate limits, and revocation.

Do not expose CDP or the Bridge port to the public internet as a shortcut.

### 2.5 Security assessment adapters

Build a tool registry around purpose-specific adapters rather than installing an unrestricted Kali environment and exposing its shell.

Suggested staged families:
- Passive network inventory and service identification.
- HTTP/TLS configuration inspection.
- Web application checks against explicitly authorized targets.
- Authentication-flow validation using a dedicated test account.
- Local static analysis, dependency review, and repository security checks.
- Lab-only exploit education in intentionally vulnerable environments.

Each adapter must define safe defaults, target allowlists, request/time limits, rate limits, output redaction, and evidence capture. Brute force, credential harvesting, auth bypass, denial of service, subscriber-data extraction, router configuration changes, and testing third-party systems are not autonomous defaults. Kali tools can be evaluated individually for ARM64/Termux or a contained proot lab; tool availability does not grant authorization to use them on a target.

### 2.6 Moodle and learning workflow

Use the user's own authenticated browser session and only the courses and content they are authorized to access.

Initial capabilities:
- Navigate course pages and retrieve visible learning materials.
- Summarize lessons and explain concepts.
- Build revision notes, flashcards, practice questions, and study plans.
- Help solve practice exercises with reasoning and references to course material.
- Track user-approved study tasks.

For graded quizzes, exams, or submissions, the agent should explain and help the user reason through the material, but must not impersonate the user or submit answers without an explicit, informed user action. Never collect or transmit Moodle passwords; rely on the browser's local authenticated session.

## 3. Delivery phases and release gates

### Phase 0 — Stabilize the foundation
- Re-run and repair the Bridge v0.2 Python 3.12/3.14 tests.
- Verify Android/Termux compatibility on the device.
- Recover the exact local Worker v0.4 source and its CLI.
- Test worker lifecycle and migration on a disposable database.
- Confirm Bridge and CDP remain bound to loopback.

Exit gate: repeatable passing CI, device smoke tests, and a verified backup/rollback procedure.

### Phase 1 — Capability and policy layer
- Define the typed task envelope, tool manifest, permission classes, audit events, and approval protocol.
- Add a dry-run planner and policy tests.
- Keep the existing Bridge API backward compatible.

Exit gate: denied operations are rejected before execution; every accepted operation is attributable and bounded.

### Phase 2 — Browser adapter
- Implement a CDP health/identity probe.
- Add read-only navigation and page-inspection operations.
- Add constrained click/fill operations and screenshot evidence.
- Test on local fixtures before external websites.
- Add a session isolation and credential-handling review.

Exit gate: reliable browser tasks with deterministic fixture tests and no public CDP exposure.

### Phase 3 — Model-connected orchestration
- Connect a local runtime to a selected model provider through a documented interface.
- Add plan/execute/observe/verify loops, bounded retries, and resumable tasks.
- Implement outbound relay only if cloud-to-device execution is required.

Exit gate: the model can request only registered tools; policy checks run independently of model instructions.

### Phase 4 — Security and project toolkits
- Add read-only repository and device diagnostics.
- Add passive network and web assessment adapters for authorized targets.
- Add lab workflows and structured evidence reports.
- Evaluate Kali/proot packages individually for device compatibility and isolation.

Exit gate: each tool has a test fixture, explicit scope enforcement, and documented impact.

### Phase 5 — Moodle and general web workflows
- Implement course navigation, content extraction, and study assistance.
- Add user-reviewed form filling only where permitted.
- Require the user to perform final graded submissions or other consequential actions.

Exit gate: session isolation, privacy controls, and user-visible confirmation before external submission.

## 4. Immediate next engineering tasks

1. Diagnose and fix the failing Bridge CI run; merge status alone is not test evidence.
2. Add a Termux-specific smoke test script for the Bridge that does not print the token or modify the production database.
3. Locate and verify the exact Worker v0.4 source and CLI before connecting it.
4. Define the versioned task/tool contract and policy tests.
5. Build the first browser adapter against local fixture pages, then integrate it with the task runtime.

## 5. Current verified boundary

At the time this document is written:
- Bridge v0.2 source, tests, and documentation are merged in termux-agent-browser.
- The Bridge implementation still invokes the legacy fixed worker.py run-once command.
- The reviewed local Worker v0.4 source has not yet been located in the inspected GitHub repositories.
- The local Chromium/CDP installation was previously reported as working on the user's phone, but this repository change did not access or modify the device.
- The failing GitHub Actions run for the pre-merge Bridge commit must be repaired and rerun.
- No model-connected autonomous runtime, cloud relay, TinyFish replacement, security-tool execution, or Moodle integration is implemented by this design document.

## 6. Acceptance principles

A feature is complete only when:
- source and configuration are versioned;
- unit and integration tests pass;
- the relevant device/platform test passes;
- permissions and failure modes are reviewed;
- outputs include evidence and a clear completion status;
- rollback is documented;
- no secrets or personal session data leak into logs, GitHub, or model context.
