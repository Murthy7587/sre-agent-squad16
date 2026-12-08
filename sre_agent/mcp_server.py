import sys
from pathlib import Path
from mcp.server.fastmcp import FastMCP
from .contracts import Replay


def main():
    replay = Replay.model_validate_json(Path(sys.argv[1]).read_bytes())
    server = FastMCP("synthetic-incident-evidence")

    @server.tool()
    def read_metric(app: str, incident: str, metric: str) -> dict:
        """Read a synthetic observation scoped to the requested incident."""
        rows = [e.model_dump() for e in replay.evidence
                if (e.app, e.incident, e.metric) == (app, incident, metric)]
        return {"observations": rows}

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
