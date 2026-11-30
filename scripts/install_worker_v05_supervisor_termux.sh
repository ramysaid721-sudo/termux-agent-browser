#!/data/data/com.termux/files/usr/bin/bash
# Install the pinned Worker v0.5 + one-shot supervisor candidate on Termux.
# Downloads immutable GitHub content, verifies Git blob SHAs, tests in staging,
# backs up replaced files, then installs. Never opens or changes flybrain.db.
set -Eeuo pipefail

ROOT="$HOME/flybrain"
COMMIT="dea9ae57196f543654bbc70cd34ba5fbe8537776"
RAW="https://raw.githubusercontent.com/ramysaid721-sudo/termux-agent-browser/$COMMIT"
TMP="$(mktemp -d "$ROOT/.worker-v05-supervisor-install.XXXXXX")"
BACKUP=""
INSTALLED=0

cleanup() { rm -rf "$TMP"; }
trap cleanup EXIT

mkdir -p "$ROOT"
mkdir -p "$TMP/flybrain-worker" "$TMP/flybrain-browser" "$TMP/flybrain-orchestrator"

download() {
  local path="$1"
  curl --fail --silent --show-error --location --retry 2 \
    "$RAW/$path" -o "$TMP/$path"
}

FILES=(
  "flybrain-worker/worker_v05.py"
  "flybrain-worker/test_worker_v05.py"
  "flybrain-worker/worker_cli.py"
  "flybrain-worker/test_worker_cli.py"
  "flybrain-worker/CLI_README.md"
  "flybrain-worker/worker_policy.py"
  "flybrain-worker/worker_supervisor.py"
  "flybrain-worker/test_worker_supervisor.py"
  "flybrain-worker/test_worker_policy.py"
  "flybrain-worker/test_worker_supervisor_integration.py"
  "flybrain-browser/audit_journal.py"
  "flybrain-browser/test_audit_journal.py"
  "flybrain-browser/browser_toolset.py"
  "flybrain-browser/cdp_adapter.py"
  "flybrain-browser/policy_engine.py"
  "flybrain-orchestrator/plan_gate.py"
  "flybrain-orchestrator/test_plan_gate.py"
  "flybrain-orchestrator/README.md"
  "flybrain-orchestrator/model_gateway.py"
  "flybrain-orchestrator/test_model_gateway.py"
  "flybrain-orchestrator/orchestrator.py"
  "flybrain-orchestrator/test_orchestrator.py"
  "flybrain-orchestrator/runtime_cli.py"
  "flybrain-orchestrator/test_runtime_cli.py"
  "flybrain-orchestrator/test_runtime_integration.py"
  "flybrain-orchestrator/test_real_cdp_integration.py"
  "flybrain-orchestrator/test_model_gateway_http_integration.py"
  "flybrain-orchestrator/test_full_model_browser_e2e.py"
)

for path in "${FILES[@]}"; do download "$path"; done

python - "$TMP" <<'PY'
import hashlib, pathlib, sys
root = pathlib.Path(sys.argv[1])
expected = {
"flybrain-worker/worker_v05.py":"6676a32026af037d92d5e95161af349472dc817f",
"flybrain-worker/test_worker_v05.py":"099f4d2eeb7374dc2cd316697982a0d8821e7234",
"flybrain-worker/worker_cli.py":"531736ed7d41741e0ffcecb9b07a35b1ca637205",
"flybrain-worker/test_worker_cli.py":"184a719e29c8b30443b7f8663fa4e9e757f4b93f",
"flybrain-worker/CLI_README.md":"746661b388167f584f5da1c7ec2d0bd30700b624",
"flybrain-worker/worker_policy.py":"a04f7789f8f2c9f3fa2d3960bfd1021f36cfc604",
"flybrain-worker/worker_supervisor.py":"9ae2da23ffd7abfc5168d53b47362f92ea62f3d9",
"flybrain-worker/test_worker_supervisor.py":"4d639517a965b8ea868fea268cb4853cbbd87dcf",
"flybrain-worker/test_worker_policy.py":"c089dfddee696e6d75e4ad3852277f44f3bb2925",
"flybrain-worker/test_worker_supervisor_integration.py":"20baeb8171a49e39ae7197349b9430ead86ed29b",
"flybrain-browser/audit_journal.py":"5ed78489d12e4aa9590c838c5848f34293e159cd",
"flybrain-browser/test_audit_journal.py":"277fcb8683566caeff3cad9e1e0ec03e9f1bd522",
"flybrain-browser/browser_toolset.py":"4aef3ab9d6a96bd146edd9663266f731a61829a0",
"flybrain-browser/cdp_adapter.py":"6d81c5ce7cab3f8369180eab853c838a4197befc",
"flybrain-browser/policy_engine.py":"7f92ec1be91b60ec80871e320c986fd33e8684d0",
"flybrain-orchestrator/plan_gate.py":"23f39ef662f4ed0864385289dd09ae1ce6c3291f",
"flybrain-orchestrator/test_plan_gate.py":"29213481d8b4ccf8fa89be4a0c3b9f306349ad9a",
"flybrain-orchestrator/README.md":"a454cfa513715b94b08e5d1c5da053946fbe5408",
"flybrain-orchestrator/model_gateway.py":"88c0d63e1ea1dff6be2c300c83f88f9edd76546d",
"flybrain-orchestrator/test_model_gateway.py":"81d2a89244492e156763017aa9488c2fb15dcd17",
"flybrain-orchestrator/orchestrator.py":"0b8139a4b095ce7bf6cd42f2db9016cbf119f82a",
"flybrain-orchestrator/test_orchestrator.py":"a1af4b0026aeda09e0169b8017bab2a0299d2fc2",
"flybrain-orchestrator/runtime_cli.py":"ab93a838cec2dfa0b5bb8a2499f64f1dd27f10ed",
"flybrain-orchestrator/test_runtime_cli.py":"19132db008cea90a62128590e3c2e537cd77b56b",
"flybrain-orchestrator/test_runtime_integration.py":"17fdff674d4197cb9e64fd2271b10188ed08fdd2",
"flybrain-orchestrator/test_real_cdp_integration.py":"abc17ea0857e817fbe54241e37f95fc2c21728e0",
"flybrain-orchestrator/test_model_gateway_http_integration.py":"9e5bed99be5d44264fa0166d197e962334dc4d2c",
"flybrain-orchestrator/test_full_model_browser_e2e.py":"ac80d0469e9a290b6f17395e63994f7b2512b68d",
}
for rel, sha in expected.items():
    data = (root / rel).read_bytes()
    blob = b"blob " + str(len(data)).encode() + bytes([0]) + data
    actual = hashlib.sha1(blob).hexdigest()
    if actual != sha:
        raise SystemExit(f"CONTENT_VERIFICATION_FAILED: {rel}")
print("PINNED_CONTENT_VERIFICATION: PASS")
PY

python -m py_compile "$TMP/flybrain-worker/worker_v05.py" \
  "$TMP/flybrain-worker/worker_cli.py" \
  "$TMP/flybrain-worker/worker_policy.py" \
  "$TMP/flybrain-worker/worker_supervisor.py" \
  "$TMP/flybrain-browser/audit_journal.py" \
  "$TMP/flybrain-orchestrator/plan_gate.py" \
  "$TMP/flybrain-orchestrator/model_gateway.py" \
  "$TMP/flybrain-orchestrator/orchestrator.py" \
  "$TMP/flybrain-orchestrator/runtime_cli.py" \
  "$TMP/flybrain-orchestrator/test_runtime_integration.py" \
  "$TMP/flybrain-orchestrator/test_real_cdp_integration.py" \
  "$TMP/flybrain-orchestrator/test_model_gateway_http_integration.py" \
  "$TMP/flybrain-orchestrator/test_full_model_browser_e2e.py"
(
  cd "$TMP/flybrain-worker"
  python -m unittest -v test_worker_v05.py test_worker_cli.py \
    test_worker_supervisor.py test_worker_policy.py \
    test_worker_supervisor_integration.py
)
(
  cd "$TMP/flybrain-browser"
  python -m unittest -v test_audit_journal.py
)
(
  cd "$TMP/flybrain-orchestrator"
  python -m py_compile plan_gate.py test_plan_gate.py
  python -m unittest -v test_plan_gate.py test_model_gateway.py test_orchestrator.py test_runtime_cli.py test_runtime_integration.py test_real_cdp_integration.py test_model_gateway_http_integration.py
  FLYBRAIN_RUN_FULL_E2E_TESTS=YES FLYBRAIN_FULL_E2E_APPROVAL=YES python -m unittest -v test_full_model_browser_e2e.py
)
echo "STAGING_VALIDATION: PASS"

mkdir -p "$ROOT/flybrain-worker" "$ROOT/flybrain-browser" "$ROOT/flybrain-orchestrator"
BACKUP="$ROOT/backup_worker_v05_supervisor_$(date +%Y%m%d_%H%M%S)"
mkdir -m 700 "$BACKUP"
for path in "${FILES[@]}"; do
  target="$ROOT/$path"
  if [ -f "$target" ]; then
    mkdir -p "$BACKUP/$(dirname "$path")"
    cp -p "$target" "$BACKUP/$path"
  fi
done

rollback() {
  for path in "${FILES[@]}"; do
    target="$ROOT/$path"
    if [ -f "$BACKUP/$path" ]; then
      cp -p "$BACKUP/$path" "$target"
    else
      rm -f "$target"
    fi
  done
}
trap 'status=$?; if [ "$status" -ne 0 ] && [ "$INSTALLED" -eq 1 ]; then rollback; echo "ROLLBACK: COMPLETE"; fi; cleanup; exit "$status"' EXIT

INSTALLED=1
for path in "${FILES[@]}"; do
  install -m 600 "$TMP/$path" "$ROOT/$path"
done

python -m py_compile "$ROOT/flybrain-worker/worker_v05.py" \
  "$ROOT/flybrain-worker/worker_cli.py" \
  "$ROOT/flybrain-worker/worker_policy.py" \
  "$ROOT/flybrain-worker/worker_supervisor.py" \
  "$ROOT/flybrain-browser/audit_journal.py" \
  "$ROOT/flybrain-orchestrator/plan_gate.py" \
  "$ROOT/flybrain-orchestrator/model_gateway.py" \
  "$ROOT/flybrain-orchestrator/orchestrator.py" \
  "$ROOT/flybrain-orchestrator/runtime_cli.py" \
  "$ROOT/flybrain-orchestrator/test_runtime_integration.py" \
  "$ROOT/flybrain-orchestrator/test_real_cdp_integration.py" \
  "$ROOT/flybrain-orchestrator/test_model_gateway_http_integration.py" \
  "$ROOT/flybrain-orchestrator/test_full_model_browser_e2e.py"
(
  cd "$ROOT/flybrain-worker"
  python -m unittest -v test_worker_v05.py test_worker_cli.py \
    test_worker_supervisor.py test_worker_policy.py \
    test_worker_supervisor_integration.py
)
(
  cd "$ROOT/flybrain-browser"
  python -m unittest -v test_audit_journal.py
)
(
  cd "$ROOT/flybrain-orchestrator"
  python -m py_compile plan_gate.py test_plan_gate.py
  python -m unittest -v test_plan_gate.py test_model_gateway.py test_orchestrator.py test_runtime_cli.py test_runtime_integration.py test_real_cdp_integration.py test_model_gateway_http_integration.py
  FLYBRAIN_RUN_FULL_E2E_TESTS=YES FLYBRAIN_FULL_E2E_APPROVAL=YES python -m unittest -v test_full_model_browser_e2e.py
)

echo "INSTALLATION: PASS"
echo "FILES_INSTALLED: ${#FILES[@]}"
echo "BACKUP: $BACKUP"
echo "DATABASE_MODIFIED: NO"
echo "WORKER_SERVICE_STARTED: NO"
