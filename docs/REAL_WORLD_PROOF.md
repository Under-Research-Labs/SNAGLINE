# Real-World Validation: SNAGLINE on a Live LLM

> **Purpose.** This document records what SNAGLINE has been observed to do,
> what can be reproduced offline on the current tree, and what remains
> historical or unverified. It keeps the original live-LLM captures for
> provenance, but clearly separates them from the results verified during the
> current refresh.

## 0. Verification status and how to read this document

**Verified against:** base commit `feab6f4` (`feab6f46837fb4e1b1a0a6bf77662f157c3f4e7c`),
on 2027-01-01 UTC. The working tree carried only this documentation refresh
while the commands below were run.

**Environment:** Linux x86_64 (Ubuntu 24.04.5 LTS), AMD EPYC 9D25, CPython
3.12.3, project virtual environment with the `dev` extra (`pytest` 9.2.0,
`ruff` 0.17.8, `mypy` 2.5.0, `PyYAML` 6.0.5). Verification runs set
`PYTHONPATH=src` (and put the virtualenv's `bin/` on `PATH` for the smoke
script) so imports resolved to this checkout. Optional framework extras such as
`langchain-core` were **not** installed for these runs. The shell ran as root
(uid 0), which matters for one pre-existing audit-log test noted below.

This document uses three labels:

- **Verified on this checkout** — the command was run here and the recorded
  outcome was observed. These commands are offline unless marked otherwise.
- **Historical live-LLM capture** — kept verbatim from the original validation
  runs. It is not re-run during this refresh (it needs an API key and network
  access) and should not be read as a fresh verification of current behavior.
- **Inference / unverified** — expectations or coverage gaps that were not
  directly exercised here.

Per repository convention, this document quotes commands and outcomes rather
than hand-maintained test counts. Run the commands yourself; counts vary by
platform and installed extras.

---

## 1. Current verified results (offline)

All results in this section were observed on the checkout and environment
described in §0. Commands assume the project virtual environment is active and
the repository is the working directory.

### 1.1 Static checks and test suite

| Check | Command | Observed on this checkout |
|---|---|---|
| Lint | `ruff check src tests` | `All checks passed!` (exit 0) |
| Format | `ruff format --check src tests` | all checked files already formatted (exit 0) |
| Types | `mypy src tests` | `Success: no issues found in 258 source files` (exit 0) |
| Focused security tests | `python -m pytest tests/test_security_evaluation.py tests/test_security_policy.py tests/test_security_scoring.py tests/test_prompt_injection.py tests/test_shell_security.py tests/test_path_security.py tests/test_secret_security.py tests/test_dlp_security.py tests/test_authorize.py -q --no-cov` | passed (exit 0) |
| MCP gateway tests | `python -m pytest tests/test_mcp_gateway.py tests/test_mcp_gateway_example.py -q --no-cov` | passed (exit 0) |
| Adapter tests | `python -m pytest tests/adapters -q --no-cov` | passed; the LangChain integration test skipped because `langchain_core` is not installed (exit 0) |
| Sidecar tests | `python -m pytest tests/test_http_server.py tests/server -q --no-cov` | passed (exit 0) |
| Full suite | `python -m pytest tests/ -q` | one pre-existing failure on a clean tree: `tests/test_security_audit.py::test_failed_log_write_advances_no_witness` fails when run as root, because `chmod 0444` does not prevent root from writing the log; coverage reached 94.15% (exit 1). Re-run as a non-root user to verify the chmod-based test. |

The audit-log failure above was present before any documentation edit and is
environment-dependent, not caused by this refresh.

### 1.2 Detection accuracy and overhead benchmarks

**Accuracy harness** (offline, stdlib-only):

```bash
PYTHONPATH=src python benchmarks/detection_accuracy.py --fixtures benchmarks/fixtures --format table
```

Observed (exit 0):

- `macro-F1: 0.963`
- `episodes: 120 (72 labeled, 48 healthy controls)`
- `healthy controls that fired: 0`
- confusion rows include `stagnation -> loop: 4` and `stall -> meltdown_low: 4`
  (the harness reports them honestly rather than hiding cross-trigger firings).

**Overhead benchmark** (offline, hardware-dependent):

```bash
PYTHONPATH=src python benchmarks/overhead_benchmark.py
```

Observed on this host (exit 0, 200,000 synthetic steps):

- full per-step path: median `17.30 us/step`, p99 `22.98 us/step`
- ingest-only split: median `6.23 us/step`, p99 `9.52 us/step`
- scaled `max_window=512`: median `9.76 us/step`, p99 `13.89 us/step`
- scaled `max_window=2048`: median `9.85 us/step`, p99 `11.97 us/step`

A second run on the same host gave median `17.19 us/step`, p99 `18.50 us/step`;
treat these as machine-specific measurements, not guarantees.

### 1.3 Real-world smoke script and examples

The smoke script exercises the zero-dependency paths, bridges, and sidecar. It
invokes the `snagline` console script, so the project virtual environment must
be first on `PATH` (as described in [CONTRIBUTING](../CONTRIBUTING.md)):

```bash
PATH="$PWD/.venv/bin:$PATH" bash tests/real_world_test.sh
```

Observed (exit 0):

- install/import checks, benchmark, raw loop failing and healthy runs, replay
  fixtures, sidecar `/health`, `/events`, `/hooks/claude-code`, lifecycle-noise
  ignore, command bridge (`snagline hook`), file bridge (`snagline watch
  --file`), and Claude Code hook config all **PASS**;
- LangChain chaos harness, LangGraph agent executor, and `--with-api` real-LLM
  sections **SKIP** because their optional extras/API keys are absent.

Raw loop demo (offline):

```bash
PYTHONPATH=src python examples/raw_loop_example.py
PYTHONPATH=src python examples/raw_loop_example.py --healthy
```

Observed: the faulty run emitted `loop`, `error_cascade`, and
`latency_anomaly` risks (exit 0); the healthy run emitted no risk lines
(exit 0).

Fixture replay (offline):

```bash
snagline replay tests/fixtures/trajectories/injected_loop.jsonl --summary
snagline replay tests/fixtures/trajectories/injected_error_cascade.jsonl --summary
snagline replay tests/fixtures/trajectories/injected_latency_spike.jsonl --summary
snagline replay tests/fixtures/trajectories/healthy_run.jsonl --quiet --summary
snagline replay tests/fixtures/trajectories/injected_governance_decay.jsonl --summary
SNAGLINE_COMPACTION_TRIPWIRE_ENABLED=1 snagline replay tests/fixtures/trajectories/injected_governance_decay.jsonl --summary
```

Observed (all exit 0):

| Fixture | Observed |
|---|---|
| `injected_loop.jsonl` | replayed 24 steps; 1 `loop` risk (`score 0.5`, `warning`, `action repeated 3x in last 12 steps`) |
| `injected_error_cascade.jsonl` | replayed 24 steps; 1 `error_cascade` risk (`score 0.5`, `warning`, `3 consecutive errors`) |
| `injected_latency_spike.jsonl` | replayed 52 steps; 12 `latency_anomaly` risks (`score 1.0`, `critical`, `latency 400ms deviates from baseline (mean 100ms)`) |
| `healthy_run.jsonl` | replayed 24 steps; 0 risks |
| `injected_governance_decay.jsonl` (default) | replayed 6 steps; 0 risks (detector is opt-in) |
| `injected_governance_decay.jsonl` with `SNAGLINE_COMPACTION_TRIPWIRE_ENABLED=1` | replayed 6 steps; 1 `governance_decay` risk (`score 0.9`, `critical`) |

### 1.4 Sidecar and `WebhookSink` wiring

This is an **offline wiring proof**, not a live-model detection run: it
constructs a `FailureRisk` directly and sends it through `WebhookSink` to the
sidecar. It verifies HTTP delivery, retention, and the sidecar log line.

```bash
snagline serve --port 8799 &
python - <<'PY'
from snagline.risk import FailureRisk
from snagline.sinks.webhook import WebhookSink

WebhookSink("http://127.0.0.1:8799/risks").emit(
    FailureRisk(
        episode_id="offline-demo",
        step_id="3",
        score=0.5,
        trigger="error_cascade",
        detail="3 consecutive errors",
        timestamp=1718300000.0,
    )
)
PY
curl -s http://127.0.0.1:8799/risks
kill %1
```

Observed:

- `GET /risks` returned the posted risk with `severity: "warning"` and
  `trigger: "error_cascade"`;
- the sidecar printed:
  `[sidecar] RECEIVED risk -> trigger=error_cascade score=0.5 detail=3 consecutive errors`.

### 1.5 Security evaluation CLI and sidecar endpoint

Offline CLI evaluation:

```bash
snagline eval --tool Read --action read --resource "src/main.py" --json
snagline eval --tool Bash --action execute --resource "rm -rf /" --json
```

Observed:

- `Read` request: `decision: "allow"`, `security_score: 5.0`,
  `policy_configured: false` (exit 0);
- `Bash` destructive request without a policy: `decision: "deny"`,
  `security_score: 98.75`, finding `destructive_command`,
  `policy_configured: false` (exit 2).

Policy-backed CLI evaluation (temporary policy, no network):

```bash
tmp=$(mktemp -d)
cat > "$tmp/policy.yaml" <<'YAML'
version: "1.0"
name: "offline-demo"
default_decision: allow
denied_tools: ["Bash"]
YAML
snagline validate-policy "$tmp/policy.yaml"
snagline eval --tool Bash --action execute --policy "$tmp/policy.yaml" --json
snagline eval --tool Read --action read --policy "$tmp/policy.yaml" --json
rm -rf "$tmp"
```

Observed:

- `validate-policy`: `Policy 'offline-demo' (v1.0) is valid.` (exit 0);
- policy-backed `Bash`: `decision: "deny"`, `policy_configured: true` (exit 2);
- policy-backed `Read`: `decision: "allow"`, `policy_configured: true` (exit 0).

Sidecar `POST /security/eval` with an agent-scoped policy:

```bash
tmp=$(mktemp -d)
cat > "$tmp/policy.json" <<'JSON'
{
  "version": "1.0",
  "name": "agent-scoped-demo",
  "default_decision": "allow",
  "agent_rules": {"worker": {"denied_tools": ["Bash"]}}
}
JSON
snagline serve --port 8798 --policy "$tmp/policy.json" &
sleep 1
curl -s -X POST -H 'Content-Type: application/json' \
  http://127.0.0.1:8798/security/eval \
  -d '{"tool_name":"Bash","action":"execute","agent_id":"worker"}'
curl -s -X POST -H 'Content-Type: application/json' \
  http://127.0.0.1:8798/security/eval \
  -d '{"tool_name":"Read","action":"read","resource":"README.md","agent_id":"worker"}'
kill %1
rm -rf "$tmp"
```

Observed:

- `Bash` for `worker`: `decision: "deny"`, `policy_configured: true`,
  `matched_rules: ["agent_worker_deny"]`, `reason: "Tool 'Bash' denied for
  agent 'worker'"`;
- `Read` for `worker`: `decision: "allow"`, `policy_configured: true`.

### 1.6 MCP security gateway example

```bash
PYTHONPATH=src python examples/mcp_gateway_example.py
```

Observed (exit 0):

- benign `read_file` and `write_file` calls: `ALLOW`;
- destructive shell call (`bash`, `rm -rf /`): `DENY`, reason
  `Security risk score (98.8/100) triggered deny`, finding
  `destructive_command(critical)`;
- agent-scoped `write_file` for `untrusted_worker`: `DENY`;
- call carrying a bearer-style secret: `DENY`, finding
  `openai_api_key(critical)`;
- audit log verification reported `chain_valid=True`, and the secret value did
  not appear in the printed output.

---

## 2. Historical live-LLM capture (not re-verified in this refresh)

The following snippets are preserved verbatim from the original validation
runs. They were **not** re-run for this refresh because they require network
access, an API key, and optional LangChain/OpenAI extras that were not
installed on the verification host. They document historical evidence; they are
not a claim about every detail of current behavior.

The original runs used a genuine LangChain 1.x `create_agent` agent with
`openai/gpt-oss-20b:free` via OpenRouter, a local `Monitor`, and a
`WebhookSink` posting to the sidecar's `POST /risks` endpoint. The API key was
supplied only through the environment at runtime and was not written to disk.

### 2.1 Error cascade: a real failing tool

Mode `error`, real `openai/gpt-oss-20b:free`, task: *"Call flaky_api with
`https://this-host-does-not-exist.invalid` three times…"*. The tool made a real
network call that could not resolve and raised `URLError` on every attempt.

```
{"episode_id": "real-llm", "step_id": "4", "score": 0.8,
 "trigger": "error_cascade", "detail": "3 consecutive errors",
 "timestamp": 1786769097.1940758}
```

The same risk, delivered over HTTP to the sidecar and printed by it:

```
[sidecar] RECEIVED risk -> trigger=error_cascade score=0.8 detail=3 consecutive errors
```

**Current-status note.** The `0.8` above is the historical capture as emitted
on the build the run was made against; that build scored the cascade with a
fixed constant. The grading was later corrected (issue #538): the score now
scales in bands with how far the cascade has run past the threshold, so the
same first crossing — 3 consecutive errors against the default
`cascade_consecutive_threshold` of 3 — reports `score: 0.5` (severity
`warning`) today, escalating toward `1.0` as the cascade deepens. The trigger,
detail, and episode/step identifiers are otherwise unchanged.

### 2.2 Latency anomaly: real model slowness

Mode `error`, a ~23-step task (weather + sensor + flaky + summary). The free
model queued and generated slowly; the CUSUM detector flagged the shifts:

```
{"episode_id": "real-llm-webhook", "step_id": "16", "score": 0.6815652739838008,
 "trigger": "latency_anomaly", "detail": "latency 66458ms deviates from baseline (mean 23683ms)",
 "timestamp": 1786770715.656205}
{"episode_id": "real-llm-webhook", "step_id": "18", "score": 0.737865408429811,
 "trigger": "latency_anomaly", "detail": "latency 150926ms deviates from baseline (mean 15833ms)",
 "timestamp": 1786770715.760837}
```

**Current-status note.** The historical latency captures included model
generation time. The current `LatencyAnomalyDetector` samples only
`action_type == "tool_call"` events, and the LangChain adapter emits LLM/chat
generation as `action_type="message"`; those chat-generation signals would not
be reproduced as-is on current master. Current tool-call latency behavior is
covered by the offline fixtures and detector tests above.

### 2.3 The ~5-minute sustained run: 11 real risks over HTTP

A larger ~30-step task, time-budgeted to ~270s. The sidecar's `/risks` log
captured 11 risks from that historical run (the run was still mid-window when
the harness's own timeout stopped it):

```
[sidecar] RECEIVED risk -> trigger=latency_anomaly score=0.6626630662990819 detail=latency 34927ms deviates from baseline (mean 15535ms)
[sidecar] RECEIVED risk -> trigger=loop score=0.5 detail=action repeated 3x in last 12 steps
[sidecar] RECEIVED risk -> trigger=latency_anomaly score=0.7444878637970644 detail=latency 36685ms deviates from baseline (mean 15535ms)
[sidecar] RECEIVED risk -> trigger=latency_anomaly score=0.7601908574302869 detail=latency 21455ms deviates from baseline (mean 15535ms)
[sidecar] RECEIVED risk -> trigger=latency_anomaly score=0.9677445062486993 detail=latency 65644ms deviates from baseline (mean 15535ms)
[sidecar] RECEIVED risk -> trigger=latency_anomaly score=0.6226317405318742 detail=latency 65669ms deviates from baseline (mean 10173ms)
[sidecar] RECEIVED risk -> trigger=latency_anomaly score=0.9782387820981313 detail=latency 20256ms deviates from baseline (mean 15535ms)
[sidecar] RECEIVED risk -> trigger=latency_anomaly score=0.6024867272788929 detail=latency 20263ms deviates from baseline (mean 10173ms)
[sidecar] RECEIVED risk -> trigger=loop score=0.5 detail=action repeated 3x in last 12 steps
[sidecar] RECEIVED risk -> trigger=latency_anomaly score=1.0 detail=latency 24749ms deviates from baseline (mean 15535ms)
[sidecar] RECEIVED risk -> trigger=loop score=0.5 detail=action repeated 3x in last 12 steps
```

The original capture reported 8 latency risks and 3 loop risks over HTTP from
real model/tool behavior. Those counts describe the historical capture only;
they are not current expected output.

---

## 3. What changed since the original capture

The original validation predates several merged detector, adapter, security,
and platform fixes. Current behavior verified by code and tests on this tree:

- **Error cascades count tool-call errors by default.** Provider/LLM errors
  are excluded unless `cascade_count_non_tool_errors=True` (issue #16). The
  cascade score is banded (0.5 at first crossing, 0.8 at twice the threshold,
  1.0 at three times) and re-arms after the cascade clears.
- **Latency detection samples tool calls only.** Non-`tool_call` events
  (`message`, `plan_step`, chain spans) are ignored by
  `LatencyAnomalyDetector`; chain spans also carry no latency sample in the
  LangChain adapter (issue #10).
- **Repeated alerts are reduced, not eliminated.** `LoopDetector` emits once
  per repetition episode and re-arms after the loop clears;
  `ErrorCascadeDetector` emits once per escalation band and re-arms after the
  cascade clears. A sustained latency anomaly can still emit on consecutive
  steps (as the latency fixture shows), so wrap a sink in `DedupSink` with a
  cooldown when downstream notification volume matters (issue #4).
- **The sidecar surface is larger.** Current routes include `POST /events`
  (single or batched), `POST /hooks/claude-code`, `POST /episodes/end`,
  `POST /risks`, `POST /security/eval`, `GET /health`, `GET /risks`,
  `GET /metrics`, and `GET /directive`.
- **Pre-execution security is a second pipeline.** `snagline.authorize`,
  the `*_security` rule sets, `snagline.security_scoring`,
  `snagline.security_evaluation` / `snagline eval`, `snagline.security_policy` /
  `snagline validate-policy`, `snagline.security_audit`, and
  `snagline.adapters.mcp_gateway` evaluate proposed tool requests without
  executing them. They are separate from the fail-open runtime monitor.
- **Historical commit references are not re-verifiable here.** Early commit
  identifiers quoted in the original narrative (`070617b`, `4468dd5`,
  `ad914bd`) are not present in this checkout's history; they are not used as
  evidence in this refresh.

---

## 4. External-prerequisite runs (not verified in this refresh)

These commands are included so a reader with the prerequisites can reproduce
the live and framework paths. They require network access and/or optional
packages; they were not run on the verification host.

### 4.1 Framework demos with scripted models (no API key)

Prerequisite: install the optional LangChain extra and LangChain 1.x from
PyPI (network required):

```bash
pip install -e ".[langchain]" langchain
PYTHONPATH=src python examples/real_agent_executor_demo.py --mode loop
PYTHONPATH=src python examples/real_agent_executor_demo.py --mode error
PYTHONPATH=src python examples/real_agent_executor_demo.py --mode latency
PYTHONPATH=src python examples/real_agent_executor_demo.py --mode healthy
```

Expected from the example's contract: `loop`, `error_cascade`, and
`latency_anomaly` respectively, and silence for `healthy`. On the verification
host these sections were skipped by `tests/real_world_test.sh` because
`langchain` was not installed.

### 4.2 Live LLM run

Prerequisites: network access, a provider key (`OPENAI_API_KEY` or
`ANTHROPIC_API_KEY`; a free OpenRouter key works with an OpenAI-compatible
base URL), and `pip install -e ".[langchain]" langchain langchain-openai` (or
the Anthropic equivalent).

```bash
# Terminal 1: the sidecar (receives risks at POST /risks, detects at POST /events)
snagline serve --port 8787

# Terminal 2: real model -> real detectors -> WebhookSink -> sidecar
export OPENAI_API_KEY=<your-openrouter-key>
PYTHONPATH=src python examples/real_time_webhook_demo.py \
    --provider openai --base-url https://openrouter.ai/api/v1 \
    --model openai/gpt-oss-20b:free --mode error
```

The historical result was the sidecar printing a received `error_cascade` risk;
on current master the first crossing reports `score=0.5` (see §2.1). Inspect
received risks with `curl -s http://127.0.0.1:8787/risks`.

For a time-budgeted sustained window, pass a larger task and let the demo's
built-in ~270s budget and per-attempt timeout (Unix `SIGALRM`; Windows relies
on the outer deadline only) bound the run:

```bash
# Terminal 2
export OPENAI_API_KEY=<your-openrouter-key>
PYTHONPATH=src python examples/real_time_webhook_demo.py \
    --provider openai --base-url https://openrouter.ai/api/v1 \
    --model openai/gpt-oss-20b:free --recursion-limit 80 \
    --task "Work through this research task step by step using your tools: \
1) Call get_weather for Paris, London, Tokyo, New York, Sydney, Berlin, Cairo, \
Mumbai, Toronto, SaoPaulo, Rome, Lisbon, Oslo, Madrid, Dublin, Vienna, Prague, \
Warsaw, Athens, Helsinki, Stockholm, Copenhagen, Brussels, Zurich, Budapest, \
Bucharest, Sofia, Zagreb, Belgrade, Reykjavik. \
2) Call fetch_sensor with 1,2,3,4,5,6,7,8,9,10,11,12,13,14,15. \
3) Call flaky_api with https://this-host-does-not-exist.invalid exactly three times. \
4) Call get_weather for Tallinn, Riga, Vilnius, Luxembourg, Malta. \
5) Write a one-paragraph summary."
```

`tests/real_world_test.sh --with-api` also runs the live demo modes when a key
is present.

---

## 5. Inference and unverified claims

**Inference (not directly measured here):**

- The historical live-LLM capture plus the current offline fixtures/tests
  support the expectation that the loop, error-cascade, and latency detectors
  respond to the same failure shapes in current code. The live end-to-end run
  itself was not repeated, so current live-LLM behavior is inferred rather than
  freshly verified.
- The sidecar's production hardening (auth token, TLS/mTLS, body caps, bounded
  risk retention, request-origin checks) is implemented and covered by the
  suite, but no live deployment behind a reverse proxy was exercised here.

**Unverified on this checkout:**

- Any fresh live-LLM detection result, including the historical
  `openai/gpt-oss-20b:free` runs in §2.
- LangChain/LangGraph adapter integration tests and demos (optional extras not
  installed; the integration test skipped).
- Windows and macOS runtime behavior (only Linux was run locally; CI defines
  Linux Python 3.10–3.13 and Windows Python 3.12–3.13 legs in
  `.github/workflows/ci.yml`).
- External process bridges against a real OpenClaw or Hermes host; only the
  command/file/HTTP bridge mechanics were exercised by the smoke script.
- Optional extras not installed here: `ml`, `drift`, `continuum`, `otel`,
  `openai`, `anthropic`, `autogen`, `crewai`.
- A live CONTINUUM ledger end-to-end (the unit test is skip-guarded unless the
  real package is installed; CI has a dedicated continuum leg).

---

## 6. Known limitations (honest scope)

- **The runtime monitor is fail-open and observational.** It never blocks a
  tool and cannot detect a hung host with no events; see the README's Status
  and Limitations for the silence hole and `snagline watch --heartbeat`.
- **Latency detection needs warm-up and only samples tool calls.** The CUSUM
  baseline needs `cusum_min_samples` (default 5) events before alarming, and
  non-`tool_call` events are ignored. A calibrated `BaselineProfile` can seed
  tools it describes.
- **Alert repetition is bounded, not universally deduplicated.** Loop and
  error-cascade emit per escalation band and re-arm when cleared;
  `latency_anomaly` can still emit on consecutive steps. Use `DedupSink` for
  downstream cooldowns.
- **Security rule sets are heuristics, not a sandbox.** Prompt-injection,
  shell, path, secret, and DLP modules catch the shapes their rules describe; a
  phrasing no rule describes passes. A clean result means "no finding", not
  "safe". They do not execute or block anything by themselves; the policy
  decides, and its default is allow.
- **Security scoring is separate from failure scoring.** `security_scoring`
  produces an explainable 0–100 pre-execution score; it shares no state with
  `FailureRisk.score`. Do not compare the two numbers.
- **The audit log is tamper-evident, not tamper-proof.** Editing, reordering,
  or deleting entries inside the log breaks the SHA-256 chain and fails
  `verify()`. Cutting the newest entries off the end is only detectable when
  the sidecar manifest witness is kept next to the log; without it the log
  gives chain-only assurance. Credentials with no recognizable format or
  surrounding marker are persisted as written, so treat the log as sensitive.
- **The MCP gateway is a library, not a proxy.** `McpSecurityGateway` evaluates
  a normalized `tools/call` and returns allow/ask/deny; the host must enforce
  the verdict and actually invoke (or refuse) the tool. It does not sit in
  front of an MCP server by itself.
- **Offline evaluation covers one request, not a run.** `snagline eval` checks
  a single proposed request and exits 0/1/2 for allow/ask/deny. It does not
  replay a trajectory or infer agent intent.
- **The sidecar defaults to plain HTTP with no authentication.** It binds
  loopback by default and warns when no token or policy is configured; use
  `--auth-token`/`SNAGLINE_SERVE_AUTH_TOKEN`, TLS flags, or a reverse proxy
  when exposure extends beyond a trusted local process.
- **No automatic repair.** Detection and escalation only.
- **Full-suite result on this host had one environment-dependent failure.**
  The audit-log test that relies on `chmod 0444` cannot enforce write denial
  when pytest runs as root; it is pre-existing on a clean tree and unrelated to
  the documentation refresh.

---

## 7. File map

| Path | Role |
|---|---|
| `src/snagline/monitor.py` | `Monitor` (fail-open ingest + dispatch) |
| `src/snagline/detectors/loop.py` | repetition detection (plus opt-in cycle/stall/near-duplicate modes) |
| `src/snagline/detectors/error_cascade.py` | consecutive/density failure detection with banded scoring |
| `src/snagline/detectors/latency_anomaly.py` | CUSUM latency shift detection over tool calls |
| `src/snagline/adapters/raw.py` | raw loop `watch()` adapter |
| `src/snagline/adapters/langchain_adapter.py` | `SnaglineCallbackHandler` (optional extra) |
| `src/snagline/adapters/langgraph_adapter.py` | `watch_graph` pass-through iterator (optional extra) |
| `src/snagline/adapters/claude_code.py` | Claude Code hook mapping and `HookTracker` |
| `src/snagline/adapters/mcp_gateway.py` | MCP tool-call normalization + security evaluation |
| `src/snagline/sinks/webhook.py` | `WebhookSink` (stdlib POST) |
| `src/snagline/sinks/dedup.py` | `DedupSink` cooldown wrapper |
| `src/snagline/server/http_server.py` | sidecar HTTP endpoints (`/events`, `/hooks/claude-code`, `/episodes/end`, `/risks`, `/security/eval`, `/health`, `/metrics`, `/directive`) |
| `src/snagline/security_evaluation.py` | `evaluate_request` shared by `snagline eval` and `POST /security/eval` |
| `src/snagline/security_policy.py` | policy schema validation and compilation |
| `src/snagline/security_scoring.py` | explainable 0–100 pre-execution score |
| `src/snagline/security_audit.py` | hash-chained audit log with manifest witness |
| `examples/real_time_webhook_demo.py` | live-LLM -> detectors -> `WebhookSink` -> sidecar demo |
| `examples/real_time_llm_demo.py` | live-LLM adapter -> console demo |
| `examples/real_agent_executor_demo.py` | `create_agent` with scripted model (no key; needs LangChain extra) |
| `examples/raw_loop_example.py` | offline raw-adapter faulty/healthy demo |
| `examples/mcp_gateway_example.py` | offline MCP gateway policy + audit example |
| `benchmarks/detection_accuracy.py` | fixture-based accuracy / healthy-control gate |
| `benchmarks/overhead_benchmark.py` | per-step overhead benchmark |
| `tests/real_world_test.sh` | offline smoke script for examples, bridges, and sidecar |
| `tests/` | unit/integration suites, including adapters, security, sidecar, and fixtures |

Related documents:

- [README](../README.md) — quickstart, configuration, Status and Limitations
- [DETECTOR_GUIDE.md](DETECTOR_GUIDE.md) — detector contract and opt-in modes
- [ADAPTER_GUIDE.md](ADAPTER_GUIDE.md) — writing adapters
- [FRAMEWORK_BRIDGES.md](FRAMEWORK_BRIDGES.md) — HTTP/command/file bridges
- [SECURITY_EVALUATION.md](SECURITY_EVALUATION.md) — `snagline eval` and `POST /security/eval`
- [MCP_GATEWAY.md](MCP_GATEWAY.md) — MCP gateway usage and host enforcement contract
- [THREAT_MODEL.md](THREAT_MODEL.md) — security trust boundaries and non-goals
- [SECURITY_AUDIT.md](SECURITY_AUDIT.md) — audit log chain, manifest witness, redaction limits
- [SECURITY_SCORING.md](SECURITY_SCORING.md) — pre-execution scoring factors and thresholds
- [CONTRIBUTING.md](../CONTRIBUTING.md) — setup and CI-equivalent gates

---
*Licensed under the Apache License, Version 2.0. Contributions are welcome.*
