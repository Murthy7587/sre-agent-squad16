"""Convert the supplied replay pack into the project's scoped telemetry contract."""
import csv
import json
import re
from datetime import timedelta, timezone
from pathlib import Path

from sre_agent.telemetry import load_replay
from sre_agent.telemetry_store import seed_database


ROOT = Path(__file__).resolve().parent
EVIDENCE = ROOT.parent / "evidence"
MAX_LOGS = 180
MAX_TRACES = 80
SEARCH_SIGNALS = {
    "00": "triage impact evidence changes dependencies",
    "01": "deployment v2.15.0 mcc_null_pointer rollback version",
    "02": "consumer lag partition poison 881204 dlq offset debited pending",
    "03": "bankb bank_timeout bank outage version comparison",
    "04": "database pool settlement report job db_activity cancel query",
    "05": "redis failover idempotency key duplicate debit retry",
    "06": "traffic surge cpu pod limit autoscaler non_critical_apis scale",
}


def parse_time(value):
    from datetime import datetime
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path):
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def read_csv(path):
    with path.open(encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def compact_records(records, limit):
    important = [
        row for row in records
        if str(row.get("level", "")).upper() in {"ERROR", "WARN"}
        or row.get("error_code")
        or row.get("success") is False
        or row.get("status") in {"failed", "pending", "unknown"}
        or row.get("duplicate")
    ]
    selected = important[:limit]
    if len(selected) < limit:
        for row in records:
            if row not in selected:
                selected.append(row)
                if len(selected) == limit:
                    break
    return selected


def build_runbooks():
    chunks = []
    for path in sorted((ROOT / "runbooks").glob("*.md")):
        document = path.read_text(encoding="utf-8")
        number = path.stem.split("_", 1)[0]
        title, _, body = document.partition("\n")
        title = title.removeprefix("# ").strip()
        first, *sections = re.split(r"^## ", body, flags=re.MULTILINE)
        chunks.append(
            f"## {title} overview\n"
            f"Section ID: REPLAY-RB-{number}\n"
            f"Search signals: {SEARCH_SIGNALS[number]}\n"
            f"{first.strip() or 'Use the scenario sections below with the global triage guardrails.'}"
        )
        for index, chunk in enumerate(sections, 1):
            heading, _, section_body = chunk.partition("\n")
            chunks.append(
                f"## {title} — {heading}\n"
                f"Section ID: REPLAY-RB-{number}-{index:02}\n"
                f"{section_body.strip()}"
            )
    destination = (
        EVIDENCE.parents[1]
        / "sre_agent"
        / "prompt_registry"
        / "runbooks"
        / "payment-replay.md"
    )
    destination.write_text(
        "# Payment incident replay runbooks\n\n"
        "Version: 1.0\n\n"
        "Always apply the triage guardrails before a scenario-specific runbook.\n\n"
        + "\n\n".join(chunks)
        + "\n",
        encoding="utf-8",
    )


def build_case(folder):
    ticket = read_json(folder / "icm_ticket.json")
    incident_id = ticket["id"]
    created = parse_time(ticket["created_at"])
    rows = []
    counter = 0

    def add(kind, service, message, timestamp, **fields):
        nonlocal counter
        counter += 1
        rows.append({
            "id": f"{incident_id}-E{counter:04}",
            "app": "payment-replay",
            "incident": incident_id,
            "service": service,
            "timestamp": parse_time(str(timestamp)).astimezone(timezone.utc).isoformat(),
            "source": fields.pop("source", f"replay/{service}/{kind}"),
            "kind": kind,
            "message": message,
            **fields,
        })

    metric_paths = list(folder.glob("*.csv"))
    timestamps = [created]
    for path in metric_paths:
        records = read_csv(path)
        for row in records:
            if row.get("timestamp"):
                timestamps.append(parse_time(row["timestamp"]))
        for row in records[-12:]:
            timestamp = row.get("timestamp") or created.isoformat()
            add("log", "payment-service", f"{path.name}: {json.dumps(row)}",
                timestamp, level="INFO", source=f"replay/{path.name}")
        latest = records[-1] if records else {}
        numeric = [
            (key, value) for key, value in latest.items()
            if key != "timestamp" and value not in {"", None}
        ]
        for index, (metric, value) in enumerate(numeric[:8]):
            try:
                number = float(value)
            except ValueError:
                continue
            add(
                "metric", "payment-service",
                f"Latest {metric} from {path.name}: {value}.",
                latest.get("timestamp") or created.isoformat(),
                metric=metric, value=number, unit=(
                    "percent" if "pct" in metric or "percent" in metric
                    else "ms" if "latency" in metric or metric.endswith("_ms")
                    else "count"
                ),
                source=f"replay/{path.name}",
            )

    log_path = folder / "logs.jsonl"
    if log_path.exists():
        logs = read_jsonl(log_path)
        for row in compact_records(logs, MAX_LOGS):
            timestamp = row.get("timestamp") or row.get("observed_at") or created.isoformat()
            timestamps.append(parse_time(timestamp))
            service = row.get("service") or row.get("app") or "payment-service"
            message = row.get("message") or json.dumps(row, sort_keys=True)
            add(
                "log", service, message, timestamp,
                level=str(row.get("level", "INFO")).upper(),
                source="replay/logs.jsonl",
                trace_id=row.get("trace_id"),
            )

    traces_path = folder / "traces.json"
    if traces_path.exists():
        traces = read_json(traces_path)
        traces = traces if isinstance(traces, list) else [traces]
        for trace in traces[:MAX_TRACES]:
            timestamp = trace.get("timestamp") or created.isoformat()
            add(
                "trace", trace.get("service", "payment-service"),
                json.dumps(trace, sort_keys=True), timestamp,
                source="replay/traces.json",
                trace_id=trace.get("trace_id") or trace.get("id") or ticket.get("id"),
                duration_ms=trace.get("duration_ms")
                or sum(span.get("duration_ms", 0) for span in trace.get("spans", [])),
            )

    for name in ("changes.json", "pod_status.json", "capacity.json",
                 "redis_events.json", "consumer_config.json", "db_activity.json",
                 "message_881204.json"):
        path = folder / name
        if not path.exists():
            continue
        value = read_json(path)
        entries = value if isinstance(value, list) else [value]
        for entry in entries[:40]:
            timestamp = (
                entry.get("time") or entry.get("timestamp")
                or entry.get("captured_at") or created.isoformat()
            )
            add(
                "deployment",
                entry.get("service") or ticket.get("service") or "payment-service",
                f"{name}: {json.dumps(entry, sort_keys=True)}",
                timestamp,
                source=f"replay/{name}",
            )

    transaction_path = folder / "transactions.csv"
    if transaction_path.exists():
        transactions = read_csv(transaction_path)
        selected = compact_records(transactions, 80)
        for row in selected:
            add(
                "log", "payments",
                "Transaction state: " + json.dumps(row, sort_keys=True),
                row.get("timestamp") or created.isoformat(),
                source="replay/transactions.csv",
                level="WARN" if row.get("status") in {"pending", "duplicate", "unknown"} else "INFO",
            )

    start = min(timestamps) - timedelta(seconds=1)
    end = max(timestamps) + timedelta(minutes=2)
    log_rows = [row for row in rows if row["kind"] == "log"]
    if len(log_rows) > MAX_LOGS:
        important = [row for row in log_rows if row["level"] in {"ERROR", "WARN"}]
        selected = important[:MAX_LOGS]
        if len(selected) < MAX_LOGS:
            for row in reversed(log_rows):
                if row not in selected:
                    selected.append(row)
                    if len(selected) == MAX_LOGS:
                        break
        selected_ids = {row["id"] for row in selected}
        rows = [
            row for row in rows
            if row["kind"] != "log" or row["id"] in selected_ids
        ]

    replay = {
        "alert": {
            "app": "payment-replay",
            "incident": incident_id,
            "service": ticket.get("service", "payment-service"),
            "symptom": ticket["description"] if ticket.get("description") else ticket["title"],
            "start": start.isoformat(),
            "end": end.isoformat(),
        },
        "telemetry": sorted(rows, key=lambda row: (row["timestamp"], row["id"])),
    }
    target = EVIDENCE / f"{incident_id}.json"
    target.write_text(json.dumps(replay, indent=2) + "\n", encoding="utf-8")
    return target, ticket


def main():
    build_runbooks()
    targets, catalog = [], []
    for folder in sorted((ROOT / "incidents").iterdir()):
        if folder.is_dir():
            target, ticket = build_case(folder)
            targets.append(target)
            catalog.append(ticket)
    (ROOT / "icms.json").write_text(
        json.dumps(catalog, indent=2) + "\n", encoding="utf-8",
    )
    legacy = [load_replay(path) for path in sorted(EVIDENCE.glob("P*.json"))]
    replays = legacy + [load_replay(path) for path in targets]
    seed_database(EVIDENCE / "telemetry.db", replays)
    print(
        f"Built {len(targets)} replay ICMs and {sum(len(load_replay(path).telemetry) for path in targets)} "
        f"active records; database includes {len(replays)} replays."
    )


if __name__ == "__main__":
    main()
