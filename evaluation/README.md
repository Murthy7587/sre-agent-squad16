# Evaluation framework (MLflow OSS)

Self-hosted MLflow — no Databricks, no hosted service. Suites are scored with
[mlflow.genai](https://mlflow.org/docs/latest/genai/eval-monitor/): every run is
logged to a local SQLite store, one trace per case, so runs can be compared in the
MLflow UI.

## Setup (once, ~5 min)

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[eval]'
mlflow server --backend-store-uri sqlite:///mlflow.db   # then open http://localhost:5000
```

> The venv Python must have the `lzma` module (pyenv builds sometimes lack it;
> Homebrew Python works).

## Suites

| Suite | Cases | What it measures | Who uses it |
|---|---|---|---|
| `core` | 100 incidents | status, assessment, gaps, citations, budget | agent + prompt work |
| `matrix` | 105 cases | same, plus exact gap lists and exact budget use | agent work |
| `rag` | 9 (app, symptom) queries | retrieval `recall_at_5` and `mrr` | RAG work |

## Run

```bash
.venv/bin/python -m evaluation.run --suite core            # or matrix, or rag
.venv/bin/python -m evaluation.run --suite core --planner llm   # also adds the faithfulness judge
```

Every run logs to the experiment named after the suite. Params record the git
sha and a hash of the suite labels. A run exits non-zero if any scorer mean is
below `--min-pass` (default 1.0 — any failing case fails the run, matching the
old `score.py` gate).

The judge needs these env vars (only required with `--planner llm`):

```
EVAL_JUDGE_MODEL=<model name on your endpoint>
OPENAI_API_KEY=<key>
OPENAI_BASE_URL=<your OpenAI-compatible endpoint>
```

## Workflow for any change

1. On `main`, run the suite once — that is the baseline.
2. Make your change (agent loop, prompt, or retrieval) on a branch.
3. Run the same command again.
4. In the MLflow UI, open the experiment, tick both runs, **Compare**. Each
   scorer shows old vs new. Open a regressed case's trace to see what the agent
   did and, with the judge, why it was marked unfaithful.

RAG changes: run `--suite rag` for retrieval quality **and** `--suite core` —
better retrieval can still change the agent's final answer.

## Adding a case

- Agent case: one entry in `expected.json` + one telemetry file in `telemetry/`.
- RAG query: one entry in `rag/queries.json`.
- Every production failure should become a new case.

## Adding a scorer

Add a `@scorer` function to `evaluation/scorers.py`, following the existing
ones (they mirror the old `score.py` checks), and add it to `CORE_SCORERS`,
`MATRIX_SCORERS` or `RAG_SCORERS`.

## Limits (what exists vs what's pending)

- `--planner llm` scores nothing until `LLMPlanner` calls a model.
- `rag` labels are the app's full probe list — what the stub returns. Refine to
  per-symptom probes or runbook section IDs when real retrieval exists.
- Local SQLite shows only your own runs. To share, host one MLflow server and
  point `MLFLOW_TRACKING_URI` at it — no code change.
- Built for later, when the code exists: the MLflow prompt registry
  (`mlflow.genai.register_prompt`), `mlflow.openai.autolog()` for LLM calls, and
  judge calibration against human labels.

## Tests

```bash
.venv/bin/python -m pytest tests/
```
