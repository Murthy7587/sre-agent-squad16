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
