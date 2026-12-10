"""Rebuild the synthetic payments evidence demos. No production data or labels."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sre_agent.telemetry import load_replay
from sre_agent.telemetry_store import seed_database


ROOT = Path(__file__).resolve().parent
START = datetime(2026, 12, 10, 3, 0, tzinfo=timezone.utc)


def build(incident, scenario):
    rows = []

    def add(suffix, kind, seconds, service, message, **fields):
        rows.append(dict(
            id=f"{incident}-{suffix}", app="payments", incident=incident,
            service=service, timestamp=(START + timedelta(seconds=seconds)).isoformat(),
            source=f"synthetic/{service}/{kind}", kind=kind, message=message, **fields,
        ))

    if scenario != "sparse":
        for index in range(12):
            add(f"N{index:03}", "log", index * 10, "payments-api",
                "Request accepted; request validation completed; routing authorization to payment-gateway.")
        if scenario == "processor":
            for index in range(60):
                add(f"L{index:03}", "log", 25 + index, "processor-adapter",
                    "UPSTREAM_TIMEOUT: processor.authorize exceeded 1200 ms; retry_attempt=2. "
                    "TimeoutException: payment-processor did not respond before request deadline.\n"
                    "  at ProcessorClient.AuthorizeAsync(request, cancellationToken)\n"
                    "  at RetryPolicy.ExecuteAsync(operation)\n"
                    "The outbound request was dispatched; the response deadline expired.", level="ERROR")
            add("T001", "trace", 24, "processor-adapter",
                "processor.authorize ERROR deadline_exceeded; dispatched upstream, no response in 1200 ms.",
                trace_id="trace-pay-001", duration_ms=1200)
            add("T002", "trace", 28, "payment-gateway",
                "gateway.dispatch waited 8 ms; child processor.authorize timed out; retry scheduled.",
                trace_id="trace-pay-001", duration_ms=1240)
            add("D001", "deployment", 5, "payments-api",
                "payments-api deployment v2.4.0 changed request logging only; no gateway or adapter settings changed.")
            add("L080", "log", 105, "payment-gateway",
                "RETRY_BACKLOG: queue grew after upstream timeout burst; pending authorization retries=150.", level="WARN")
        else:
            add("D001", "deployment", 20, "payment-gateway",
                "Gateway configuration rollout v3.8.1: connection_limit changed from 128 to 8. "
                "No processor endpoint or retry setting changed.")
            for index in range(60):
                add(f"L{index:03}", "log", 25 + index, "payment-gateway",
                    "POOL_ACQUIRE_TIMEOUT: waiting_connections=172 active_connections=8 connection_limit=8. "
                    "Request deadline expired before outbound dispatch.\n"
                    "  at ConnectionPool.AcquireAsync(cancellationToken)\n"
                    "  at GatewayDispatcher.SendAsync(request)\n"
                    "No processor socket acquired for this request.", level="ERROR")
            add("T001", "trace", 45, "payment-gateway",
                "gateway.dispatch ERROR: gateway-pool-wait=1100 ms; request expired before processor dispatch.",
                trace_id="trace-pay-002", duration_ms=1100)
            add("T002", "trace", 50, "processor-adapter",
                "processor.authorize OK for a dispatched request: response 200 in 142 ms.",
                trace_id="trace-pay-003", duration_ms=142)
            add("T003", "trace", 7, "processor-adapter",
                "processor.authorize completed in 1400 ms before configuration rollout; isolated slow request.",
                trace_id="trace-pay-000", duration_ms=1400)
    else:
        add("L000", "log", 45, "payments-api",
            "Authorization returned HTTP 504. Gateway detail unavailable; adapter log export interrupted.",
            level="ERROR")

    add("M001", "metric", 10, "payment-gateway", "Gateway queue before degradation.",
        metric="gateway_queue_depth", value=18, unit="requests")
    add("M002", "metric", 150, "payment-gateway", "Gateway queue after degradation.",
        metric="gateway_queue_depth", value=180, unit="requests")
    add("M003", "metric", 150, "processor-adapter",
        "Incident-window processor p95 aggregate; spans are needed to identify which requests were delayed.",
        metric="processor_p95_ms", value=1400, unit="ms")

    # Distractors deliberately exercise application, incident, service and time filtering.
    add("X-END", "log", 300, "processor-adapter", "TLS_HANDSHAKE_FAILED at next window boundary.", level="ERROR")
    add("X-OLD", "log", -10, "processor-adapter", "NameResolutionFailure before the incident window.", level="ERROR")
    add("X-OTHER", "log", 35, "processor-adapter", "Unrelated incident: certificate expired.", level="ERROR")
    rows[-1]["incident"] = "unrelated-incident"
    add("X-APP", "log", 35, "processor-adapter", "Orders failure: certificate expired.", level="ERROR")
    rows[-1]["app"] = "orders"
    add("X-SERVICE", "log", 35, "unrelated-service", "Unapproved service has DNS errors.", level="ERROR")
    replay = dict(alert=dict(
        app="payments", incident=incident, service="payments-api",
        symptom="Payment authorizations return HTTP 504; gateway queue and processor p95 are elevated.",
        start=START.isoformat(), end=(START + timedelta(minutes=5)).isoformat(),
    ), telemetry=rows)
    (ROOT / f"{incident}.json").write_text(json.dumps(replay, indent=2) + "\n", encoding="utf-8")


def main():
    for incident, scenario in [("P01", "processor"), ("P02", "pool"), ("P03", "sparse")]:
        build(incident, scenario)
    seed_database(ROOT / "telemetry.db", [load_replay(ROOT / f"{incident}.json")
                                        for incident in ["P01", "P02", "P03"]])
    print("Built P01, P02 and P03 replays and telemetry.db (logs, traces, metrics, deployments).")


if __name__ == "__main__":
    main()
