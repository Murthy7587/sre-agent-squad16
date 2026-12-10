"""Turn the git-tracked suites into MLflow evaluation records."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _suite_dir(suite):
    return ROOT / "evaluation" if suite == "core" else ROOT / "evaluation" / "matrix"


def load_agent_cases(suite):
    """One record per incident: inputs for the CLI run, expectations from expected.json.

    The expectations mirror evaluation/score.py's checks one-to-one.
    """
    suite_dir = _suite_dir(suite)
    cases = json.loads((suite_dir / "expected.json").read_text())
    records = []
    for case in cases:
        replay = suite_dir / "telemetry" / (case["id"] + ".json")
        source = json.loads(replay.read_text())
        expectations = {
            "alert": source["alert"],
            "status": case["status"],
            # score.py expects the brief to cite the full evidence set when supported
            "citations": sorted(r["id"] for r in source["evidence"])
                          if case["status"] == "supported" else [],
            "max_calls": case["max_calls"],
        }
        # mlflow turns every expectation into an Expectation assessment and
        # rejects None values, so absent keys mean "no expectation"
        for key in ("assessment", "gap", "gaps"):
            if case.get(key) is not None:
                expectations[key] = case[key]
        records.append({
            "inputs": {
                "profile": str(ROOT / "profiles" / (case["app"] + ".json")),
                "replay": str(replay),
                "max_calls": case["max_calls"],
            },
            "expectations": expectations,
        })
    return records


def load_rag_cases():
    """One record per (app, symptom) query.

    shortcut: labels are the app's full probe list, which is what the stub
    returns and what the runbooks approve today; refine to per-symptom probes
    or runbook section IDs when real retrieval exists.
    """
    queries = json.loads((ROOT / "evaluation" / "rag" / "queries.json").read_text())
    return [{"inputs": {"app": q["app"], "symptom": q["symptom"]},
             "expectations": {"probes": q["expected_probes"]}} for q in queries]
