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

## Interactive Termux entry point

`runtime_cli.py` is the first local host integration. It requires the
explicit `--confirm-model-transfer` flag and then displays the configured
model endpoint and model name before asking for the exact word `YES`. The
task goal is not sent unless that second confirmation is accepted. API keys
are never displayed. A non-interactive or closed input stream fails closed.
After model-transfer consent, it prompts for the task goal using hidden terminal input; the goal is not accepted as a command-line argument. If a non-echoing terminal is unavailable, input fails closed. It then creates a private audit directory under
`~/.flybrain/audit`, generates a host-side session ID, and prompts with the
exact capability and target before every browser action. Only typing the exact
word `YES` grants a one-use, 90-second, session-scoped BrowserPolicy approval.

Example after configuring the model environment:

```bash
cd ~/flybrain/flybrain-orchestrator
python runtime_cli.py --confirm-model-transfer
```

The CLI first prints the resolved endpoint (including its API path) and model
identifier, then asks for a separate exact `YES` confirmation. After consent,
it reads the task goal through a non-echoing terminal prompt. Goals are never
passed in command arguments, avoiding shell-history and process-list exposure.
If the destination is declined, the terminal cannot provide hidden input, or
the goal is empty/over 4000 characters, no model request is made.

For a compatible local model server, set `FLYBRAIN_MODEL_BASE_URL` to its
loopback endpoint (for example `http://127.0.0.1:11434/v1`) and set
`FLYBRAIN_MODEL_NAME`. For a remote provider, use HTTPS and set the API key
only in `FLYBRAIN_MODEL_API_KEY` in the process environment. Never place keys
in command arguments, source files, or GitHub.

## Runtime integration contract

Construct `OpenAICompatibleModelGateway`, `AuditJournal`, and the existing
`BrowserReadOnlyToolset` in trusted host code. Supply two separate callbacks:
1. `approval_gate(request)`: returns literal True only after an explicit
   approval bound to the exact session, step, capability, and arguments.
2. Browser toolset policy gate: independently authorizes its own adapter call.

The audit callback passed to the orchestrator must durably accept
`orchestrator.plan` and `orchestrator.step` events. The updated
`AuditJournal` in this release supports these metadata-only event types.

## Optional real Chromium end-to-end verification

The opt-in `test_real_cdp_integration.py` test launches a **separate headless
Chromium process** with a fresh temporary profile and opens only
`about:blank`. It never attaches to the user's existing browser profile.
It then exercises the actual loopback CDP adapter through the validated
orchestrator, explicit per-step approval, BrowserPolicy, BrowserReadOnlyToolset,
and the metadata-only AuditJournal. The test shuts down the isolated Chromium
process group and removes its temporary profile.

The test is skipped during ordinary installation unless both explicit opt-in
variables are set. Run it after installation:

```bash
cd ~/flybrain/flybrain-orchestrator
FLYBRAIN_RUN_REAL_CDP_TESTS=YES \
FLYBRAIN_REAL_CDP_TEST_APPROVAL=YES \
python -m unittest -v test_real_cdp_integration.py
```

Chromium must be available on `PATH`. If it is installed under a non-standard
name or location, set `FLYBRAIN_CHROMIUM_BIN` to its executable path. The test
uses a deterministic model stub, not a live model provider; it verifies the
real browser transport and execution/policy/audit path without sending data
to an external model service.

## Real Model Gateway HTTP integration

`test_model_gateway_http_integration.py` starts a temporary HTTP server bound
only to `127.0.0.1`. It sends a real HTTP request through
`OpenAICompatibleModelGateway`, checks the OpenAI-compatible request shape,
receives a structured plan, and passes that untrusted plan through
`validate_plan`. The test uses a deterministic local response, no API key,
no external network, and no live model provider. It runs as part of the normal
orchestrator test suite.

Run it directly with:

```bash
cd ~/flybrain/flybrain-orchestrator
python -m unittest -v test_model_gateway_http_integration.py
```

## Deliberate boundaries

This release does not implement shell execution, file writes, network scanning,
Moodle access, service control, generic Worker queue dispatch, background
daemons, or automatic retries. It does not provision model credentials.
No secrets belong in source control. Model gateway requests send the user's
goal to the configured model provider; choose the endpoint and data policy
accordingly. Local loopback model servers can be used without external transfer.
