import json
import sys
from contextlib import asynccontextmanager
from datetime import timedelta
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from .contracts import Evidence
from .telemetry import TOOLS, TelemetryBatch


@asynccontextmanager
async def connect(replay_path, *, telemetry=False, database=None):
    arguments = ["-m", "sre_agent.mcp_server", str(replay_path)]
    if database is not None:
        arguments.extend(["--database", str(database)])
    params = StdioServerParameters(command=sys.executable,
                                   args=arguments)
    async with stdio_client(params) as streams:
        async with ClientSession(*streams, read_timeout_seconds=timedelta(seconds=10)) as session:
            await session.initialize()
            names = {tool.name for tool in (await session.list_tools()).tools}
            if telemetry:
                if not set(TOOLS) <= names:
                    raise ValueError("MCP server lacks required telemetry tools")

                async def read_telemetry(tool, alert, services):
                    if tool not in TOOLS:
                        raise ValueError("unapproved telemetry tool")
                    result = await session.call_tool(tool, {
                        "app": alert.app, "incident": alert.incident,
                        "services": list(services),
                        "start": alert.start.isoformat(), "end": alert.end.isoformat(),
                    })
                    if result.isError:
                        raise ValueError(f"MCP {tool} returned an error")
                    payload = result.structuredContent
                    if payload is None:
                        payload = json.loads(result.content[0].text)
                    return TelemetryBatch.model_validate_json(json.dumps(payload))

                yield read_telemetry
                return
            if "read_metric" not in names:
                raise ValueError("MCP server lacks read_metric")

            async def read(alert, metric):
                result = await session.call_tool("read_metric", {
                    "app": alert.app, "incident": alert.incident, "metric": metric})
                if result.isError:
                    raise ValueError("MCP tool returned an error")
                payload = result.structuredContent
                if payload is None:
                    payload = json.loads(result.content[0].text)
                return [Evidence.model_validate(row) for row in payload["observations"]]

            yield read
