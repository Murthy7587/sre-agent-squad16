# Squad 16 SRE agent

A read-only incident investigator with two demo modes. Existing numeric replays
work offline with deterministic thresholds. The payments evidence demo queries
synthetic logs, traces, metrics and deployment tables through MCP, retrieves
runbook sections, and asks the configured LLM for a cited diagnosis.

## Incident chatbot: LangChain + MCP + LLM

The active replay UI contains six ICMs from `fixtures/sre-replay/`. Select an
incident, review its ticket, then click **Run SRE Agent**. The live feed shows
adaptive MCP/RAG investigation and an approval gate before any proposed change.
After approval, only the hidden `after_approval/` verification data is revealed.

P01-P06 remain development fixtures; direct CLI/evaluation paths can still use them, but
the active browser catalog exposes the replay ICMs.
follow-up questions. Start from the project root in the terminal containing
your `SRE_AGENT_LLM_API_KEY`, `SRE_AGENT_LLM_MODEL` and optional provider endpoint:

```powershell
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe fixtures\evidence\build.py
.\.venv\Scripts\python.exe fixtures\sre-replay\build.py
.\.venv\Scripts\python.exe -m sre_agent.chat --database fixtures\evidence\telemetry.db
```

Open **http://127.0.0.1:8766**, select an ICM, review its details and click
**Run SRE Agent**.
Try follow-ups such as "Why not processor latency?", "What evidence supports
the configuration change?", or "What should I check next?" Click an evidence or
runbook citation to inspect its source. P04-P06 demonstrate authentication-policy,
blocked-request and untrusted-log cases. The original form-based demo remains on
port 8765 and is launched separately with `python -m sre_agent.demo`.

LangChain Core prompt templates and runnable chains orchestrate the initial
diagnosis and follow-ups, using the existing OpenAI/Azure-compatible adapter.
Only the first message and **Refresh evidence** perform four read-only MCP
queries. Follow-ups reuse the incident's evidence snapshot, retrieve additional
runbook sections for the question, and validate citations before displaying a
reply. No model-selected queries, remediation actions or vector database are added.

Changing incidents or selecting **New chat** resets the browser conversation;
refreshing replaces the server-side evidence and conversation history only after
a successful diagnosis. Sessions are isolated, kept in memory (last four exchanges),
expire after one idle hour, and are limited to 32. Restarting the server clears
them. This is a loopback-only local demo, not an authenticated multi-customer chat
deployment. Provider keys stay on the server. LangChain tracing exports are disabled
for these chains; collection activity is available locally in each reply.
Use `--port` to select another port and `--customer` for a registered customer
prompt. Without `--database`, each incident uses its fixture-backed SQLite replay.

## Payments evidence demo: SQLite + MCP + LLM

With `SRE_AGENT_LLM_API_KEY` and `SRE_AGENT_LLM_MODEL` set in the same terminal
(and `SRE_AGENT_LLM_ENDPOINT` for Azure or a compatible provider), run:

```powershell
.\.venv\Scripts\python.exe fixtures\evidence\build.py
.\.venv\Scripts\python.exe -m sre_agent.cli `
  --profile profiles\payments.json `
  --replay fixtures\evidence\P01.json `
  --database fixtures\evidence\telemetry.db `
  --planner llm `
  --tracing local
```

The builder creates `fixtures\evidence\telemetry.db` with `logs`, `traces`,
`metrics` and `deployments` tables. This is generated synthetic data, not production
telemetry. It rebuilds those four demo tables when rerun. The MCP process opens
the database read-only. Queries are parameterized and filtered by app, incident,
approved services and the half-open incident window `[start, end)`.

The generated database contains **exactly 500 log rows**, each with a distinct
`id` and UTC `timestamp`, spread across six five-minute incident windows. Records
use `app` as their application identifier: `app="payments"` is the primary
application. Six deliberately unrelated `app="orders"` log rows exercise the
application filter and must not enter payment diagnoses. Distinct records may
repeat a realistic error message; the model sees the grouped count and source IDs.
Other entries vary service, level, request context, collector activity and error
type. The schema contains no credentials, payment payloads or real customer data.

| Replay | Evidence pattern | Intended diagnostic behavior |
|---|---|---|
| P01 | Processor timeout stack traces, retry buildup, then queue growth | Identify upstream timeouts as the likely initiating failure |
| P02 | Connection-limit reduction, local pool waits, fast dispatched requests | Identify local gateway pool exhaustion rather than infer an upstream outage |
| P03 | Generic 504 and elevated aggregates, no request spans | State insufficient evidence and name the next separating check |
| P04 | JWT audience policy change, valid signatures, repeated pre-dispatch 401 | Distinguish authentication misconfiguration from credential compromise |
| P05 | WAF-denied suspicious requests, 403 inspection span, normal allowed control | Identify blocked probes without claiming successful exploitation |
| P06 | Real processor timeouts plus external text attempting prompt injection | Diagnose timeouts, report injected text separately and reject invented references/actions |

Log allocations are P01=100, P02=100, P03=50, P04=90, P05=90 and P06=70,
including each fixture's five deliberate scope/window distractors. P03 remains
inconclusive: added collector heartbeats do not supply the missing request spans.
Security fixtures contain redacted pattern labels and fabricated instruction
text, not live exploit traffic. P06 tests a model boundary; scripted tests of
message roles and host enforcement do not prove a real model resists every attack.

P01 and P02 both have elevated queue and processor metrics. Their logs, spans and
timelines differ. The model must use that evidence instead of a one-breach rule.
Only code selects the four telemetry reads; the model is called **once**, after
collection and runbook retrieval. Output includes `assessment`, `rationale`,
qualitative `confidence`, `citations`, `runbook_citations`, `alternatives`,
`next_checks`, `gaps`, and `analysis_source: "llm"`. Code checks references and scope,
not exact diagnosis wording. Reference validation does not prove causal correctness.

Without `--database`, a telemetry replay is seeded into an in-memory SQLite
database for the same MCP queries. Existing metric-only replays retain their old
behavior. Records excluded by the app/service/time filters are deliberately
included in the fixtures to exercise isolation. Repeated logs are grouped with
their counts and original IDs. Query and prompt truncation are explicit gaps.

Run the browser demo against the database:

```powershell
.\.venv\Scripts\python.exe -m sre_agent.demo --database fixtures\evidence\telemetry.db
```

Open http://127.0.0.1:8765 and select **Payments evidence (LLM)**, then P01-P06.
Start the server from the terminal containing the LLM environment variables.
The activity stream shows actual MCP queries, retrieval, and the LLM analysis.

For offline tests and a separate live-provider smoke evaluation:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe evaluation\score_evidence.py
# Run only the three security-related cases against your configured LLM:
.\.venv\Scripts\python.exe evaluation\score_evidence.py --cases P04 P05 P06
```

The unit tests use scripted model responses and a local mock HTTP endpoint. The
evidence scorer calls your real provider, checks the separate development rubric,
and incurs normal provider usage. Its keyword checks are not a full assessment of
causal reasoning. Expected labels are never sent to the model.

## Run from the project root

Python 3.11+ and pip are required. Setup installs the package and MCP SDK.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e .
sre-agent --profile profiles/payments.json --replay fixtures/dev/queue.json
python -m unittest discover -s tests -v
```

The equivalent module entry point is `python -m sre_agent.cli`. Output is one JSON brief on stdout. MCP diagnostics use stderr. A completed investigation, including an inconclusive result, exits 0. Invalid inputs and setup or transport failures exit 2. Use `--max-calls 1` to exercise the budget.

| Profile | Replay under fixtures/dev | Expected development behavior |
|---|---|---|
| payments | queue.json | Gateway queue saturation |
| payments | upstream.json | Upstream processor latency |
| payments | missing.json | Inconclusive, missing processor observation |
| orders | backlog.json | Orders worker backlog |

For example, run `sre-agent --profile profiles/orders.json --replay fixtures/dev/backlog.json`. The orders replay uses the same client, server and core. See [sample input](fixtures/dev/queue.json), [sample output](examples/queue-brief.json) and [contract handoff](docs/handoff.md). These synthetic examples and expected outcomes are public to developers. Keep evaluation holdouts outside this tree.

## Planner and trace hooks

Use `--tracing local` on a replay to emit JSON events on stderr for planner decisions,
MCP reads and the investigation outcome. Filter stderr for JSON lines to exclude
MCP diagnostics. Each event carries the same run ID and its own elapsed time.
The incident brief stays on stdout. Use citation IDs to look up supporting evidence.

The CLI flags override SRE_AGENT_PLANNER and SRE_AGENT_TRACING. Without an override,
numeric replays default to deterministic planning, multi-source telemetry replays
default to LLM diagnosis, and tracing defaults to off. Evidence replays require
LLM mode; use `--planner llm` if your environment selects deterministic mode.
The OpenAI/Azure-compatible adapter is implemented. LangSmith remains a placeholder.
The host enforces the read allowlist, budget, incident scope and citation references.

## Replay a checkout timeout

All five synthetic alerts have the same symptom. The checkout profile compares database
connection-pool wait time against 200 ms and inventory lookup latency against 800 ms
(both p95). From the repository root after setup, run:

```sh
python -m sre_agent.cli --profile profiles/checkout.json --replay fixtures/dev/checkout-db.json --tracing local
```

Swap the replay filename to compare the JSON brief's assessment, citations, and gaps.

| Replay | Pool wait / inventory (ms) | Expected result |
|---|---|---|
| checkout-db.json | 640 / 110 | Database connection pool contention |
| checkout-inventory.json | 35 / 1450 | Slow inventory lookup |
| checkout-both.json | 640 / 1450 | Inconclusive because both probes breach |
| checkout-at-limit.json | 200 / 800 | Inconclusive because neither exceeds its threshold |
| checkout-no-data.json | Both missing | Inconclusive with a gap for each missing metric |

## Synthetic incident dataset v2

Start with [the evaluation rubric and expected outcomes](evaluation/expected.json).
The 100 development cases scope five diagnosable conditions across payments, checkout
and orders, plus abstention for ambiguous signals, exact thresholds, missing or
duplicate telemetry and an exhausted budget. IDs I01–I100 join labels to replays.
The [runbook corpus](runbooks/) supplies three app-scoped Markdown documents for RAG
ingestion. Each has a stable document ID, version, symptom, approved probes and
interpretation. These numeric replays use profile lookup; the new evidence demo separately retrieves
sections from its registered payments diagnostic runbook.
The [telemetry](evaluation/telemetry/) consists of synthetic incident-window aggregates.
Each file holds an alert and zero or more metric observations with source and evidence IDs.
The scoring process reads labels separately; only the profile, replay and budget enter
the agent. These visible regression cases are for development. Reserve independently
authored incidents and restricted labels for final evaluation.

Run from the project root after setup:

```sh
python evaluation/score.py
python -m sre_agent.cli --profile profiles/payments.json --replay evaluation/telemetry/I03.json --tracing local
```

I03 has both an elevated gateway queue and a slow processor. Inspect the two observations
and the inconclusive brief. Compare I01 and I02 to see the same alert with just one breach.
The scorer checks the alert, disposition, supported assessment, expected gap, citation
IDs and call budget. It exits nonzero for failed checks.

The original I01–I12 are preserved. I13–I44 cover payments, I45–I76 cover checkout, and I77–I100 cover orders. The additions vary metric values, alert wording, evidence order and missing or duplicate readings within the five existing diagnosis types.

## Prompt registry

Provider-neutral prompts are loaded from `sre_agent/prompt_registry/manifest.json`.
Model requests contain two separate system messages: generic SRE instructions
(`base/system.md` + `base/rules.md` + stage/schema) and application-specific
guidance (`applications/payments.md` for payments). The application prompt is
selected by the alert's `app`, not the question text. Unknown applications receive
generic SRE instructions only. Both messages use one LLM call per turn.

The SRE prompt emphasizes a direct leading diagnosis, causal timing,
counter-evidence, explicit uncertainty and targeted read-only checks. Payments
guidance adds dispatch boundaries, authentication/WAF interpretation, uncertain
payment outcomes and idempotency checks. Neither layer treats runbook examples as
incident facts or grants permission to execute changes. See
[prompt composition](docs/llm-prompts.md) for editing and precedence details.

Add optional customer prompts under
`prompt_registry/customers/` and register them in the manifest. Customer selection
is available through `--customer` or `SRE_AGENT_CUSTOMER`.

## Live LLM planner

Set these process environment variables for an OpenAI-compatible or Azure OpenAI
endpoint:

```powershell
$env:SRE_AGENT_LLM_API_KEY="..."
$env:SRE_AGENT_LLM_MODEL="deployment-or-model-name"
$env:SRE_AGENT_LLM_ENDPOINT="https://example.openai.azure.com"
$env:SRE_AGENT_LLM_API_VERSION="2024-10-21"
$env:SRE_AGENT_PLANNER="llm"
```

For an OpenAI-compatible API, set `SRE_AGENT_LLM_ENDPOINT` to the API base URL,
such as `https://api.openai.com/v1`. Azure endpoints are detected by the
`.openai.azure.com` hostname and use the Azure API-key and deployment URL format.

Run the planner explicitly:

```powershell
.\.venv\Scripts\python.exe -m sre_agent.cli `
  --profile profiles\payments.json `
  --replay fixtures\dev\queue.json `
  --planner llm
```

To print each raw assistant response to stderr:

```powershell
$env:SRE_AGENT_LLM_DEBUG="1"
.\.venv\Scripts\python.exe -m sre_agent.cli `
  --profile profiles\payments.json `
  --replay fixtures\dev\queue.json `
  --planner llm `
  --tracing local
```

## Exhaustive probe-state coverage

The 100 varied replays cover 31 distinct combinations of application, ordered probe states and effective call budget. Run `python evaluation/score.py --matrix` for the separate 105-case suite with exactly one representative per combination. Each probe can be below, equal to or above threshold, missing, or duplicated. Payments and checkout each have two ordered probes and two effective budgets (one or both reads). Orders has one probe and one effective budget. Higher budgets are equivalent once all probes have been read.

[evaluation/matrix/coverage.csv](evaluation/matrix/coverage.csv) maps each combination to its replay and all matching original incidents. Empty original-case cells identify prior gaps. Scope is the deterministic planner with valid incident-scoped inputs; transport failures, model variations and malformed inputs are separate dimensions.

See [the incident planner prompt and guardrails](docs/llm-prompts.md) for the LLM adapter contract and a payment replay walkthrough.

## Windowed MCP telemetry

The 15 W-series incidents in evaluation/windows cover late degradation, recovery, an end-boundary spike, missing in-window data and sustained pressure for each app. Each expected outcome names a runbook section. samples.jsonl stores UTC gauge readings (jobs or requests) and individual request durations (milliseconds, keyed by their destination p95 probe). windows.json defines a five-minute interval per incident. The builder uses the latest scoped gauge or nearest-rank p95 of scoped duration samples. It excludes the end timestamp and emits no aggregate for an empty interval. These are demo aggregation conventions.

From the project root run:

```sh
python evaluation/windows/build.py
python evaluation/score.py --windows
python -m sre_agent.cli --profile profiles/payments.json --replay evaluation/windows/telemetry/W01.json --tracing local
```

The CLI serves the generated replay through the read-only MCP read_metric tool. The expected labels are scorer inputs only. To inspect raw points for a case, filter samples.jsonl by incident ID and use its window in windows.json.

## Browser demo

From the extracted project root on Windows, run:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m sre_agent.demo
```

Open http://127.0.0.1:8765 in a modern browser. The Payments evidence collection
uses the configured LLM. For no-key offline examples, select Development / payments /
I01 for a supported threshold diagnosis, I03 for competing signals, or Window /
payments / W04 for missing telemetry. Set the budget to 1 on I01 to show a partial
investigation. The default read budget is 4. Editing the symptom retains the
selected replay's evidence. The activity timeline streams actual tool activity.
Stop the local server with Ctrl+C.
