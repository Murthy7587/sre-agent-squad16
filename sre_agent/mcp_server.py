import argparse
from pathlib import Path
from mcp.server.fastmcp import FastMCP
from .telemetry import TelemetryReplay, load_replay
from .telemetry_store import TelemetryStore


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("replay", type=Path)
    parser.add_argument("--database", type=Path)
    args = parser.parse_args()
    replay = load_replay(args.replay)
    server = FastMCP("synthetic-incident-evidence")

    if isinstance(replay, TelemetryReplay):
        store = TelemetryStore(path=args.database, replay=replay)

        @server.tool()
        def read_logs(app: str, incident: str, services: list[str], start: str, end: str) -> dict:
            """Query SQLite logs for the incident, services and half-open UTC window."""
            return store.query("log", app, incident, services, start, end)

        @server.tool()
        def read_traces(app: str, incident: str, services: list[str], start: str, end: str) -> dict:
            """Query SQLite traces for request spans in the incident window."""
            return store.query("trace", app, incident, services, start, end)

        @server.tool()
        def read_metrics(app: str, incident: str, services: list[str], start: str, end: str) -> dict:
            """Query timestamped SQLite metrics in the incident window."""
            return store.query("metric", app, incident, services, start, end)

        @server.tool()
        def read_deployments(app: str, incident: str, services: list[str], start: str, end: str) -> dict:
            """Query SQLite deployments and configuration events in the incident window."""
            return store.query("deployment", app, incident, services, start, end)
    else:
        @server.tool()
        def read_metric(app: str, incident: str, metric: str) -> dict:
            """Read a synthetic observation scoped to the requested incident."""
            rows = [e.model_dump() for e in replay.evidence
                    if (e.app, e.incident, e.metric) == (app, incident, metric)]
            return {"observations": rows}

    try:
        server.run(transport="stdio")
    finally:
        if isinstance(replay, TelemetryReplay):
            store.close()


if __name__ == "__main__":
    main()
