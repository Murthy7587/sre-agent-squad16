"""Local incident demo. Run from the source checkout."""
import argparse
import asyncio
import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .contracts import AppProfile
from .core import investigate
from .investigation import investigate_evidence
from .mcp_client import connect
from .memory import IncidentMemory
from .planner import DeterministicPlanner, OpenAICompatibleCompletion
from .rag import retrieve
from .telemetry import TelemetryReplay, load_replay
from .tracing import RunTrace

ROOT = Path(__file__).resolve().parents[1]


def catalog():
    cases = {}
    for suite, folder in [("Payments evidence (LLM)", "fixtures/evidence"),
                          ("Development", "evaluation/telemetry"),
                          ("Window", "evaluation/windows/telemetry"),
                          ("Matrix", "evaluation/matrix/telemetry")]:
        for path in sorted((ROOT / folder).glob("*.json")):
            alert = json.loads(path.read_text())["alert"]
            cases[path.stem] = dict(**alert, suite=suite, path=path)
    return cases


async def run_case(case, symptom, budget, emit, database=None):
    path = case["path"]
    replay = load_replay(path)
    alert = replay.alert.model_copy(update={"symptom": symptom})
    profile = AppProfile.model_validate_json((ROOT / "profiles" / (alert.app + ".json")).read_bytes())
    emit("Intake", f"Accepted {alert.incident} for {alert.app}.")
    if isinstance(replay, TelemetryReplay):
        complete = OpenAICompatibleCompletion()

        def trace_event(event):
            operation = event["operation"]
            if "error_type" in event:
                emit("Activity", f"{operation} failed ({event['error_type']}).")
                return
            if operation.startswith("mcp."):
                emit("MCP", f"{operation}: queried SQLite; collected {event.get('observations', 0)} records.")
            elif operation == "runbook.retrieve":
                emit("Runbook lookup", "Retrieved " + ", ".join(event["section_ids"]))
            else:
                emit("LLM diagnosis", f"Model analysis completed in {event['elapsed_ms']:g} ms.")

        emit("Collection", "Code will read logs, traces, metrics and deployment events through MCP.")
        async with connect(path, telemetry=True, database=database) as read:
            brief = await investigate_evidence(
                profile, alert, read, complete, budget, run_trace=RunTrace(trace_event),
            )
        for section in brief.runbooks:
            emit("Runbook lookup", section.title, section=section.model_dump())
        notes = [brief.rationale, f"Confidence: {brief.confidence}",
                 "Evidence citations: " + ", ".join(brief.citations),
                 "Runbook citations: " + ", ".join(brief.runbook_citations)]
        notes.extend(f"Alternative: {row.cause}. {row.reason}" for row in brief.alternatives)
        notes.extend(f"Evidence gap: {gap}" for gap in brief.gaps)
        emit("Complete", brief.assessment, status=brief.status, notes=notes,
             next_check=" ".join(brief.next_checks), brief=brief.model_dump(mode="json"))
        return
    emit("Runbook lookup", "Retrieving the application triage section by ID.")
    chunks = (json.loads(line) for line in (ROOT / "runbooks/chunks.jsonl").read_text().splitlines())
    section = next(c for c in chunks if c["section_id"] == f"RB-{alert.app.upper()}-01/triage")
    emit("Runbook lookup", section["title"], section=section)
    emit("MCP", "Connecting to the local read-only telemetry server.")

    class Planner(DeterministicPlanner):
        async def choose(self, alert, remaining, evidence):
            metric = await super().choose(alert, remaining, evidence)
            emit("Planner", f"Selected {metric} from the remaining approved probes.")
            return metric

    class Memory(IncidentMemory):
        def record(self, row):
            super().record(row)
            emit("Memory", f"Recorded observation {row.id} for this incident.")

    async with connect(path) as tool:
        async def read(alert, metric):
            emit("MCP", f"Calling read_metric for {metric}.")
            rows = await tool(alert, metric)
            emit("MCP", f"Received {len(rows)} observation(s) for {metric}.")
            return rows

        brief = await investigate(profile, alert, read, budget, planner=Planner(),
                                  lookup=retrieve, memory=Memory())
    notes = []
    thresholds = {p.metric: p.above for p in profile.probes}
    for row in brief.evidence:
        name = row.metric.replace("_", " ")
        threshold = thresholds[row.metric]
        relation = "above" if row.value > threshold else "at or below"
        notes.append(f"{name}: {row.value:g}, {relation} the threshold of {threshold:g} ({row.id}).")
    if brief.status == "supported":
        summary = f"The readings support {brief.assessment.lower()}."
    elif "tool budget exhausted" in brief.gaps:
        summary = "The read budget ran out before the agent could check every candidate cause."
    elif any("expected one observation" in g for g in brief.gaps):
        summary = "At least one check returned missing or ambiguous data. The agent could not establish a single cause."
    else:
        count = sum(r.value > thresholds[r.metric] for r in brief.evidence)
        summary = ("Several readings exceeded their thresholds. These measurements cannot isolate one cause."
                   if count else "No reading exceeded its threshold. The cause remains open.")
    if "tool budget exhausted" in brief.gaps:
        next_check = "Increase the read budget and rerun the incident to check the remaining probe."
    elif any("expected one observation" in gap for gap in brief.gaps):
        metric = next(gap.split(":")[0] for gap in brief.gaps if "expected one observation" in gap)
        next_check = f"Check the source for {metric} and confirm it returned one reading inside this incident window."
    elif brief.status == "supported":
        next_check = "Compare the elevated metric with its readings immediately before and after the alert to see how long the breach lasted."
    else:
        next_check = "Review the time-aligned measurements around the alert for a short spike or a sequence of changes."
    emit("Complete", summary, status=brief.status, notes=notes, next_check=next_check,
         brief=brief.model_dump())


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/":
            data = (ROOT / "demo/index.html").read_bytes()
            mime = "text/html; charset=utf-8"
        elif path == "/cases":
            data = json.dumps([{k:v for k,v in c.items() if k != "path"}
                               for c in self.server.cases.values()]).encode()
            mime = "application/json"
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if self.path != "/investigate":
            return self.send_error(404)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                raise ValueError()
            req = json.loads(self.rfile.read(length))
            case = self.server.cases[req["id"]]
            symptom, budget = req["symptom"], req["budget"]
            if not isinstance(symptom, str) or not 0 < len(symptom.strip()) <= 500:
                raise ValueError()
            if type(budget) is not int or not 1 <= budget <= 16:
                raise ValueError()
        except (ValueError, KeyError, TypeError):
            return self.send_error(400, "Invalid incident, symptom or budget")
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()

        def emit(stage, message, **extra):
            line = json.dumps(dict(stage=stage, message=message, **extra))
            self.wfile.write((line + "\n").encode())
            self.wfile.flush()
        try:
            asyncio.run(run_case(case, symptom.strip(), budget, emit, database=self.server.database))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            logging.exception("Demo investigation failed")
            emit("Error", f"Investigation failed: {exc}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--database", type=Path, help="read evidence demos from a SQLite database")
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.cases = catalog()
    server.database = args.database
    print(f"Open http://127.0.0.1:{server.server_port}", flush=True)
    with server:
        server.serve_forever()


if __name__ == "__main__":
    main()
