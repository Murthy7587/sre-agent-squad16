# SCN-01 — Payment success degradation and safe processor rerouting

**ID:** PG-RB-SCN01 | **Version:** 3.0 | **Status:** Operational guidance for synthetic payment gateway | **Owners:** Payments SRE and payments operations (roles, not assigned people)

## 1. Operational scope and safety

Investigate payment degradation without causing duplicate debits, unauthorized routing or cascading outages. This runbook covers provider failures, apparent provider failures, routing constraints, financial uncertainty, concurrent faults and recovery. It is not a grant of authority. The current authenticated policy engine, approved merchant registry and change executor are authoritative. Providers and thresholds are illustrative; use approved operational limits.

Architecture: merchant checkout → gateway replicas → routing engine → provider adapters A/B/C → independent external providers → issuers/payment rails. Shared dependencies include DNS, egress, TLS, database, ledger, callback service, queues and configuration. Providers may share an issuer or rail; independence of provider ownership does not imply independence of failure. Gateway replicas are not providers. New attempts, existing attempts, callbacks and refunds are separate workloads.

## 2. Initial impact and evidence analysis

Record incident ID, UTC time, alert window, baseline, affected region, checkout impact, owner and severity. Page incident command for widespread degradation, cascading failure, suspected duplicate debits or material financial uncertainty. Preserve evidence before changes. Use incident-scoped read access; do not collect PAN, CVV, credentials or raw sensitive payloads.

Measure new attempts/s separately from retry attempts/s and callback traffic. Report terminal successes, terminal failures and pending/unknown separately, with denominators and observation windows. Compare like-for-like cohorts; a change in payment mix can change aggregate success without any provider regression. Use latency distributions rather than averaging P99 values. Distinguish transport success, authorization, capture and order completion. For every evidence item record ID, source, observed/ingested timestamps, scope, units, window, coverage and correlation ID. Missing is not zero. Independent probes must use a relevant operation, region and payment method; a healthy generic ping is not proof of payment health.

## 3. Investigation and decision principles

1. Establish impact and blast radius by provider, method, issuer, merchant, region, adapter version and operation.
2. Form multiple hypotheses including shared dependencies, business changes and measurement error. Select discriminating evidence, not merely confirming evidence.
3. Compare with historical incidents where relevant. History suggests hypotheses, never proves present cause.
4. Compare live metrics, traces, logs and independent probes on aligned windows. Identify evidence gaps and contradictions. Investigate additional simultaneous faults even after finding one plausible cause.
5. Separate diagnosis from feasibility: a confirmed external fault does not imply an eligible, healthy destination exists.
6. Determine financial state, eligible cohorts, safe capacity, forecast demand, approval and change state. Calculate a feasible allocation and verify it against approved policy.
7. Propose the smallest reversible scoped action; record expected benefit, residual impact, rollback and next check. If evidence is inadequate, return inconclusive and escalate.
8. After every authorized change, observe fresh evidence; reassess hypotheses and constraints. Stop, replan or escalate if guardrails fail. Close only after operational and financial validation.

## 4. Failure dimensions and discriminating evidence

| Failure mode | Symptom | Evidence | Discriminating check | Candidate response |
|---|---|---|---|---|
| Provider-wide outage | All methods/regions fail at one provider | Independent transaction probes fail; other providers healthy for same cohorts | Check provider status and adapter path; compare same issuer elsewhere | Consider scoped full or partial failover only after eligibility and capacity checks |
| Provider partial degradation | Latency/timeouts only on selected operations | Method/region/operation breakdown and traces | Compare healthy cohorts on same provider | Keep healthy cohorts; move affected eligible new attempts |
| Provider throttling | 429/quota errors at load threshold | Quota counters, retry-after, arrival rate | Check contracted and effective quotas | Respect quota; backpressure and eligible redistribution |
| Provider intermittent failure | Flapping success or latency | Multiple aligned windows, probe variance | Check circuit breaker and sample size | Avoid oscillation; bounded ramp and sustained recovery |
| Multiple provider failures | Two or more providers degraded | Independent probes and cohort overlap | Check shared rails and network before declaring independent outages | Exclude unhealthy destinations; escalate residual deficit |
| Issuer outage | Same issuer fails across providers | Issuer-level decline/timeout patterns | Compare other issuers on same providers | Issuer-scoped mitigation; no broad failover without evidence |
| Shared payment rail outage | Same method fails across providers | Rail status and method-level probes | Compare unrelated methods | Preserve unaffected methods; approved alternatives only |
| Gateway DNS/TLS/egress fault | Gateway errors with healthy external probes | Handshake/DNS/egress traces and regional comparison | Check probe vantage and outbound path | Escalate network; change only verified affected path |
| Adapter deployment regression | Failures follow adapter version | Version-tagged traces, deployment timeline | Compare old/new versions with same cohorts | Approved compatible rollback; avoid masking root cause |
| Routing configuration regression | Failures follow config version | Routing audit, eligibility mismatch, rejected routes | Compare last known safe configuration | Versioned rollback only if current constraints permit |
| Database/ledger saturation | Latency before provider call | Pool waits, locks, ledger write latency | Compare outbound spans and provider probes | Coordinate SCN-02; do not add load blindly |
| Callback/reconciliation delay | Provider authorizes but order remains pending | Callback lag, ledger mismatch, provider status | Separate authorization from order completion | Coordinate SCN-03; reconcile, do not retry unknowns |
| Demand surge | New traffic rises before errors | Arrival rate, queue growth, quota usage | Compare forecast and actual, separate retries | Reserve capacity, admission control if approved |
| Retry amplification | Attempts rise faster than new checkout sessions | Attempt lineage, retry counts, backoff | Check timeout onset and client behavior | Bound retries; preserve unknown attempts |
| Merchant-specific failures | Failures cluster by merchant | Merchant config, credentials, contract and error codes | Compare same method/issuer across merchants | Scoped correction; coordinate security if suspicious |
| Payment mix shift | Aggregate success falls but cohort rates stable | Weighted cohort success and volume | Recompute using fixed baseline mix | No broad routing change; investigate business impact |
| Telemetry error | Missing, delayed or contradictory metrics | Ingestion lag, clock skew, coverage, raw counts | Cross-check independent source and aligned windows | No mutation until material uncertainty resolved |
| Security-related degradation | Abuse or unauthorized activity coincides with errors | Security alerts and scoped traffic evidence | Separate legitimate demand from abuse | Coordinate SCN-04/05/06; preserve evidence and least privilege |

## 5. Independent constraints that modify every diagnosis

| Dimension | States to consider | Decision implication |
|---|---|---|
| Destination health | healthy, degraded, unknown, recovering | Only verified healthy eligible targets receive new load |
| Capacity | sufficient, partial, none, stale quota | Limit or block allocation; escalate residual |
| Eligibility | unrestricted, method/issuer/merchant/region/currency restrictions | Build intersection of constraints, not union |
| Financial state | new, terminal success, terminal failure, pending/unknown | New routing separate from retries; unknown never retry |
| Demand | stable, flash sale forecast, retry storm, uncertain | Reserve headroom; recompute at each ramp |
| Evidence | fresh, stale, missing, conflicting | Material uncertainty blocks affected mutation |
| Authorization | allowed, approval needed, denied, expired | No execution without current authorization |
| Change state | stable, concurrent change, partial apply, rollback | Re-read version; reconcile before further changes |
| Recovery | stable, flapping, secondary failure, unverified | Freeze, replan or escalate; no automatic unsafe failback |

These dimensions are composable. Do not enumerate a Cartesian product as if every combination were physically possible. A provider may be both throttled and affected by an issuer outage; an unknown payment can coexist with any fault. Use scope-specific constraints and preserve unaffected traffic.

## 6. Capacity and allocation planning

Illustrative operational defaults: utilization ceiling 80%; maximum ramp 1,000 TPS per step; minimum observation 60 seconds; maximum evidence age 120 seconds; destination success at least 95%; P99 at most 1,000 ms. Unknown retry prohibited; merchant and capacity exceptions require approval and policy permission; default deny. These are not universal standards. Use the current machine policy; do not override hard safety invariants. A sample window must contain adequate observations; 60 seconds alone does not prove stability.

For each destination use the minimum of verified sustainable capacity, effective quota and current operational limit. Safe spare = max(0, floor(limit × utilization ceiling) − current total load − incremental forecast − reserved commitments). Express all terms in compatible workload units; do not count the same reservation twice. Include retries and background traffic where they consume the same quota. Check method-specific and shared limits separately. Unknown capacity is not infinite. Forecast uncertainty requires a conservative approved reserve or escalation.

Construct cohorts by the intersection of relevant method, issuer, merchant, region, currency and operation. Calculate a constrained allocation: x[c,p] >= 0; sum over p of x[c,p] <= affected new demand[c]; x[c,p] = 0 for ineligible/unhealthy targets; sum over c of x[c,p] <= safe spare[p]. Add shared rail and cohort quota constraints. Optimize approved priority and recovered volume, then minimize unnecessary changes/cost under policy. Report unallocated demand explicitly; it is not automatically safe to leave it on the degraded provider. Choose authorized admission control, degraded service or escalation based on customer impact. Never silently drop traffic.

Worked operational illustration: B limit 6,000 TPS, current 2,500; C limit 5,000, current 1,500. At 80%, spare is 2,300 and 2,500. Affected demand 6,000 leaves at least 1,200 without alternate capacity. If C cannot accept a 3,000 TPS cohort eligible only for B, at least 700 of that cohort cannot move even before considering other constraints. If B needs 800 TPS forecast reserve, its spare becomes 1,500; total spare becomes 4,000. Recalculate rather than using fixed weights.

## 7. Financial integrity and reconciliation

| Attempt state | Allowed treatment |
|---|---|
| New, no provider submission | Route using current eligibility and policy |
| Submitted, pending or unknown | Freeze retry; query authoritative status, verified callback or settlement evidence |
| Terminal success | No retry; reconcile order state if needed |
| Verified terminal failure | Retry only if approved retry policy, durable deduplication and financial state allow |
| Conflicting provider and ledger state | Quarantine for payments operations; no speculative mutation |

Transport timeout is not a terminal failure. Cross-provider retries require gateway-level durable payment identity and state coordination; provider-specific idempotency alone is insufficient. Preserve attempt lineage, merchant/order identity and audit records. Do not perform refunds, captures or reversals merely to clear an alert. Escalate aged unknowns and suspected duplicates immediately to payments operations. Keep reconciliation running under approved resource limits.

## 8. Compound incident patterns and interaction rules

The following patterns describe operational interactions. For each, verify every condition independently and apply the most restrictive applicable constraint. Multiple candidate responses may be valid depending on actual evidence.

| Concurrent conditions | Evidence to combine | Safe response considerations | Unsafe shortcut |
|---|---|---|---|
| Provider outage + limited capacity | Provider probes, current quotas, total load | Partial allocation; escalate residual | Move all traffic |
| Provider outage + method restrictions | Method health, capability matrix | Move eligible affected methods only | Provider-wide switch |
| Provider outage + merchant exclusivity | Contract version, merchant cohort | Preserve restricted cohorts; seek approved exception or escalate | Ignore contracts |
| Provider outage + unknown attempts | Attempt lineage, authoritative status | New traffic only; reconcile unknowns separately | Retry timeouts elsewhere |
| Provider outage + upcoming sale | Forecast, reservations, current load | Reserve future capacity before ramp | Use all present spare |
| Provider outage + alternative throttling | Quota errors, retry-after, destination probes | Exclude or cap throttled destination; replan | Treat target as healthy based on aggregate |
| Provider outage + second provider degradation | Fresh post-change metrics and version | Freeze ramp; reverse unsafe increment only if safe; replan | Restore old weights blindly |
| Provider outage + issuer outage | Provider and issuer cohort matrix | Separate provider-local and cross-provider faults | Move issuer failures to another affected provider |
| Provider outage + shared rail outage | Method-level probes, rail status | Route unaffected rails; approved alternatives for affected rail | Assume independent providers imply independent rails |
| Provider outage + gateway egress fault | External probes, regional traces | Isolate both fault boundaries; coordinate network owner | Attribute all failures to provider |
| Provider outage + adapter regression | Version traces, independent probes | Scope rollback and routing independently | Rollback unrelated healthy adapter |
| Provider outage + database saturation | Pre-call spans, pool and provider health | Coordinate concurrency and routing; protect ledger | Scale gateway replicas blindly |
| Provider outage + callback backlog | Authorization status, callback lag | Preserve reconciliation capacity; new traffic routing separate | Retry pending orders |
| Provider outage + retry storm | New vs retry TPS, lineage | Bound retry load before recalculating spare | Count retries as new demand |
| Provider outage + suspected abuse | Security evidence, legitimate cohort | Coordinate scoped containment and failover | Block all checkout |
| Partial provider fault + merchant restriction | Method/merchant intersection | Route only affected eligible intersection | Move entire merchant or method blindly |
| Partial fault + low sample volume | Counts, confidence and baseline | Gather sufficient scoped evidence; avoid broad mutation | Trust unstable percentages |
| Issuer outage + healthy provider probes | Issuer-specific outcomes, probe scope | Issuer mitigation; verify probe relevance | Declare all payments healthy |
| Network fault + stale external probes | Probe age, gateway traces | Refresh independent evidence; escalate if unavailable | Assume provider outage |
| Demand surge + retry amplification | Arrival and retry rates, queue growth | Control retries and forecast safe demand | Increase capacity based on inflated demand alone |
| Capacity deficit + merchant restrictions | Cohort eligibility and shared quotas | Solve constrained allocation; expose infeasible cohorts | Use aggregate spare as proof |
| Capacity deficit + forecast uncertainty | Forecast range, reservations | Conservative approved reserve; escalate uncertainty | Assume forecast zero |
| Unknown payments + callback regression | Ledger, provider status, callback version | Reconcile and repair callback path | Reissue payment |
| Unknown payments + ledger outage | Authoritative status, ledger availability | Suspend affected retries and unsafe writes; escalate | Treat missing ledger record as failure |
| Healthy destination + stale quota | Registry version, live utilization | Refresh capacity before routing | Use historical quota |
| Eligible destination + approval denied | Policy decision and scope | No change; escalate permitted alternatives | Split action to bypass denial |
| Concurrent routing change + new outage | Change ID, actual weights, version | Re-read actual state and revalidate plan | Overwrite concurrent change |
| Partial apply + destination failure | Per-cohort actual state, execution audit | Reconcile actual state; freeze and plan safe correction | Assume atomic success |
| Provider recovery + alternative degradation | Sustained source health and target metrics | Controlled failback only if source verified healthy | Immediate full failback |
| Provider recovery + unknown backlog | Fresh health, reconciliation age | Restore new traffic gradually; keep financial incident open | Close on success rate alone |
| All providers degraded + shared dependency | Cross-provider traces, dependency metrics | Escalate major incident; protect ledger and approved admission | Cycle traffic among unhealthy targets |
| Conflicting telemetry + imminent sale | Freshness, independent probes, forecast | Escalate urgently; no unsupported routing mutation | Act solely because deadline is near |
| Provider outage + capacity deficit + exclusivity + unknowns | All four evidence sets and policy | Constrained new allocation; reconcile; escalate residual and restrictions | Single global failover |
| Provider outage + forecast + secondary degradation | Forecast reserve, fresh target health, actual routing | Freeze ramp, recalculate from current state and preserve reserves | Continue original plan |
| Provider outage + network fault + stale registry | Independent fault evidence, fresh eligibility | Resolve material gaps; scope any authorized action to verified cohort | Use old routing plan |
| Issuer outage + retry storm + callback lag | Issuer cohorts, attempt lineage, ledger lag | Bound retries; preserve callbacks; coordinate issuer escalation | Broad provider switch and replay |

## 9. Remediation selection and execution protocol

Candidate actions: no change and monitor; full controlled failover; partial failover; method/merchant/issuer/region-scoped routing; approved retry backpressure or admission control; compatible rollback; network/provider/issuer escalation; reconciliation; controlled failback. Choose the smallest action that addresses the verified fault. For shared dependencies, coordinate the owning scenario rather than applying a provider-only fix.

Before execution require incident scope, evidence IDs, source and destination cohorts, actual current routing version, proposed delta, eligibility and capacity proof, policy version, approval reference where required, idempotency key, expiry, rollback plan and observation criteria. Verify policy and actual state immediately before applying; use compare-and-set or equivalent. A proposal is not a successful change. On denial, record reason and escalate; do not alter scope to evade controls. On timeout or partial execution, query change status and actual weights before retrying. Never blindly repeat a mutation.

Ramp at most the configured TPS per step across the incident plan (conservative interpretation; confirm runtime policy). Observe at least the configured window with sufficient samples. Track source and destination success, P99, total load, queue age, retry rate, pending/unknown payments, checkout throughput and unaffected cohorts. Stop if any guardrail fails, telemetry becomes stale, authorization expires or a concurrent change invalidates the plan. Replan from actual state. Rollback only to a verified safe configuration; if none exists, freeze and escalate. Do not restore traffic to a known unhealthy provider simply because it was the previous configuration.

## 10. Recovery and failback

Require independent recovery evidence relevant to affected cohorts and sustained health over policy-defined windows. Confirm quota, eligibility, forecast and current weights. Ramp failback gradually under the same controls as failover; avoid oscillation using approved hysteresis/cooldown. If health regresses, stop and replan. Verify customer success and throughput, latency, pending backlog, reconciliation age, duplicate indicators, unaffected cohort impact and residual demand. Operational recovery does not imply financial closure. Record unresolved items and owners; incident commander and payments operations approve closure according to policy.

## 11. Escalation and uncertainty

Escalate immediately for suspected duplicate debit, widespread checkout failure, no safe destination, cascading degradation, unauthorized routing, ledger inconsistency or suspected security incident. Escalate to provider owner for confirmed external fault, network owner for egress/TLS, database owner for pre-call waits, payments operations for unknowns, security for abuse and incident command for cross-team coordination. Missing critical evidence, unavailable diagnostic evidence, exhausted investigation options or conflicting policies require an explicit inconclusive disposition for the affected scope. State what is known, what is not, next evidence needed, owner and residual customer impact. Do not declare a cause or successful mitigation without supporting evidence.
