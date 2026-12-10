# Evaluation taxonomy and label format (draft)

Scope of what the agent should diagnose, what it should abstain on, and how each test case is labeled.
Ground truth is the label file; the agent only ever sees the replay (profile, alert, telemetry, budget).

## 1. Incident taxonomy

### Diagnose (a unique hypothesis is supported)

| App | Cause (assessment) | Deciding probe | Rule |
|---|---|---|---|
| payments | Gateway queue saturation | `gateway_queue_depth` | breaches threshold; processor probe does not |
| payments | Upstream processor latency | `processor_p95_ms` | breaches threshold; queue probe does not |
| checkout | Database connection pool contention | `db_pool_wait_p95_ms` (> 200 ms) | breaches; inventory probe does not |
| checkout | Slow inventory lookup | `inventory_p95_ms` (> 800 ms) | breaches; pool probe does not |
| orders | Orders worker backlog | `worker_backlog` | breaches threshold |

A probe breaches only when it is strictly above its threshold. A value equal to the threshold does not breach.

### Abstain (status `inconclusive`, with a named gap)

| Abstain reason | Trigger | Expected gap |
|---|---|---|
| Ambiguous | every probe breaches | `no unique hypothesis supported` |
| No signal | no probe breaches (includes exact-threshold values) | `no unique hypothesis supported` |
| Missing telemetry | a probe returns zero observations | `<metric>: expected one observation` |
| Duplicate telemetry | a probe returns more than one observation | `<metric>: expected one observation` |
| Budget exhausted | `max_calls` reached before all probes were read | `tool budget exhausted` |

Out of scope for now: transport failures, malformed inputs, causes with no profile probe, multi-window telemetry.

## 2. Label format

Each case is one entry in a label file, joined to its replay by `id`. Fields marked **new** are not in `evaluation/expected.json` today.

```json
{
  "id": "I01",
  "app": "payments",
  "split": "dev",
  "status": "supported",
  "assessment": "Gateway queue saturation",
  "gap": null,
  "max_calls": 4,
  "evidence_ids": ["I01-E1", "I01-E2"],
  "next_check": "Check gateway worker pool and scale out; confirm queue depth drains",
  "category": "diagnose"
}
```

| Field | Meaning |
|---|---|
| `id` | Joins the label to `telemetry/<id>.json`. |
| `app` | Profile the case runs against. |
| `split` | **new**. `dev` (visible) or `heldout` (labels kept outside this repo). |
| `status` | `supported` or `inconclusive`. |
| `assessment` | The true cause when `supported`, otherwise `null`. |
| `gap` | The expected gap text when `inconclusive`, otherwise `null`. |
| `max_calls` | Tool budget given to the agent. |
| `evidence_ids` | **new**. The evidence IDs a correct brief must cite. Today the scorer derives these from the replay; an explicit label makes the check independent of the input. |
| `next_check` | **new**. The recommended next diagnostic step. For `inconclusive` cases, the check that would resolve the gap (for example "obtain the processor p95 reading"). |
| `category` | **new**. `diagnose` or one of the abstain reasons above, for per-category scores. |

## 3. Scoring dimensions

The PDF asks for scores on cause, evidence, next check and abstention. Mapping:

| Dimension | Check |
|---|---|
| Cause | `brief.assessment == label.assessment` when `supported` |
| Evidence | cited IDs equal `label.evidence_ids` |
| Next check | brief's next check matches `label.next_check` (rubric or LLM judge; see open questions) |
| Abstention | `brief.status == label.status` and the gap matches; no diagnosis on abstain cases |
| Budget | `0 < calls <= max_calls` |

Report a score per category, not only the overall pass rate, so an agent that never abstains cannot hide behind the diagnose cases.

## 4. Splits

* `dev`: the existing I01-I100 and the 105-case matrix. Visible, used while building.
* `heldout`: new incidents written independently of dev cases and of the planner prompts. Labels are stored outside this repo and run only for final evaluation. Freeze date to be agreed.

## 5. Open questions

* Does the brief schema have a `next_check` field? `IncidentBrief` has none today, so adding it touches `contracts.py`, `core.py` and the exported schemas.
* How is `next_check` scored: exact string, keyword rubric or LLM judge?
* Who authors the held-out set, and by when?
* Do the planned runbooks and postmortems define the `next_check` text, so labels and RAG agree?
