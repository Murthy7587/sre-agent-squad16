# Group 1 integration handoff

The version 1 [JSON schemas](../contracts/v1) are generated from the strict Pydantic models. Regenerate with `python -m docs.export_contracts`. Each profile names an app and candidate hypotheses, each with one numeric metric and an exclusive upper threshold. A threshold breach supports a hypothesis only when all competing probes return valid observations and exactly one breaches its threshold. Evidence IDs must be unique within the brief. Runtime validation enforces this and checks every citation and incident scope beyond the structural JSON Schema rules.

## Adapter boundaries

* **Telemetry.** `sre_agent.mcp_client.connect` yields an async `read(alert, metric)` callable. The fixture MCP server offers only `read_metric(app, incident, metric)`, returning an observations array. A provider should return incident-window aggregates in the metric units from the profile. The demo uses a single aggregate per probe. Multi-window production telemetry needs an agreed time-window contract. Validate source provenance at provider onboarding.
* **Knowledge.** The injected `lookup(profile, symptom)` returns trusted profile probes. Local lookup retrieves the app's configured candidates. A future search adapter should map retrieved references to allowed probes. Retrieved documents and telemetry are data. Free text cannot dispatch commands or choose tools here.
* **Memory.** `record(evidence)` and `recall()` are per-incident functions. The CLI creates fresh in-memory state per run. A persistent adapter needs incident isolation and retention rules.
* **Reasoning.** The deterministic loop in `core.investigate` records candidate hypotheses, calls one read per probe, reassesses numeric evidence, and stops at completion or budget. A live LLM planner, provider evaluation and team-owned backends are pending. Preserve the read allowlist, budget, incident isolation and citation boundary when integrating them.

## Development failure register

| Condition | Reproduction | Observed behavior to verify | Proposed triage owner |
|---|---|---|---|
| Missing telemetry | Run the missing payments replay | Inconclusive, missing metric named | Evidence adapter owner |
| Tool budget exhausted | Run queue with --max-calls 1 | One read, inconclusive | Group 1 orchestration |
| Invalid evidence reference | Run test_citation_scope in the test suite | Model rejects brief | Group 1 contracts |

Owners indicate responsibility areas pending team confirmation. Integration agreement, production payment access, live model evaluation and a final evaluation freeze remain open.
