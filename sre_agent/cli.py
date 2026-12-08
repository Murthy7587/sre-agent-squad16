import argparse
import asyncio
import sys
from pathlib import Path
from .contracts import AppProfile, Replay
from .core import investigate
from .mcp_client import connect


async def run(args):
    profile = AppProfile.model_validate_json(args.profile.read_bytes())
    replay = Replay.model_validate_json(args.replay.read_bytes())
    async with connect(args.replay) as read:
        return await investigate(profile, replay.alert, read, args.max_calls)


def main():
    parser = argparse.ArgumentParser(description="Investigate a synthetic incident over local read-only MCP.")
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--replay", type=Path, required=True)
    parser.add_argument("--max-calls", type=int, default=4, choices=range(1, 17))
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
