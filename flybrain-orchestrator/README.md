# FlyBrain Orchestrator — Plan Gate v0.1

## Purpose

This package begins the provider-neutral orchestration layer. It accepts an
untrusted structured proposal from a future model adapter and validates it
against a small, explicit capability allowlist.

## Current capability contracts

- `browser.chromium.list_pages`: no arguments; browser-read permission.
- `browser.chromium.read_page_text`: one validated local target ID; browser-read permission.
- `worker.v05.run_once`: no arguments; worker-execute permission.

Every step is marked as requiring approval and non-autonomous. A plan cannot
supply its own session identity, approval ID, permission, executable path,
command, or arbitrary adapter name. The trusted host supplies the session ID.

## Validation guarantees

- Strict top-level and per-step keys.
- Bounded plan size, goal, identifiers, and JSON argument depth/size.
- Exact capability and argument allowlists.
- Safe browser target identifier validation.
- Unique step IDs, known dependencies, cycle rejection, deterministic
  topological execution order.
- No execution, policy grant, network access, credential access, or database
  access occurs in this module.

## Deliberate limitations

This is a planning-validation boundary, not yet an autonomous agent. It does
not call an LLM, execute a step, retry tasks, or grant permissions. The next
integration stage must bind each validated capability to its existing
policy-gated adapter and append-only audit journal, with a separate approval
decision for each consequential step. Tool outputs must remain untrusted data.
