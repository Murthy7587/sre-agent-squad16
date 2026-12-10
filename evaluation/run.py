"""Run an eval suite through mlflow.genai.evaluate.

Usage:
    python -m evaluation.run --suite core
    python -m evaluation.run --suite matrix
    python -m evaluation.run --suite rag
    python -m evaluation.run --suite core --planner llm   # also adds the judge
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import mlflow

from evaluation.scorers import (CORE_SCORERS, MATRIX_SCORERS, RAG_SCORERS, build_judge)
from evaluation.suites import load_agent_cases, load_rag_cases


def run_agent_case(profile, replay, max_calls):
    """Inputs come from the dataset as keyword arguments."""
    args = [sys.executable, "-m", "sre_agent.cli", "--profile", profile,
            "--replay", replay, "--max-calls", str(max_calls),
            "--planner", os.environ["EVAL_PLANNER"], "--tracing", "off"]
    process = subprocess.run(args, cwd=ROOT, text=True, capture_output=True, timeout=30)
    if process.returncode:
        return {"error": process.stderr.strip()}
    return json.loads(process.stdout)


def run_rag_query(app, symptom):
    from sre_agent.contracts import AppProfile
    from sre_agent.rag import retrieve
    profile = AppProfile.model_validate_json(
        (ROOT / "profiles" / (app + ".json")).read_bytes())
    return [probe.metric for probe in retrieve(profile, symptom)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=["core", "matrix", "rag"], default="core")
    parser.add_argument("--planner", choices=["deterministic", "llm"], default="deterministic")
    parser.add_argument("--min-pass", type=float, default=1.0,
                        help="fail if any scorer mean is below this")
    args = parser.parse_args()

    if args.planner == "llm" and args.suite != "rag":
        judge = build_judge()
        scorers = MATRIX_SCORERS + [judge] if args.suite == "matrix" \
            else CORE_SCORERS + [judge]
    else:
        scorers = {"core": CORE_SCORERS, "matrix": MATRIX_SCORERS,
                   "rag": RAG_SCORERS}[args.suite]
    data = load_rag_cases() if args.suite == "rag" else load_agent_cases(args.suite)
    predict_fn = run_rag_query if args.suite == "rag" else run_agent_case
    os.environ["EVAL_PLANNER"] = args.planner

    mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", "sqlite:///mlflow.db"))
    mlflow.set_experiment(args.suite)
    expected_sha = hashlib.sha256(
        (ROOT / "evaluation" / ("matrix/expected.json" if args.suite == "matrix"
                                else "expected.json")).read_bytes()).hexdigest()[:12]
    git_sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                             capture_output=True, text=True).stdout.strip()

    with mlflow.start_run(run_name=f"{args.suite}-{args.planner}"):
        mlflow.log_params({"suite": args.suite, "planner": args.planner,
                           "git_sha": git_sha, "labels_sha": expected_sha})
        result = mlflow.genai.evaluate(data=data, predict_fn=predict_fn, scorers=scorers)

    rows = result.tables["eval_results"].to_dict("records")
    # only the scorers we passed; MLflow also adds expectation columns with /value
    scorer_cols = [s.name + "/value" for s in scorers]
    for row in rows:
        values = {c[:-len("/value")]: row[c] for c in scorer_cols}
        # score.py's case-pass: every scorer must pass for the case to pass
        ok = all(v is True or v == 1.0 for v in values.values())
        req = json.dumps(row["request"])[:80]
        print(("PASS " if ok else "FAIL ") + req, "" if ok else values)
    print(f"{sum(all((r[c] is True or r[c] == 1.0) for c in scorer_cols) for r in rows)}"
          f"/{len(rows)} cases passed")
    means = {k: round(float(v), 4) for k, v in result.metrics.items() if k.endswith("/mean")}
    print("scorer means:", json.dumps(means, indent=2))
    failed = [k for k, v in means.items() if v < args.min_pass]
    if failed:
        print(f"below --min-pass {args.min_pass}: {', '.join(sorted(failed))}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
