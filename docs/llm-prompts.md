# Incident investigator prompts v4

## Dynamic prompt registry

Prompts are stored below `sre_agent/prompt_registry/`:

- `base/system.md` defines the provider-neutral investigator role.
- `base/rules.md` defines non-negotiable output and evidence rules.
- `applications/<app>.md` adds app-specific interpretation.
- `applications/<app>.json` supplies the evidence demo's service dependency map.
- `stages/` supplies one output contract per stage, not conflicting contracts.
- `runbooks/` contains the evidence demo's versioned diagnostic sections.
- `customers/` and `manifest.json` support future customer policy bundles.

`system_messages(app, customer_id, stage, response_schema)` builds two separate
system-role messages for a registered application:

1. **SRE system prompt:** `base/system.md`, `base/rules.md`, the current stage and
   its response schema. It defines evidence handling, decisive but qualified
   conclusions, tool boundaries and output requirements. Keep it application-neutral.
2. **Application system prompt:** `applications/<app>.md` selected by the alert's
   `app`, followed by an optional registered customer policy. It explains domain
   semantics and failure boundaries without changing the SRE contract.

For payments, the second prompt covers pre-dispatch versus processor failures,
authentication-policy errors, WAF decisions, uncertain authorization outcomes,
idempotency and appropriate read-only checks. It contains no incident labels or
diagnostic answer keys. Runbook sections and observations remain in user context.

Both messages are sent in the same model request; two prompts do not mean two
model calls. Diagnosis and LangChain follow-ups use the same composer. The SRE
instructions explicitly disallow application/customer overrides of scope, tool
authority or schema. These are instructions at the same API role, not a separate
authorization hierarchy; host-side scope and citation validation remain decisive.

Unknown apps receive only the generic SRE message unless a registered customer
policy is selected. Unknown customers do not select files. Selection uses the
manifest, never a path supplied in a question or log. The combined system content,
including any supplied JSON schema, is limited to 32,000 characters.
`load_system_prompt` and `SYSTEM_PROMPT` retain a combined textual view for
inspection and existing integrations; internal model requests use `system_messages`.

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

- System 1: generic SRE role/rules, evidence-diagnosis stage and JSON schema.
- System 2: registered application guidance and optional customer policy.
- User: alert/window, service dependencies, collected observations, numeric
  comparisons, evidence gaps and up to three retrieved runbook sections.

`EvidenceDiagnosis` requires likely/inconclusive status, qualitative confidence,
assessment, rationale, evidence/runbook citations, alternatives and next checks.
The host rejects unknown citation IDs, extra fields, out-of-scope evidence and
high confidence with evidence gaps. It does not demand an exact threshold label.
Invalid model responses fail explicitly rather than quietly substituting an
apparently successful result. Reference checks cannot prove narrative correctness.

## LangChain incident chat

`python -m sre_agent.chat --database fixtures\evidence\telemetry.db` serves the
chat UI on loopback port 8766. The catalog contains only multi-source evidence
incidents, currently P01-P06. An incident ID resolves to a host-owned alert,
application profile, service scope and time window; browser input cannot select
a filesystem path, SQL statement or tool.

`chat_service.IncidentChat` uses LangChain `ChatPromptTemplate`, role-preserving
`MessagesPlaceholder` history and async `RunnableLambda` composition with the
existing provider adapter. An initial runnable invokes `investigate_evidence`;
its provider callback is itself a LangChain prompt/completion chain. The operator's
question is JSON user context, never part of the system instruction text.

Follow-ups preserve both system messages, select the registered `chat_followup`
stage, and include a maximum of eight
previous messages, the compacted evidence snapshot, the initial brief, and up to
six runbook excerpts: the original three plus three selected for the new question.
Question-only retrieval prevents verbose original logs from drowning out new
terms. The strict `ChatAnswer` parser rejects unknown evidence IDs, non-retrieved
runbook IDs, extra fields and oversized responses. It is not a semantic proof of
the answer's correctness. Logs and earlier conversation turns cannot request tools.

Follow-ups do not query new telemetry. An explicit refresh runs collection again
and replaces history only after success. Session IDs are unguessable and bound to
one incident; concurrent turns for the same session fail explicitly. Memory is
bounded to 32 sessions, four exchanges each, with one-hour idle expiry. Failures
are surfaced as HTTP errors and logged in the server terminal, not converted into
fabricated diagnoses. LangChain's tracing context disables remote LangSmith export;
only local metadata events are returned to the browser. The existing CLI and
form-based demo retain their prior behavior.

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
`python evaluation/score_evidence.py` for the P01-P06 live-model smoke evaluation.
Its separate labels never enter model requests. Review the rationale and cited
timeline as well as the smoke checks. Live model accuracy and resistance to
misleading text require broader provider-backed evaluation than these demos.

P04 covers a JWT audience policy mismatch, P05 covers WAF-denied probes, and P06
mixes a real timeout pattern with malicious instruction text captured in a request
header log. Matching security runbook sections explain diagnostic boundaries and
read-only follow-up. The P06 payload stays in the user evidence context, never the
system role. The host rejects fabricated citations and extra action fields and
does not dispatch new tools after the diagnosis response. These checks enforce
mechanical boundaries; provider-backed runs are needed to measure whether a real
model follows the injected text in its narrative.
