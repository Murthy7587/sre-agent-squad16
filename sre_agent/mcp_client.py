import json
import sys
from contextlib import asynccontextmanager
from datetime import timedelta
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from .contracts import Evidence


@asynccontextmanager
async def connect(replay_path):
    params = StdioServerParameters(command=sys.executable,
                                   args=["-m", "sre_agent.mcp_server", str(replay_path)])
    async with stdio_client(params) as streams:
        async with ClientSession(*streams, read_timeout_seconds=timedelta(seconds=10)) as session:
            await session.initialize()
            names = {tool.name for tool in (await session.list_tools()).tools}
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
