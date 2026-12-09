# Squad 16 SRE agent

A read-only, no-key incident investigator. The CLI loads a trusted app profile, reads a synthetic alert, retrieves candidate probes from a local runbook lookup, and queries a separate MCP process for observations. The deterministic planner checks each competing hypothesis before returning a cited brief. The same HTTP 504 can yield different assessments.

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

The CLI flags override SRE_AGENT_PLANNER and SRE_AGENT_TRACING. Defaults are
deterministic and off. See .env.example for environment names. The llm planner
and langsmith trace mode are reserved integration points and exit with an explicit
placeholder error when selected. Neither connects to a provider. Implement
LLMPlanner.choose in sre_agent/planner.py and LangSmithSink in sre_agent/tracing.py.
Once implemented, the sink should accept event dictionaries as a callable.
The core enforces the probe allowlist, budget, evidence scope and conclusion rules.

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
