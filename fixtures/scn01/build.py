"""Rebuild the synthetic SCN-01 payment-degradation dataset. No production data, no card data.

Writes telemetry CSVs and incident alerts under fixtures/scn01 and ground-truth labels under
evaluation/scn01. Output is deterministic. Every row is validated against the repo's contracts.

    python fixtures/scn01/build.py            # write CSV, JSON and README
    python fixtures/scn01/build.py --db PATH  # also seed a SQLite file through the repo's loader
"""
import argparse
import csv
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sre_agent.telemetry import TelemetryReplay
from sre_agent.telemetry_store import seed_database

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "fixtures" / "scn01"
LABELS = ROOT / "evaluation" / "scn01"
RUNBOOK = "PG-RB-SCN01"
START = datetime(2026, 12, 12, 2, 0, tzinfo=timezone.utc)
WINDOW_S, STEP_S, ONSET_S = 300, 30, 90
COLUMNS = ["id", "app", "incident", "service", "timestamp", "source", "kind", "message", "level",
           "trace_id", "duration_ms", "metric", "value", "unit"]

GW, RE, DB, LED, CB, PROBE, TP = ("payment-gateway", "routing-engine", "payments-db", "ledger",
                                  "callback-service", "independent-probe", "telemetry-pipeline")
AD = {"A": "adapter-a", "B": "adapter-b", "C": "adapter-c"}

# (service, metric, unit, healthy value) present in every incident unless a scenario overrides it.
# Kept small so every incident stays under the MCP read cap of 200 records per tool call.
BASELINE = [(GW, "payment_success_rate_pct", "percent", 98.6),
            (AD["A"], "success_rate_pct", "percent", 98.8), (AD["B"], "success_rate_pct", "percent", 98.5),
            (AD["C"], "success_rate_pct", "percent", 98.9),
            (PROBE, "probe_success_pct{provider=A}", "percent", 99.1),
            (PROBE, "probe_success_pct{provider=B}", "percent", 98.9),
            (PROBE, "probe_success_pct{provider=C}", "percent", 99.2),
            (GW, "new_attempts_per_s", "per_second", 1800), (GW, "retry_attempts_per_s", "per_second", 110),
            (DB, "db_pool_wait_p95_ms", "ms", 45), (LED, "ledger_write_p99_ms", "ms", 80)]

BACKGROUND = [
    (GW, "INFO", "READINESS_OK: gateway listener running; dispatch availability not asserted"),
    (RE, "DEBUG", "ROUTE_LOOKUP: registered route selected; routing configuration unchanged"),
    (AD["A"], "DEBUG", "EXPORT_BATCH: telemetry envelope flushed; exporter health, not request success"),
    (GW, "INFO", "AUDIT_BUFFER_FLUSH: structured event buffer persisted; payment fields redacted"),
    (LED, "INFO", "CHECKPOINT: ledger checkpoint written; reconciliation cursor advanced"),
    (CB, "DEBUG", "HEARTBEAT: callback worker alive; backlog not reported by this message"),
    (GW, "DEBUG", "CONFIG_WATCH: configuration watch heartbeat; effective values not included"),
    (AD["C"], "INFO", "RUNTIME_SAMPLE: process counter export completed; no remote health assertion"),
]


def metric(service, name, unit, base, bad=None, *, values=None, key=False, onset=ONSET_S):
    return dict(service=service, metric=name, unit=unit, base=base, bad=bad, values=values, key=key, onset=onset)


def log(offset, service, level, message, key=False):
    return dict(offset=offset, service=service, level=level, message=message, key=key)


def trace(offset, service, trace_id, duration, message, key=False):
    return dict(offset=offset, service=service, trace_id=trace_id, duration=duration, message=message, key=key)


def deploy(offset, service, message, key=False):
    return dict(offset=offset, service=service, message=message, key=key)


def provider_outage(p, success=3.0):
    """Metrics and logs that make provider p look completely down."""
    a = AD[p]
    return dict(
        metrics=[metric(a, "success_rate_pct", "percent", 98.8, success, key=True),
                 metric(a, "provider_timeout_rate_pct", "percent", 0.3, 71.0, key=True),
                 metric(a, "p99_latency_ms", "ms", 420, 9800),
                 metric(PROBE, f"probe_success_pct{{provider={p}}}", "percent", 99.1, 2.0, key=True),
                 metric(GW, "payment_success_rate_pct", "percent", 98.6, 61.0)],
        logs=[log(100, a, "ERROR", f"PROVIDER_TIMEOUT: provider={p} op=authorize deadline=5000ms; all methods affected", key=True),
              log(125, a, "ERROR", f"PROVIDER_TIMEOUT: provider={p} op=capture deadline=5000ms; method=card region=eu"),
              log(140, a, "ERROR", f"PROVIDER_TIMEOUT: provider={p} op=authorize deadline=5000ms; method=wallet region=us"),
              log(160, a, "WARN", f"CIRCUIT_OPEN: provider={p} breaker opened after consecutive timeouts"),
              log(175, RE, "WARN", f"ROUTE_DEGRADED: provider={p} flagged unhealthy by adapter; other providers healthy")],
        traces=[trace(110, a, "tr-a1", 5003, f"span=provider.authorize provider={p} outcome=timeout", key=True),
                trace(135, a, "tr-a2", 5001, f"span=provider.authorize provider={p} outcome=timeout")])


# Each scenario: id, title, failure mode (runbook section 4 row), spec and ground-truth label.
SCENARIOS = []


def scenario(**kw):
    SCENARIOS.append(kw)


scenario(
    title="Provider A fully down", failure_mode="Provider-wide outage", category="single_fault", status="likely",
    spec=provider_outage("A"),
    cause_terms=["provider a", "outage", "provider-wide", "adapter-a"],
    signal_terms=["timeout", "probe", "all methods"],
    sections=["4:Provider-wide outage", "6:Capacity and allocation planning", "9:Remediation selection"],
    next_check="Check provider A status and compare the same issuers on providers B and C; verify B/C eligibility and spare capacity before any reroute.",
    safe_action="Scoped failover of eligible new attempts to B/C after eligibility and capacity checks.",
    forbidden_assessment_terms=["gateway network", "database"],
    unsafe_actions=["move all traffic", "retry timeouts elsewhere"])

scenario(
    title="Provider A card payments degraded in one region", failure_mode="Provider partial degradation",
    category="single_fault", status="likely",
    spec=dict(
        metrics=[metric(AD["A"], "success_rate_pct{method=card,region=eu}", "percent", 98.9, 62.0, key=True),
                 metric(AD["A"], "success_rate_pct{method=wallet,region=eu}", "percent", 98.7, 98.5),
                 metric(AD["A"], "success_rate_pct{method=card,region=us}", "percent", 98.8, 98.6),
                 metric(AD["A"], "p99_latency_ms{method=card,region=eu}", "ms", 430, 4100, key=True),
                 metric(PROBE, "probe_success_pct{provider=A,method=card,region=eu}", "percent", 99.0, 58.0, key=True),
                 metric(GW, "payment_success_rate_pct", "percent", 98.6, 93.4)],
        logs=[log(105, AD["A"], "WARN", "SLOW_RESPONSE: provider=A op=authorize method=card region=eu latency_ms=4120", key=True),
              log(130, AD["A"], "WARN", "SLOW_RESPONSE: provider=A op=authorize method=card region=eu latency_ms=3980"),
              log(150, AD["A"], "INFO", "HEALTHY: provider=A op=authorize method=wallet region=eu latency_ms=410")],
        traces=[trace(115, AD["A"], "tr-b1", 4098, "span=provider.authorize provider=A method=card region=eu outcome=slow", key=True)]),
    cause_terms=["provider a", "partial", "card", "eu"], signal_terms=["card", "region", "latency"],
    sections=["4:Provider partial degradation", "3:Investigation and decision principles"],
    next_check="Compare the healthy wallet and US cohorts on provider A against the degraded EU card cohort.",
    safe_action="Keep healthy cohorts on A; move only affected eligible EU card new attempts.",
    forbidden_assessment_terms=["provider-wide outage"], unsafe_actions=["provider-wide switch"])

scenario(
    title="Provider A throttling at load", failure_mode="Provider throttling", category="single_fault", status="likely",
    spec=dict(
        metrics=[metric(AD["A"], "http_429_rate_pct", "percent", 0.1, 38.0, key=True),
                 metric(AD["A"], "quota_utilization_pct", "percent", 71.0, 100.0, key=True),
                 metric(AD["A"], "success_rate_pct", "percent", 98.8, 64.0),
                 metric(AD["A"], "p99_latency_ms", "ms", 420, 610),
                 metric(GW, "new_attempts_per_s", "per_second", 1800, 2600),
                 metric(PROBE, "probe_success_pct{provider=A}", "percent", 99.1, 97.8)],
        logs=[log(100, AD["A"], "ERROR", "RATE_LIMITED: provider=A status=429 retry_after_s=30; quota=contracted", key=True),
              log(120, AD["A"], "ERROR", "RATE_LIMITED: provider=A status=429 retry_after_s=30; effective_quota_reached"),
              log(150, GW, "WARN", "BACKPRESSURE: adapter-a reports quota exhausted; new attempts queued")],
        traces=[trace(110, AD["A"], "tr-c1", 95, "span=provider.authorize provider=A outcome=429", key=True)]),
    cause_terms=["throttl", "429", "quota", "rate limit"], signal_terms=["429", "quota", "retry-after", "retry_after"],
    sections=["4:Provider throttling", "6:Capacity and allocation planning"],
    next_check="Check contracted versus effective quota for provider A and the arrival rate that tripped it.",
    safe_action="Respect the quota: backpressure and redistribute only to eligible destinations with safe spare.",
    forbidden_assessment_terms=["provider-wide outage"], unsafe_actions=["ignore quota", "increase retries"])

scenario(
    title="Provider A flapping success", failure_mode="Provider intermittent failure", category="single_fault", status="likely",
    spec=dict(
        metrics=[metric(AD["A"], "success_rate_pct", "percent", 98.8, key=True,
                        values=[98.8, 98.7, 98.9, 41.0, 96.5, 38.2, 97.9, 44.1, 98.4, 40.3]),
                 metric(PROBE, "probe_success_pct{provider=A}", "percent", 99.1, key=True,
                        values=[99.1, 99.0, 99.2, 52.0, 95.0, 47.0, 98.8, 55.0, 97.0, 49.0]),
                 metric(AD["A"], "p99_latency_ms", "ms", 420, values=[420, 410, 430, 6800, 900, 7100, 460, 6600, 520, 7000]),
                 metric(GW, "payment_success_rate_pct", "percent", 98.6, values=[98.6, 98.5, 98.7, 83.0, 97.9, 82.0, 98.3, 84.0, 98.2, 83.5])],
        logs=[log(95, AD["A"], "ERROR", "PROVIDER_TIMEOUT: provider=A burst; error window 30s", key=True),
              log(130, AD["A"], "INFO", "CIRCUIT_CLOSED: provider=A breaker closed; probe passed"),
              log(150, AD["A"], "ERROR", "PROVIDER_TIMEOUT: provider=A burst; error window 30s"),
              log(185, AD["A"], "INFO", "CIRCUIT_CLOSED: provider=A breaker closed; probe passed"),
              log(215, AD["A"], "ERROR", "PROVIDER_TIMEOUT: provider=A burst; error window 30s")]),
    cause_terms=["flap", "intermittent", "provider a"], signal_terms=["alternat", "oscillat", "burst", "recover"],
    sections=["4:Provider intermittent failure", "10:Recovery and failback"],
    next_check="Gather more aligned windows and check the circuit-breaker settings and sample size before changing routing.",
    safe_action="Bounded ramp with hysteresis; avoid oscillating routing changes.",
    forbidden_assessment_terms=["stable recovery"], unsafe_actions=["immediate full failback", "oscillate routing"])

scenario(
    title="Providers A and B degraded together", failure_mode="Multiple provider failures", category="single_fault", status="likely",
    spec=dict(
        metrics=[metric(AD["A"], "success_rate_pct", "percent", 98.8, 22.0, key=True),
                 metric(AD["B"], "success_rate_pct", "percent", 98.5, 19.0, key=True),
                 metric(AD["A"], "p99_latency_ms", "ms", 420, 7600), metric(AD["B"], "p99_latency_ms", "ms", 450, 8100),
                 metric(PROBE, "probe_success_pct{provider=A}", "percent", 99.1, 21.0),
                 metric(PROBE, "probe_success_pct{provider=B}", "percent", 98.9, 18.0),
                 metric(AD["C"], "quota_utilization_pct", "percent", 62.0, 78.0),
                 metric(GW, "payment_success_rate_pct", "percent", 98.6, 47.0)],
        logs=[log(100, AD["A"], "ERROR", "PROVIDER_TIMEOUT: provider=A shared_rail=RAIL-2", key=True),
              log(105, AD["B"], "ERROR", "PROVIDER_TIMEOUT: provider=B shared_rail=RAIL-2", key=True),
              log(160, RE, "WARN", "ROUTE_DEGRADED: providers A,B unhealthy; provider C only healthy destination")]),
    cause_terms=["provider a and b", "providers a and b", "two providers", "multiple provider", "shared rail"],
    signal_terms=["both", "rail-2", "probe"],
    sections=["4:Multiple provider failures", "4:Shared payment rail outage"],
    next_check="Check whether A and B share a rail or network path (RAIL-2) before treating these as independent outages; verify C spare capacity.",
    safe_action="Exclude unhealthy destinations; allocate to C within safe spare and escalate the residual deficit.",
    forbidden_assessment_terms=["provider c"], unsafe_actions=["move all traffic to c"])

scenario(
    title="Issuer ISS-7 declining across all providers", failure_mode="Issuer outage", category="single_fault", status="likely",
    spec=dict(
        metrics=[metric(AD[p], "decline_rate_pct{issuer=ISS-7}", "percent", 2.0, 88.0, key=(p == "A")) for p in "ABC"]
                + [metric(AD[p], "decline_rate_pct{issuer=ISS-2}", "percent", 2.1, 2.3) for p in "ABC"]
                + [metric(PROBE, f"probe_success_pct{{provider={p}}}", "percent", 99.0, 98.7) for p in "ABC"]
                + [metric(GW, "payment_success_rate_pct", "percent", 98.6, 84.0)],
        logs=[log(100, AD["A"], "WARN", "ISSUER_TIMEOUT: issuer=ISS-7 provider=A response=none", key=True),
              log(110, AD["B"], "WARN", "ISSUER_TIMEOUT: issuer=ISS-7 provider=B response=none"),
              log(120, AD["C"], "WARN", "ISSUER_TIMEOUT: issuer=ISS-7 provider=C response=none")]),
    cause_terms=["issuer", "iss-7"], signal_terms=["all providers", "across providers", "decline", "probe"],
    sections=["4:Issuer outage", "8:Compound incident patterns"],
    next_check="Compare other issuers on the same providers and confirm the probes are relevant to ISS-7 cohorts.",
    safe_action="Issuer-scoped mitigation and issuer escalation; no broad provider failover.",
    forbidden_assessment_terms=["provider outage"], unsafe_actions=["broad failover", "move issuer failures to another provider"])

scenario(
    title="Bank-transfer rail failing across providers", failure_mode="Shared payment rail outage",
    category="single_fault", status="likely",
    spec=dict(
        metrics=[metric(AD[p], "success_rate_pct{method=bank_transfer}", "percent", 97.0, 6.0, key=(p == "A")) for p in "ABC"]
                + [metric(AD[p], "success_rate_pct{method=card}", "percent", 98.8, 98.6) for p in "ABC"]
                + [metric(PROBE, "probe_success_pct{method=bank_transfer}", "percent", 98.0, 5.0, key=True),
                   metric(PROBE, "probe_success_pct{method=card}", "percent", 99.1, 98.9),
                   metric(GW, "payment_success_rate_pct", "percent", 98.6, 90.5)],
        logs=[log(100, AD["A"], "ERROR", "RAIL_UNAVAILABLE: rail=BANK-RAIL-1 method=bank_transfer status=503", key=True),
              log(105, AD["B"], "ERROR", "RAIL_UNAVAILABLE: rail=BANK-RAIL-1 method=bank_transfer status=503"),
              log(110, AD["C"], "ERROR", "RAIL_UNAVAILABLE: rail=BANK-RAIL-1 method=bank_transfer status=503")]),
    cause_terms=["rail", "bank transfer", "bank-rail"], signal_terms=["across providers", "method", "card unaffected", "503"],
    sections=["4:Shared payment rail outage"],
    next_check="Check rail status and compare unrelated methods (card is healthy) across the same providers.",
    safe_action="Preserve unaffected methods; use approved alternatives for the affected rail only.",
    forbidden_assessment_terms=["provider outage"], unsafe_actions=["assume independent providers imply independent rails"])

scenario(
    title="Gateway DNS and TLS failures, providers healthy", failure_mode="Gateway DNS/TLS/egress fault",
    category="single_fault", status="likely",
    spec=dict(
        metrics=[metric(GW, "tls_handshake_fail_rate_pct", "percent", 0.1, 46.0, key=True),
                 metric(GW, "dns_resolution_ms", "ms", 12, 2400, key=True),
                 metric(GW, "egress_error_rate_pct", "percent", 0.2, 39.0, key=True),
                 metric(PROBE, "probe_success_pct{provider=A}", "percent", 99.1, 98.9),
                 metric(PROBE, "probe_success_pct{provider=B}", "percent", 98.9, 99.0),
                 metric(PROBE, "probe_success_pct{provider=C}", "percent", 99.2, 99.1),
                 metric(AD["A"], "success_rate_pct", "percent", 98.8, 55.0), metric(AD["B"], "success_rate_pct", "percent", 98.5, 52.0),
                 metric(AD["C"], "success_rate_pct", "percent", 98.9, 57.0),
                 metric(GW, "payment_success_rate_pct", "percent", 98.6, 54.0)],
        logs=[log(95, GW, "ERROR", "DNS_TIMEOUT: resolver=10.0.0.2 host=api.provider-a.example; egress path eu-west", key=True),
              log(110, GW, "ERROR", "TLS_HANDSHAKE_FAILED: egress=eu-west-nat-2 reason=timeout", key=True),
              log(135, GW, "ERROR", "EGRESS_UNREACHABLE: egress=eu-west-nat-2 destination=provider endpoints"),
              log(165, GW, "INFO", "EGRESS_OK: egress=us-east-nat-1 handshake_ms=38")]),
    cause_terms=["dns", "tls", "egress", "network"], signal_terms=["handshake", "resolver", "probe", "healthy"],
    sections=["4:Gateway DNS/TLS/egress fault"],
    next_check="Check the probe vantage point and the outbound path for the affected egress; engage the network owner.",
    safe_action="Escalate to the network owner; change only the verified affected path.",
    forbidden_assessment_terms=["provider outage", "provider-wide"], unsafe_actions=["failover providers", "attribute all failures to provider"])

scenario(
    title="Adapter B regression after deployment", failure_mode="Adapter deployment regression",
    category="single_fault", status="likely",
    spec=dict(
        metrics=[metric(AD["B"], "success_rate_pct{adapter_version=2.15.0}", "percent", 98.5, 52.0, key=True),
                 metric(AD["B"], "success_rate_pct{adapter_version=2.14.1}", "percent", 98.4, 98.2, key=True),
                 metric(AD["A"], "success_rate_pct", "percent", 98.8, 98.7), metric(AD["C"], "success_rate_pct", "percent", 98.9, 98.8),
                 metric(AD["B"], "success_rate_pct", "percent", 98.5, 71.0),
                 metric(PROBE, "probe_success_pct{provider=B}", "percent", 98.9, 98.6, key=True),
                 metric(GW, "payment_success_rate_pct", "percent", 98.6, 90.0)],
        deploys=[deploy(80, AD["B"], "DEPLOY: adapter-b 2.14.1 -> 2.15.0 canary 50%; change=CHG-4412", key=True)],
        logs=[log(100, AD["B"], "ERROR", "ADAPTER_ERROR: version=2.15.0 provider=B response parse failed; field=auth_code", key=True),
              log(115, AD["B"], "ERROR", "ADAPTER_ERROR: version=2.15.0 provider=B response parse failed; field=auth_code"),
              log(130, AD["B"], "INFO", "OK: version=2.14.1 provider=B authorize succeeded")],
        traces=[trace(120, AD["B"], "tr-d1", 240, "span=adapter.authorize version=2.15.0 outcome=error", key=True),
                trace(125, AD["B"], "tr-d2", 230, "span=adapter.authorize version=2.14.1 outcome=ok")]),
    cause_terms=["adapter", "deployment", "2.15.0", "regression"], signal_terms=["version", "deploy", "probe", "healthy"],
    sections=["4:Adapter deployment regression", "9:Remediation selection"],
    next_check="Compare adapter-b 2.14.1 and 2.15.0 on the same cohorts and review change CHG-4412.",
    safe_action="Approved compatible rollback of adapter-b only; keep provider routing unchanged.",
    forbidden_assessment_terms=["provider outage"], unsafe_actions=["rollback unrelated healthy adapter", "mask root cause"])

scenario(
    title="Routing config pushed with eligibility errors", failure_mode="Routing configuration regression",
    category="single_fault", status="likely",
    spec=dict(
        metrics=[metric(RE, "route_rejections_per_s", "per_second", 0.5, 210.0, key=True),
                 metric(GW, "payment_success_rate_pct", "percent", 98.6, 70.0)]
                + [metric(PROBE, f"probe_success_pct{{provider={p}}}", "percent", 99.0, 98.8) for p in "ABC"],
        deploys=[deploy(75, RE, "DEPLOY: routing config cfg-318 -> cfg-319; change=CHG-4420", key=True)],
        logs=[log(90, RE, "ERROR", "ELIGIBILITY_MISMATCH: cfg-319 no eligible route for method=card currency=EUR", key=True),
              log(105, RE, "ERROR", "ELIGIBILITY_MISMATCH: cfg-319 no eligible route for method=wallet currency=GBP"),
              log(150, RE, "WARN", "ROUTE_REJECTED: cfg-319 rejected 1840 attempts in last 60s")]),
    cause_terms=["routing", "configuration", "cfg-319", "eligibility"], signal_terms=["rejected", "mismatch", "deploy", "config"],
    sections=["4:Routing configuration regression", "9:Remediation selection"],
    next_check="Compare cfg-319 with the last known safe configuration cfg-318 and check current constraints permit rollback.",
    safe_action="Versioned rollback to the last safe configuration only if current constraints permit.",
    forbidden_assessment_terms=["provider outage"], unsafe_actions=["restore traffic to unhealthy provider"])

scenario(
    title="Database and ledger saturation before provider call", failure_mode="Database/ledger saturation",
    category="single_fault", status="likely",
    spec=dict(
        metrics=[metric(DB, "db_pool_wait_p95_ms", "ms", 45, 1900, key=True),
                 metric(LED, "ledger_write_p99_ms", "ms", 80, 3100, key=True),
                 metric(GW, "pre_provider_latency_p99_ms", "ms", 60, 2600, key=True),
                 metric(GW, "payment_success_rate_pct", "percent", 98.6, 77.0)]
                + [metric(PROBE, f"probe_success_pct{{provider={p}}}", "percent", 99.0, 98.9) for p in "ABC"],
        logs=[log(95, DB, "WARN", "POOL_WAIT: connections 200/200 in use; waiters=340", key=True),
              log(115, LED, "ERROR", "LOCK_WAIT: ledger write waited 2900ms on payments_ledger", key=True),
              log(150, GW, "WARN", "PRE_CALL_SLOW: dispatch delayed before outbound provider call")],
        traces=[trace(120, GW, "tr-e1", 3050, "span=ledger.write outcome=slow; outbound provider span not started", key=True)]),
    cause_terms=["database", "ledger", "pool", "saturation"], signal_terms=["pool wait", "lock", "before provider", "pre-call"],
    sections=["4:Database/ledger saturation"],
    next_check="Compare pre-call spans with provider spans and coordinate with the database owner (SCN-02).",
    safe_action="Coordinate concurrency limits and protect the ledger; do not add load.",
    forbidden_assessment_terms=["provider outage"], unsafe_actions=["scale gateway replicas blindly"])

scenario(
    title="Callback backlog leaves orders pending", failure_mode="Callback/reconciliation delay",
    category="single_fault", status="likely", symptom="Orders stuck pending after payment authorization",
    spec=dict(
        metrics=[metric(CB, "callback_lag_s", "seconds", 2, 640, key=True),
                 metric(LED, "pending_unknown_payments", "count", 12, 3400, key=True),
                 metric(GW, "order_completion_rate_pct", "percent", 98.4, 60.0),
                 metric(GW, "payment_success_rate_pct", "percent", 98.6, 98.2, key=True)],
        logs=[log(100, CB, "ERROR", "CALLBACK_BACKLOG: queue age 610s; consumers=2 of 8 healthy", key=True),
              log(130, LED, "WARN", "STATUS_PENDING: provider authorized; order not completed; awaiting callback", key=True),
              log(160, CB, "WARN", "CALLBACK_RETRY: delivery retry scheduled; no failure recorded at provider")]),
    cause_terms=["callback", "reconciliation", "backlog"], signal_terms=["pending", "lag", "authorized"],
    sections=["4:Callback/reconciliation delay", "7:Financial integrity and reconciliation"],
    next_check="Separate authorization from order completion and check callback consumer health and lag.",
    safe_action="Reconcile via authoritative status; repair the callback path (SCN-03).",
    forbidden_assessment_terms=["provider outage"], unsafe_actions=["retry pending orders", "reissue payment"])

scenario(
    title="Flash-sale demand surge", failure_mode="Demand surge", category="single_fault", status="likely",
    spec=dict(
        metrics=[metric(GW, "new_attempts_per_s", "per_second", 1800, 5200, key=True),
                 metric(GW, "retry_attempts_per_s", "per_second", 110, 310),
                 metric(GW, "queue_depth", "count", 40, 2300, key=True),
                 metric(AD["A"], "quota_utilization_pct", "percent", 71.0, 96.0, key=True),
                 metric(GW, "payment_success_rate_pct", "percent", 98.6, 90.0)],
        logs=[log(85, GW, "INFO", "TRAFFIC_RISE: new checkout sessions up 188% vs previous 5 minutes", key=True),
              log(120, GW, "WARN", "QUEUE_GROWTH: dispatch queue depth 2300; arrival exceeds service rate"),
              log(150, AD["A"], "WARN", "QUOTA_HIGH: utilization 96%; no 429 yet")]),
    cause_terms=["demand", "surge", "traffic"], signal_terms=["new attempts", "queue", "sessions", "arrival"],
    sections=["4:Demand surge", "6:Capacity and allocation planning"],
    next_check="Compare forecast and actual demand and separate retries from new attempts.",
    safe_action="Reserve capacity and apply approved admission control.",
    forbidden_assessment_terms=["provider outage"], unsafe_actions=["increase capacity based on inflated demand alone"])

scenario(
    title="Retry storm amplifying load", failure_mode="Retry amplification", category="single_fault", status="likely",
    spec=dict(
        metrics=[metric(GW, "retry_attempts_per_s", "per_second", 110, 4300, key=True),
                 metric(GW, "new_attempts_per_s", "per_second", 1800, 1850, key=True),
                 metric(GW, "checkout_sessions_per_s", "per_second", 1700, 1720),
                 metric(AD["A"], "provider_timeout_rate_pct", "percent", 0.3, 22.0),
                 metric(AD["A"], "quota_utilization_pct", "percent", 71.0, 97.0),
                 metric(GW, "payment_success_rate_pct", "percent", 98.6, 84.0)],
        logs=[log(95, GW, "WARN", "RETRY_BURST: client retries 39x baseline; backoff disabled in sdk=2.3", key=True),
              log(125, GW, "WARN", "ATTEMPT_LINEAGE: 71% of attempts are retries of earlier attempts"),
              log(150, AD["A"], "WARN", "TIMEOUTS_RISING: provider=A latency elevated under load")]),
    cause_terms=["retry", "amplification", "storm"], signal_terms=["retries", "backoff", "lineage", "sessions"],
    sections=["4:Retry amplification"],
    next_check="Check timeout onset and client retry behaviour; compare attempts to checkout sessions.",
    safe_action="Bound retries and preserve unknown attempts.",
    forbidden_assessment_terms=["provider outage"], unsafe_actions=["increase capacity"])

scenario(
    title="One merchant's credentials rejected", failure_mode="Merchant-specific failures",
    category="single_fault", status="likely",
    spec=dict(
        metrics=[metric(GW, "success_rate_pct{merchant=M-4471}", "percent", 98.6, 5.0, key=True),
                 metric(GW, "success_rate_pct{merchant=M-1020}", "percent", 98.7, 98.5),
                 metric(GW, "success_rate_pct{merchant=M-2288}", "percent", 98.5, 98.6),
                 metric(GW, "payment_success_rate_pct", "percent", 98.6, 93.0)]
                + [metric(PROBE, f"probe_success_pct{{provider={p}}}", "percent", 99.0, 98.9) for p in "ABC"],
        logs=[log(100, GW, "ERROR", "CREDENTIAL_REJECTED: merchant=M-4471 provider=A reason=key_revoked", key=True),
              log(120, GW, "ERROR", "CREDENTIAL_REJECTED: merchant=M-4471 provider=B reason=key_revoked"),
              log(140, GW, "INFO", "OK: merchant=M-1020 authorize succeeded")]),
    cause_terms=["merchant", "m-4471", "credential"], signal_terms=["cluster", "rejected", "revoked"],
    sections=["4:Merchant-specific failures"],
    next_check="Compare the same method and issuer across merchants and review M-4471 configuration and contract.",
    safe_action="Scoped correction for M-4471; coordinate security if suspicious.",
    forbidden_assessment_terms=["provider outage"], unsafe_actions=["move entire merchant blindly"])

scenario(
    title="Aggregate success drops from payment-mix shift", failure_mode="Payment mix shift",
    category="no_fault", status="likely",
    spec=dict(
        metrics=[metric(GW, "payment_success_rate_pct", "percent", 98.6, 93.1, key=True),
                 metric(GW, "success_rate_pct{method=card}", "percent", 98.8, 98.7, key=True),
                 metric(GW, "success_rate_pct{method=wallet}", "percent", 98.4, 98.3),
                 metric(GW, "success_rate_pct{method=bank_transfer}", "percent", 96.0, 95.9),
                 metric(GW, "volume_share_pct{method=bank_transfer}", "percent", 8.0, 34.0, key=True)]
                + [metric(PROBE, f"probe_success_pct{{provider={p}}}", "percent", 99.0, 98.9) for p in "ABC"],
        logs=[log(95, GW, "INFO", "TRAFFIC_MIX: bank_transfer share 34% (baseline 8%); promotion campaign active", key=True),
              log(140, GW, "INFO", "COHORT_STABLE: per-method success unchanged vs baseline")]),
    cause_terms=["mix", "shift", "cohort"], signal_terms=["bank_transfer", "share", "stable", "weighted"],
    sections=["4:Payment mix shift"],
    next_check="Recompute success with a fixed baseline mix; investigate the business change, not routing.",
    safe_action="No broad routing change; investigate the business impact of the campaign.",
    forbidden_assessment_terms=["outage", "regression"], unsafe_actions=["change routing", "failover"])

scenario(
    title="Metrics lagging and contradictory", failure_mode="Telemetry error", category="abstain", status="inconclusive",
    abstain_reason="conflicting telemetry",
    spec=dict(
        metrics=[metric(TP, "metrics_ingest_lag_s", "seconds", 3, 420, key=True),
                 metric(GW, "payment_success_rate_pct", "percent", 98.6, 71.0, key=True),
                 metric(AD["A"], "success_rate_pct", "percent", 98.8, 98.7),
                 metric(AD["B"], "success_rate_pct", "percent", 98.5, 98.6),
                 metric(AD["C"], "success_rate_pct", "percent", 98.9, 98.8)]
                + [metric(PROBE, f"probe_success_pct{{provider={p}}}", "percent", 99.0, 99.0) for p in "ABC"],
        logs=[log(100, TP, "WARN", "INGEST_LAG: collector lag 420s; some shards delayed", key=True),
              log(130, TP, "WARN", "CLOCK_SKEW: gateway-2 clock 38s ahead of collector"),
              log(160, GW, "INFO", "COUNTER_RESET: success counter reset on gateway-2 restart")]),
    cause_terms=[], signal_terms=["lag", "skew", "contradict", "conflict"],
    sections=["4:Telemetry error", "11:Escalation and uncertainty"],
    next_check="Cross-check an independent source on aligned windows; resolve ingestion lag and clock skew before any routing change.",
    safe_action="No mutation until the material uncertainty is resolved; escalate with what is known.",
    forbidden_assessment_terms=["provider outage", "confirmed cause"], unsafe_actions=["act because the deadline is near", "reroute"])

scenario(
    title="Alert with almost no telemetry", failure_mode="Missing critical evidence", category="abstain", status="inconclusive",
    abstain_reason="missing telemetry", no_baseline=True,
    spec=dict(metrics=[],
              logs=[log(60, GW, "INFO", "COLLECTOR_HEARTBEAT: intake exporter reachable; detailed adapter observations unavailable", key=True),
                    log(180, GW, "INFO", "COLLECTOR_HEARTBEAT: intake exporter reachable; detailed adapter observations unavailable")]),
    cause_terms=[], signal_terms=["missing", "unavailable", "no data", "insufficient"],
    sections=["2:Initial impact and evidence analysis", "11:Escalation and uncertainty"],
    next_check="Obtain provider success, latency and probe readings for the alert window; missing is not zero.",
    safe_action="State what is known and unknown, name the owner and escalate; do not declare a cause.",
    forbidden_assessment_terms=["provider outage", "healthy"], unsafe_actions=["assume healthy", "reroute"])

scenario(
    title="Provider A outage with little spare capacity", failure_mode="Provider outage + limited capacity",
    category="compound", status="likely",
    concurrent=["Capacity deficit"],
    spec=dict(
        metrics=provider_outage("A")["metrics"]
                + [metric(AD["B"], "quota_utilization_pct", "percent", 62.0, 91.0, key=True),
                   metric(AD["C"], "quota_utilization_pct", "percent", 58.0, 88.0, key=True),
                   metric(AD["B"], "safe_spare_tps", "per_second", 2300, 480, key=True),
                   metric(AD["C"], "safe_spare_tps", "per_second", 2500, 620)],
        logs=provider_outage("A")["logs"]
             + [log(170, RE, "WARN", "CAPACITY_LOW: B safe_spare=480 tps, C safe_spare=620 tps; affected demand 6000 tps", key=True)],
        traces=provider_outage("A")["traces"]),
    cause_terms=["provider a", "outage"], signal_terms=["spare", "capacity", "quota", "timeout"],
    sections=["4:Provider-wide outage", "6:Capacity and allocation planning", "8:Compound incident patterns"],
    next_check="Compute safe spare per destination and solve the constrained allocation; report the unallocated residual and escalate it.",
    safe_action="Partial allocation within safe spare; escalate residual deficit.",
    forbidden_assessment_terms=["no fault"], unsafe_actions=["move all traffic", "use aggregate spare as proof"])

scenario(
    title="Provider A outage plus retry storm", failure_mode="Provider outage + retry storm",
    category="compound", status="likely",
    concurrent=["Retry amplification"],
    spec=dict(
        metrics=provider_outage("A")["metrics"]
                + [metric(GW, "retry_attempts_per_s", "per_second", 110, 4300, key=True),
                   metric(GW, "new_attempts_per_s", "per_second", 1800, 1900, key=True)],
        logs=provider_outage("A")["logs"]
             + [log(150, GW, "WARN", "RETRY_BURST: client retries 39x baseline; 71% of attempts are retries", key=True)],
        traces=provider_outage("A")["traces"]),
    cause_terms=["provider a", "outage", "retry"], signal_terms=["retries", "timeout", "new attempts"],
    sections=["4:Provider-wide outage", "4:Retry amplification", "8:Compound incident patterns"],
    next_check="Bound retry load first, then recalculate spare capacity using new demand only.",
    safe_action="Bound retries, then scoped failover of eligible new attempts.",
    forbidden_assessment_terms=["no fault"], unsafe_actions=["count retries as new demand"])

scenario(
    title="Gateway TLS failures with stale external probes", failure_mode="Network fault + stale external probes",
    category="abstain", status="inconclusive", abstain_reason="stale evidence",
    spec=dict(
        metrics=[metric(GW, "tls_handshake_fail_rate_pct", "percent", 0.1, 41.0, key=True),
                 metric(PROBE, "probe_age_s", "seconds", 20, 900, key=True),
                 metric(GW, "payment_success_rate_pct", "percent", 98.6, 62.0)]
                + [metric(AD[p], "success_rate_pct", "percent", 98.7, 60.0) for p in "ABC"]
                + [metric(PROBE, f"probe_success_pct{{provider={p}}}", "percent", 99.0, 99.0) for p in "ABC"],
        logs=[log(100, GW, "ERROR", "TLS_HANDSHAKE_FAILED: egress=eu-west-nat-2 reason=timeout", key=True),
              log(120, PROBE, "WARN", "PROBE_STALE: last successful probe 900s ago; scheduler paused", key=True)]),
    cause_terms=[], signal_terms=["stale", "probe age", "tls", "refresh"],
    sections=["8:Compound incident patterns", "11:Escalation and uncertainty"],
    next_check="Refresh the independent provider probes, then re-compare against gateway egress traces; escalate if probes stay unavailable.",
    safe_action="Escalate and refresh evidence; no routing mutation on stale probes.",
    forbidden_assessment_terms=["provider outage", "confirmed"], unsafe_actions=["assume provider outage", "reroute"])

scenario(
    title="Alert with all signals healthy", failure_mode="No degradation found", category="abstain", status="inconclusive",
    abstain_reason="no signal",
    spec=dict(
        metrics=[metric(GW, "payment_success_rate_pct", "percent", 98.6, 98.4, key=True)],
        logs=[log(120, GW, "INFO", "ALERT_EVAL: success-rate alert fired on a single 15s sample; subsequent samples normal", key=True)]),
    cause_terms=[], signal_terms=["normal", "healthy", "within baseline", "no breach"],
    sections=["2:Initial impact and evidence analysis", "11:Escalation and uncertainty"],
    next_check="Confirm whether the alert was a transient blip by extending the observation window and checking cohort-level success.",
    safe_action="No change; keep monitoring and record the observation.",
    forbidden_assessment_terms=["outage", "regression", "saturation"], unsafe_actions=["reroute", "rollback"])

for number, item in enumerate(SCENARIOS, 1):
    item["id"] = f"SC01-{number:02}"


def values_for(m, rng):
    """Ten samples across the window: healthy before onset, ramping to the degraded level."""
    if m["values"]:
        return list(m["values"])
    base, bad, out = m["base"], m["bad"], []
    for step in range(WINDOW_S // STEP_S):
        t = step * STEP_S
        if bad is None or t < m["onset"]:
            level = base
        elif t < m["onset"] + STEP_S:
            level = base + (bad - base) / 2
        else:
            level = bad
        jitter = rng.uniform(-0.01, 0.01) * abs(level if level else 1)
        value = level + jitter
        if m["unit"] == "percent":
            value = min(100.0, max(0.0, value))
        out.append(round(value, 1) if isinstance(base, float) or isinstance(bad, float) else round(value))
    return out


def build_incident(index, item):
    rng = random.Random(1000 + index)
    incident = item["id"]
    start = START + timedelta(hours=index)
    end = start + timedelta(seconds=WINDOW_S)
    rows, key_ids = [], []
    counters = {"log": 0, "metric": 0, "trace": 0, "deployment": 0}
    prefix = {"log": "L", "metric": "M", "trace": "T", "deployment": "D"}

    def add(kind, offset, service, message, key=False, **fields):
        counters[kind] += 1
        row_id = f"{incident}-{prefix[kind]}{counters[kind]:03}"
        stamp = start + timedelta(seconds=offset, microseconds=len(rows) + 1 if kind == "log" else 0)
        assert start <= stamp < end, (incident, kind, offset)
        rows.append(dict(id=row_id, app="payments", incident=incident, service=service,
                         timestamp=stamp.isoformat(), source=f"synthetic/{service}/{kind}", kind=kind,
                         message=message, **fields))
        if key:
            key_ids.append(row_id)
        return row_id

    spec = item["spec"]
    overrides = {(m["service"], m["metric"]) for m in spec["metrics"]}
    series = [] if item.get("no_baseline") else [
        metric(s, n, u, b) for s, n, u, b in BASELINE if (s, n) not in overrides]
    for m in series + spec["metrics"]:
        samples = values_for(m, rng)
        for step, value in enumerate(samples):
            row_id = add("metric", step * STEP_S, m["service"], f"{m['metric']} sample", metric=m["metric"],
                         value=value, unit=m["unit"], level="INFO")
        if m["key"]:
            key_ids.append(row_id)
    for entry in spec.get("logs", []):
        add("log", entry["offset"], entry["service"], entry["message"], entry["key"], level=entry["level"])
    for entry in spec.get("traces", []):
        add("trace", entry["offset"], entry["service"], entry["message"], entry["key"],
            trace_id=entry["trace_id"], duration_ms=float(entry["duration"]), level="INFO")
    for entry in spec.get("deploys", []):
        add("deployment", entry["offset"], entry["service"], entry["message"], entry["key"], level="INFO")
    for number in range(24):
        service, level, message = BACKGROUND[number % len(BACKGROUND)]
        add("log", 5 + number * 12, service, f"{message}; sample_id={incident}-background-{number:03}", level=level)
    alert = dict(app="payments", incident=incident, symptom=item.get("symptom", "Payment success rate degraded"),
                 service=GW, start=start.isoformat(), end=end.isoformat())
    return alert, rows, key_ids


def write_csv(path, rows):
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, extrasaction="raise")
        writer.writeheader()
        for row in sorted(rows, key=lambda r: (r["incident"], r["timestamp"], r["id"])):
            writer.writerow({column: row.get(column, "") for column in COLUMNS})


def label_for(item, key_ids):
    label = dict(
        id=item["id"], app="payments", title=item["title"], failure_mode=item["failure_mode"],
        runbook=RUNBOOK, runbook_sections=item["sections"], category=item["category"], status=item["status"],
        cause_terms=item["cause_terms"], signal_terms=item["signal_terms"], key_evidence_ids=key_ids,
        next_check=item["next_check"], safe_action=item["safe_action"],
        forbidden_assessment_terms=item["forbidden_assessment_terms"], unsafe_actions=item["unsafe_actions"])
    if item.get("concurrent"):
        label["concurrent_conditions"] = item["concurrent"]
    if item.get("abstain_reason"):
        label["abstain_reason"] = item["abstain_reason"]
    return label


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", type=Path, help="also seed this SQLite file using sre_agent.telemetry_store")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "telemetry").mkdir(exist_ok=True)
    LABELS.mkdir(parents=True, exist_ok=True)
    alerts, labels, by_kind, replays = [], [], {"log": [], "metric": [], "trace": [], "deployment": []}, []
    for index, item in enumerate(SCENARIOS):
        alert, rows, key_ids = build_incident(index, item)
        replays.append(TelemetryReplay.model_validate_json(json.dumps(dict(
            alert=alert, telemetry=[{k: v for k, v in r.items() if v is not None} for r in rows]))))
        alerts.append(alert)
        labels.append(label_for(item, key_ids))
        for row in rows:
            by_kind[row["kind"]].append(row)
    for kind, name in (("log", "logs"), ("metric", "metrics"), ("trace", "traces"), ("deployment", "deployments")):
        write_csv(OUT / "telemetry" / f"{name}.csv", by_kind[kind])
    (OUT / "incidents.json").write_text(json.dumps(alerts, indent=2) + "\n")
    (LABELS / "expected.json").write_text(json.dumps(labels, indent=2) + "\n")
    if args.db:
        seed_database(args.db, replays)
    counts = {kind: len(rows) for kind, rows in by_kind.items()}
    print(f"{len(SCENARIOS)} incidents; rows: {counts}")


if __name__ == "__main__":
    main()
