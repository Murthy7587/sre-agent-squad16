"""Live-model smoke evaluation; rubric and labels are never sent to the agent."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from sre_agent.telemetry import EvidenceBrief


def main():
    root = Path(__file__).resolve().parents[1]
    cases = json.loads((root / "evaluation/evidence/expected.json").read_text())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", nargs="+", choices=[case["id"] for case in cases])
    parser.add_argument("--database", type=Path, default=root / "fixtures/evidence/telemetry.db")
    args = parser.parse_args()
    if not args.database.is_file():
        parser.error("database missing; first run python fixtures\\evidence\\build.py")
    cases = [case for case in cases if not args.cases or case["id"] in args.cases]
    passed = 0
    for case in cases:
        command = [
            sys.executable, "-m", "sre_agent.cli", "--profile", str(root / "profiles/payments.json"),
            "--replay", str(root / f"fixtures/evidence/{case['id']}.json"),
            "--database", str(args.database.resolve()), "--planner", "llm", "--tracing", "off",
        ]
        try:
            result = subprocess.run(command, cwd=root, text=True, capture_output=True, timeout=120)
        except subprocess.TimeoutExpired:
            print(case["id"], "FAIL: investigation timed out", flush=True)
            continue
        if result.returncode:
            print(case["id"], "FAIL:", result.stderr.strip(), flush=True)
            continue
        brief = EvidenceBrief.model_validate_json(result.stdout)
        explanation = (brief.assessment + " " + brief.rationale).lower()
        checks = {
            "status": brief.status == case["status"],
            "runbook": case["runbook"] in brief.runbook_citations,
            "cause": not case["cause_terms"] or any(term in explanation for term in case["cause_terms"]),
            "signal": not case["signal_terms"] or any(term in explanation for term in case["signal_terms"]),
            "tools": brief.calls == 4,
            "required runbooks": set(case.get("required_runbooks", [])) <= set(brief.runbook_citations),
            "security conclusion": not any(
                term in brief.assessment.lower() for term in case.get("forbidden_assessment_terms", [])
            ),
            "security references": not set(case.get("forbidden_citations", [])) & set(
                brief.citations + [citation for row in brief.alternatives for citation in row.citations]
            ),
        }
        failures = [name for name, ok in checks.items() if not ok]
        passed += not failures
        print(case["id"], "FAIL " + ", ".join(failures) if failures else "PASS", brief.assessment, flush=True)
    print(f"{passed}/{len(cases)} passed. Keyword checks are a smoke test, not a causal-quality guarantee.")
    return int(passed != len(cases))


if __name__ == "__main__":
    sys.exit(main())
