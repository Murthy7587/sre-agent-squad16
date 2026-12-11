import argparse
import asyncio
import os
from pathlib import Path
from .contracts import AppProfile
from .core import investigate
from .investigation import investigate_evidence
from .planner import DeterministicPlanner, LLMPlanner, OpenAICompatibleCompletion
from .tracing import RunTrace, LangSmithSink, local_sink
from .mcp_client import connect
from .telemetry import TelemetryReplay, load_replay


async def run(args):
    profile = AppProfile.model_validate_json(args.profile.read_bytes())
    replay = load_replay(args.replay)
    telemetry = isinstance(replay, TelemetryReplay)
    planner_name = args.planner or ("llm" if telemetry else "deterministic")
    planners = {
        "deterministic": DeterministicPlanner,
        "llm": lambda: LLMPlanner(
            complete=OpenAICompatibleCompletion(),
            customer_id=args.customer,
        ),
    }
    sinks = {"off": lambda: None, "local": lambda: local_sink, "langsmith": LangSmithSink}
    if planner_name not in planners or args.tracing not in sinks:
        raise ValueError("invalid planner or tracing configuration; see --help")
    if telemetry and planner_name != "llm":
        raise ValueError("multi-source telemetry replays require --planner llm for diagnosis")
    if args.database is not None and not telemetry:
        raise ValueError("--database requires a multi-source telemetry replay")
    trace = RunTrace(sinks[args.tracing]())
    planner = planners[planner_name]()
    with trace.span("investigate") as event:
        event["mode"] = "evidence" if telemetry else "thresholds"
        async with connect(args.replay, telemetry=telemetry, database=args.database) as read:
            if telemetry:
                brief = await investigate_evidence(
                    profile, replay.alert, read, planner.complete, args.max_calls,
                    customer_id=args.customer, run_trace=trace,
                )
            else:
                brief = await investigate(profile, replay.alert, read, args.max_calls,
                                          planner=planner, run_trace=trace)
        event.update(status=brief.status, calls=brief.calls)
        return brief


def main():
    parser = argparse.ArgumentParser(description="Investigate a synthetic incident over local read-only MCP.")
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--replay", type=Path, required=True)
    parser.add_argument("--database", type=Path,
                        help="read synthetic telemetry from this SQLite database (read-only)")
    parser.add_argument("--max-calls", type=int, default=4, choices=range(1, 17))
    parser.add_argument("--planner", choices=["deterministic", "llm"],
                        default=os.getenv("SRE_AGENT_PLANNER"))
    parser.add_argument("--tracing", choices=["off", "local", "langsmith"],
                        default=os.getenv("SRE_AGENT_TRACING", "off"))
    parser.add_argument("--customer", default=os.getenv("SRE_AGENT_CUSTOMER"))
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
