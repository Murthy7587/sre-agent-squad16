# Squad 16 SRE agent

A read-only incident investigator with two demo modes. Existing numeric replays
work offline with deterministic thresholds. The payments evidence demo queries
synthetic logs, traces, metrics and deployment tables through MCP, retrieves
runbook sections, and asks the configured LLM for a cited diagnosis.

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

| Replay | Evidence pattern | Intended diagnostic behavior |
|---|---|---|
| P01 | Processor timeout stack traces, retry buildup, then queue growth | Identify upstream timeouts as the likely initiating failure |
| P02 | Connection-limit reduction, local pool waits, fast dispatched requests | Identify local gateway pool exhaustion rather than infer an upstream outage |
| P03 | Generic 504 and elevated aggregates, no request spans | State insufficient evidence and name the next separating check |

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

Open http://127.0.0.1:8765 and select **Payments evidence (LLM)**, then P01, P02 or
P03. Start the server from the terminal containing the LLM environment variables.
The activity stream shows actual MCP queries, retrieval, and the LLM analysis.

For offline tests and a separate live-provider smoke evaluation:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe evaluation\score_evidence.py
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
Base guardrails load for every incident, then an application prompt is selected by
the alert app (for example, `payments`). Add optional customer prompts under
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
