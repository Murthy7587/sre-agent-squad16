"""Score synthetic replays by running the public CLI from the repository root."""
import argparse
import json
from pathlib import Path
import subprocess
import sys


def main():
    root = Path(__file__).resolve().parents[1]
    suite = root / "evaluation"
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--windows", action="store_true", help="score incident-window aggregates")
    group.add_argument("--matrix", action="store_true", help="score one case per probe-state and budget combination")
    args = parser.parse_args()
    if args.windows:
        suite = suite / "windows"
    if args.matrix:
        suite = suite / "matrix"
    cases = json.loads((suite / "expected.json").read_text())
    passed = 0
    for case in cases:
        replay = suite / "telemetry" / (case["id"] + ".json")
        source = json.loads(replay.read_text())
        args = [sys.executable, "-m", "sre_agent.cli", "--profile",
                str(root / "profiles" / (case["app"] + ".json")), "--replay",
                str(replay), "--max-calls", str(case["max_calls"]), "--planner",
                "deterministic", "--tracing", "off"]
        process = subprocess.run(args, cwd=root, text=True, capture_output=True, timeout=30)
        if process.returncode:
            print(case["id"], "FAIL", process.stderr, file=sys.stderr)
            continue
        brief = json.loads(process.stdout)
        supported = case["status"] == "supported"
        citations = {r["id"] for r in source["evidence"]} if supported else set()
        checks = {
            "alert": brief["alert"] == source["alert"],
            "status": brief["status"] == case["status"],
            "assessment": not supported or brief["assessment"] == case["assessment"],
            "gaps": case["gap"] in brief["gaps"] if case["gap"] else not brief["gaps"],
            "citations": set(brief["citations"]) == citations,
            "budget": 0 < brief["calls"] <= case["max_calls"],
        }
        if "gaps" in case:
            checks["all gaps"] = brief["gaps"] == case["gaps"]
            checks["probe count"] = brief["calls"] == case["max_calls"]
        failures = [name for name, ok in checks.items() if not ok]
        passed += not failures
        print(case["id"], "FAIL " + ", ".join(failures) if failures else "PASS", brief["assessment"])
    print(f"{passed}/{len(cases)} passed")
    return int(passed != len(cases))


if __name__ == "__main__":
    sys.exit(main())
