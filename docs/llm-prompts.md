# Incident investigator prompts v3

## Dynamic prompt registry

Prompts are stored below `sre_agent/prompt_registry/`:

- `base/system.md` defines the provider-neutral investigator role.
- `base/rules.md` defines non-negotiable output and evidence rules.
- `applications/<app>.md` adds app-specific interpretation.
- `applications/<app>.json` supplies the evidence demo's service dependency map.
- `stages/` supplies one output contract per stage, not conflicting contracts.
- `runbooks/` contains the evidence demo's versioned diagnostic sections.
- `customers/` and `manifest.json` support future customer policy bundles.

`load_system_prompt(app, customer_id)` combines the base files, the registered
application prompt, and an allowlisted customer prompt. Unknown apps fall back
to the base prompt. Unknown customers do not select customer files or arbitrary
paths.

## Multi-source evidence diagnosis

Replays with a `telemetry` array use `investigation.investigate_evidence`.
Code calls `read_logs`, `read_traces`, `read_metrics` and `read_deployments` through
MCP. Each tool queries the corresponding SQLite table with parameterized app,
incident, service and time filters. Pass `--database` for persistent demo tables;
otherwise MCP seeds an in-memory SQLite database from the replay.

The host groups identical log messages while preserving counts, first/last times,
stack traces, trace IDs and underlying evidence IDs. It sends at most 50,000
serialized observation characters; omitted or query-truncated records become
explicit gaps. The original source rows sent to the model remain in the brief.
The local retriever ranks app-registered Markdown sections by term overlap and
prioritizes evidence-gap guidance when necessary. It is lexical retrieval, not a
vector database or embedding service.

The single LLM request has these roles:

- System: shared role/rules, application/customer guidance and evidence-diagnosis
  output instructions.
- User: alert/window, service dependencies, collected observations, numeric
  comparisons, evidence gaps and up to three retrieved runbook sections.

`EvidenceDiagnosis` requires likely/inconclusive status, qualitative confidence,
assessment, rationale, evidence/runbook citations, alternatives and next checks.
The host rejects unknown citation IDs, extra fields, out-of-scope evidence and
high confidence with evidence gaps. It does not demand an exact threshold label.
Invalid model responses fail explicitly rather than quietly substituting an
apparently successful result. Reference checks cannot prove narrative correctness.

## LangChain incident chat
## Legacy numeric replay turns

For metric-only replays, when `--planner llm` is selected, the model receives:

1. A probe-selection request. The model returns one exact remaining metric or
   `{"action":"stop"}`.
2. A diagnosis request after evidence collection. The model returns an
   assessment and rationale from the observations and evidence gaps.

The host remains authoritative. It calculates threshold breaches, validates
citations and incident scope, and compares the model's proposed assessment
against the host-supported conclusion. An invalid or conflicting diagnosis
returns an inconclusive brief with an evidence gap.

The message builders and legacy response schema live in `sre_agent/prompts.py`;
prompt text is loaded from the registry. The provider adapter passes messages to its
chat API with their roles intact and returns the raw assistant text. Inject that
async callback into `LLMPlanner(complete)`. Optional runbook excerpts must be
selected for the current app and incident. Use only synthetic data for this version.
Metric-only replays default to deterministic planning when no environment or CLI
override is present. Telemetry replays require LLM diagnosis.

## Example investigation

For payments I01, the first request includes HTTP 504, the two remaining profile
probes and an empty observation list. One valid response is
`{"action":"read_metric","metric":"gateway_queue_depth"}`.
After that read, the next request includes the observed queue depth and offers
processor latency. The model can request that comparison with
`{"action":"read_metric","metric":"processor_p95_ms"}`.
The core produces the cited assessment. For I03, both probes breach, so the
same sequence ends with an inconclusive brief. For I04 a missing observation
produces a named evidence gap. Never include expected.json or future replay
observations in a model request.

## Enforcement and verification

The action parser rejects unknown actions, unavailable metrics, extra fields
and malformed responses. An invalid reply aborts the turn before tool dispatch.
An explicit stop during an unfinished investigation yields an inconclusive brief.
The host controls the incident, budget, reads and final citations. Send prompts
without provider-side tools or autonomous execution. Alert text and runbook text
belong solely in the JSON context. Evidence source text is omitted.
`evaluation/score.py` scores the deterministic planner. Run
`python -m unittest discover -s tests -v` to also exercise the prompt adapter
with scripted replies, including the SQLite/MCP/HTTP adapter path. Run
`python evaluation/score_evidence.py` for the P01-P03 live-model smoke evaluation.
Its separate labels never enter model requests. Review the rationale and cited
timeline as well as the smoke checks. Live model accuracy and resistance to
misleading text require broader provider-backed evaluation than these demos.
