# FlyBrain Model Gateway + Orchestrator v0.2

## What is implemented

- Provider-neutral OpenAI Chat Completions-compatible model gateway.
- Configuration through `FLYBRAIN_MODEL_BASE_URL`, `FLYBRAIN_MODEL_NAME`,
  and the secret environment variable `FLYBRAIN_MODEL_API_KEY`.
- HTTPS is required for remote endpoints. Plain HTTP is allowed only for
  loopback model servers such as a local Ollama-compatible endpoint.
- Redirects are disabled; request timeouts and response size are bounded.
- Model output remains untrusted and is passed through `validate_plan`.
- A fixed executor supports only the two policy-gated, read-only Chromium
  capabilities already exposed by `BrowserReadOnlyToolset`.
- Every step requires a trusted host approval callback. The browser toolset's
  own policy gate and durable audit callback remain independently mandatory.
- The orchestrator records plan and step metadata through a required audit
  callback. It never places page content, prompts, credentials, or model output
  into the audit journal.
- Results are bounded. Failed dependencies are skipped; there is no implicit
  retry or autonomous queue dispatch.

## Runtime integration contract

Construct `OpenAICompatibleModelGateway`, `AuditJournal`, and the existing
`BrowserReadOnlyToolset` in trusted host code. Supply two separate callbacks:
1. `approval_gate(request)`: returns literal True only after an explicit
   approval bound to the exact session, step, capability, and arguments.
2. Browser toolset policy gate: independently authorizes its own adapter call.

The audit callback passed to the orchestrator must durably accept
`orchestrator.plan` and `orchestrator.step` events. The updated
`AuditJournal` in this release supports these metadata-only event types.

## Deliberate boundaries

This release does not implement shell execution, file writes, network scanning,
Moodle access, service control, generic Worker queue dispatch, background
daemons, or automatic retries. It does not provision model credentials.
No secrets belong in source control. Model gateway requests send the user's
goal to the configured model provider; choose the endpoint and data policy
accordingly. Local loopback model servers can be used without external transfer.
