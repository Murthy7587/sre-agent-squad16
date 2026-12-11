"""Build MCP replays from recorded samples in the half-open UTC alert window."""
from collections import defaultdict
from datetime import datetime
import json
from math import ceil
from pathlib import Path

HERE = Path(__file__).resolve().parent


def build():
    windows = json.loads((HERE / "windows.json").read_text())
    samples = defaultdict(list)
    for line in (HERE / "samples.jsonl").read_text().splitlines():
        row = json.loads(line)
        samples[row["incident"], row["app"], row["metric"]].append(
            (datetime.fromisoformat(row["time"]), row["value"]))
    for window in windows:
        alert = window["alert"]
        start, end = map(datetime.fromisoformat, (window["start"], window["end"]))
        profile = HERE.parents[1] / "profiles" / (alert["app"] + ".json")
        evidence = []
        for probe in json.loads(profile.read_text())["probes"]:
            metric = probe["metric"]
            observations = sorted((t, v) for t, v in samples[alert["incident"], alert["app"], metric]
                                  if start <= t < end)
            if not observations:
                continue
            if metric.endswith("_p95_ms"):
                values = sorted(v for _, v in observations)
                value = values[ceil(.95 * len(values)) - 1]
                method = "nearest-rank-p95"
            else:
                value = observations[-1][1]
                method = "last-gauge"
            evidence.append(dict(app=alert["app"], incident=alert["incident"], metric=metric,
                                 id=f"{alert['incident']}-{metric}", value=value,
                                 source=f"synthetic-window/{method}/{window['start']}/{window['end']}"))
        path = HERE / "telemetry" / (alert["incident"] + ".json")
        path.write_text(json.dumps(dict(alert=alert, evidence=evidence), indent=2) + "\n")


if __name__ == "__main__":
    build()
