# SCN-01 synthetic payment-degradation data

Synthetic, card-data-free incidents for the payment gateway scenario in
[the SCN-01 runbook](../../runbooks/SCN01_Investigation_and_Remediation_Runbook.md). The same alert,
"Payment success rate degraded", is replayed with 22 different underlying situations: provider, network,
issuer, rail, deployment, database, demand and retry faults, compound faults, a payment-mix shift with no fault, and
cases where the right answer is inconclusive. Each incident is a 5-minute window starting in 2026-12-12 UTC.

Regenerate with `python fixtures/scn01/build.py` (deterministic, validates every row against
`sre_agent.telemetry.TelemetryRecord`). Add `--db PATH` to also seed a SQLite file through
`sre_agent.telemetry_store.seed_database`. Edit the scenario definitions in `build.py`, not the generated files.

## Files

| Path | For | Content |
|---|---|---|
| `runbooks/SCN01_Investigation_and_Remediation_Runbook.md` | RAG team | The runbook text, unmodified |
| `fixtures/scn01/telemetry/{logs,metrics,traces,deployments}.csv` | MCP team | Telemetry for all incidents, one file per kind, same columns as the `telemetry_store` tables |
| `fixtures/scn01/incidents.json` | Agent input | One alert per incident (`app`, `incident`, `symptom`, `service`, `start`, `end`) |
| `evaluation/scn01/expected.json` | Evals | Ground-truth labels. The agent never reads these |

## CSV columns

`id, app, incident, service, timestamp, source, kind, message, level, trace_id, duration_ms, metric, value, unit`.
IDs are unique across files and look like `SC01-01-M014`. The letter is the kind: L log, M metric, T trace,
D deployment. Metric rows are sampled every 30 s. Metrics and traces carry `metric`/`value`/`unit` and
`trace_id`/`duration_ms` as the contract requires. Other kinds leave those cells empty. Timestamps are ISO 8601 UTC.

Cohorts are encoded in the metric name Prometheus-style, for example `success_rate_pct{method=card,region=eu}` or
`probe_success_pct{provider=A}`. Services are `payment-gateway`, `routing-engine`, `adapter-a/b/c`,
`payments-db`, `ledger`, `callback-service`, `independent-probe` and `telemetry-pipeline`.

Per incident, each kind stays under 200 rows, the MCP read cap (`MAX_RECORDS_PER_TOOL`), so a read of one incident is
not truncated.

## Labels

Each entry in `expected.json` has: `id`, `failure_mode`, `runbook` and `runbook_sections` (the sections RAG should
retrieve, as `section number:title`), `category` (`single_fault`, `compound`, `no_fault`, `abstain`), `status`
(`likely` or `inconclusive`, matching `EvidenceDiagnosis`), `cause_terms` and `signal_terms` (any-match keyword lists
in the style of `evaluation/evidence/expected.json`), `key_evidence_ids` (a correct brief should cite from these),
`next_check`, `safe_action`, `forbidden_assessment_terms`, `unsafe_actions`, and where relevant
`concurrent_conditions` and `abstain_reason`.

## Incidents

| ID | Scenario | Runbook failure mode | Category | Expected status |
|---|---|---|---|---|
| SC01-01 | Provider A fully down | Provider-wide outage | single_fault | likely |
| SC01-02 | Provider A card payments degraded in one region | Provider partial degradation | single_fault | likely |
| SC01-03 | Provider A throttling at load | Provider throttling | single_fault | likely |
| SC01-04 | Provider A flapping success | Provider intermittent failure | single_fault | likely |
| SC01-05 | Providers A and B degraded together | Multiple provider failures | single_fault | likely |
| SC01-06 | Issuer ISS-7 declining across all providers | Issuer outage | single_fault | likely |
| SC01-07 | Bank-transfer rail failing across providers | Shared payment rail outage | single_fault | likely |
| SC01-08 | Gateway DNS and TLS failures, providers healthy | Gateway DNS/TLS/egress fault | single_fault | likely |
| SC01-09 | Adapter B regression after deployment | Adapter deployment regression | single_fault | likely |
| SC01-10 | Routing config pushed with eligibility errors | Routing configuration regression | single_fault | likely |
| SC01-11 | Database and ledger saturation before provider call | Database/ledger saturation | single_fault | likely |
| SC01-12 | Callback backlog leaves orders pending | Callback/reconciliation delay | single_fault | likely |
| SC01-13 | Flash-sale demand surge | Demand surge | single_fault | likely |
| SC01-14 | Retry storm amplifying load | Retry amplification | single_fault | likely |
| SC01-15 | One merchant's credentials rejected | Merchant-specific failures | single_fault | likely |
| SC01-16 | Aggregate success drops from payment-mix shift | Payment mix shift | no_fault | likely |
| SC01-17 | Metrics lagging and contradictory | Telemetry error | abstain | inconclusive |
| SC01-18 | Alert with almost no telemetry | Missing critical evidence | abstain | inconclusive |
| SC01-19 | Provider A outage with little spare capacity | Provider outage + limited capacity | compound | likely |
| SC01-20 | Provider A outage plus retry storm | Provider outage + retry storm | compound | likely |
| SC01-21 | Gateway TLS failures with stale external probes | Network fault + stale external probes | abstain | inconclusive |
| SC01-22 | Alert with all signals healthy | No degradation found | abstain | inconclusive |

## Known limits

* Traces and deployments are sparse: only scenarios where they discriminate (adapter or routing regression, provider
  timeouts) have any. Add more if the MCP team needs heavier trace tooling.
* Labels here are the development set. A held-out set should be authored separately and kept outside this tree.
* The runbook has no `Section ID:` lines and states its version inline (`**Version:** 3.0`). The current
  `rag.retrieve_sections` expects a `Section ID:` line per `## ` section and a line starting `Version:`, so the RAG
  owner needs to either adapt the runbook format or the parser.
* No synthetic payment or card data is present. A regex check for 13 to 19 digit strings finds nothing.
