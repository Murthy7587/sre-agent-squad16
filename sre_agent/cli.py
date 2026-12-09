import argparse
import asyncio
import os
from pathlib import Path
from .contracts import AppProfile, Replay
from .core import investigate
from .planner import DeterministicPlanner, LLMPlanner
from .tracing import RunTrace, LangSmithSink, local_sink
from .mcp_client import connect


async def run(args):
    profile = AppProfile.model_validate_json(args.profile.read_bytes())
    replay = Replay.model_validate_json(args.replay.read_bytes())
    planners = {"deterministic": DeterministicPlanner, "llm": LLMPlanner}
    sinks = {"off": lambda: None, "local": lambda: local_sink, "langsmith": LangSmithSink}
    if args.planner not in planners or args.tracing not in sinks:
        raise ValueError("invalid planner or tracing configuration; see --help")
    trace = RunTrace(sinks[args.tracing]())
    with trace.span("investigate") as event:
        async with connect(args.replay) as read:
            brief = await investigate(profile, replay.alert, read, args.max_calls,
                                      planner=planners[args.planner](), run_trace=trace)
        event.update(status=brief.status, calls=brief.calls)
        return brief


def main():
    parser = argparse.ArgumentParser(description="Investigate a synthetic incident over local read-only MCP.")
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--replay", type=Path, required=True)
    parser.add_argument("--max-calls", type=int, default=4, choices=range(1, 17))
    parser.add_argument("--planner", choices=["deterministic", "llm"],
                        default=os.getenv("SRE_AGENT_PLANNER", "deterministic"))
    parser.add_argument("--tracing", choices=["off", "local", "langsmith"],
                        default=os.getenv("SRE_AGENT_TRACING", "off"))
    args = parser.parse_args()
    try:
        brief = asyncio.run(run(args))
    except Exception as exc:
        while isinstance(exc, BaseExceptionGroup):
            exc = exc.exceptions[0]
        parser.exit(2, f"Investigation failed: {exc}\n")
    print(brief.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
