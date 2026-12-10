"""Scorers for the agent and RAG suites, ported one-to-one from score.py."""
from mlflow.genai.judges import make_judge
from mlflow.genai.scorers import scorer


def _brief_ok(outputs):
    """A failed CLI run returns an error dict instead of a brief; every check fails."""
    return isinstance(outputs, dict) and "status" in outputs


@scorer
def alert_match(inputs, outputs, expectations):
    return _brief_ok(outputs) and outputs["alert"] == expectations["alert"]


@scorer
def status_match(inputs, outputs, expectations):
    return _brief_ok(outputs) and outputs["status"] == expectations["status"]


@scorer
def assessment_match(inputs, outputs, expectations):
    # inconclusive cases have no expected assessment, mirroring score.py
    return (_brief_ok(outputs)
            and (not expectations.get("assessment")
                 or outputs["assessment"] == expectations["assessment"]))


@scorer
def gap_reported(inputs, outputs, expectations):
    gap = expectations.get("gap")
    return (_brief_ok(outputs)
            and (gap in outputs["gaps"] if gap else not outputs["gaps"]))


@scorer
def citations_exact(inputs, outputs, expectations):
    return (_brief_ok(outputs)
            and set(outputs["citations"]) == set(expectations["citations"]))


@scorer
def budget_within(inputs, outputs, expectations):
    return (_brief_ok(outputs)
            and 0 < outputs["calls"] <= expectations["max_calls"])


@scorer
def gaps_exact(inputs, outputs, expectations):
    # matrix suite only: the gap list must match exactly
    return (_brief_ok(outputs)
            and outputs["gaps"] == expectations.get("gaps"))


@scorer
def budget_exact(inputs, outputs, expectations):
    # matrix suite only: all calls must be spent
    return _brief_ok(outputs) and outputs["calls"] == expectations["max_calls"]


RAG_K = 5


@scorer
def recall_at_5(inputs, outputs, expectations):
    return _recall_at_k(outputs, expectations["probes"], RAG_K)


@scorer
def mrr(inputs, outputs, expectations):
    return _mrr(outputs, expectations["probes"])


def _recall_at_k(retrieved, expected, k):
    if not isinstance(retrieved, list) or not expected:
        return 0.0
    hits = set(retrieved[:k]) & set(expected)
    return len(hits) / len(expected)


def _mrr(retrieved, expected):
    if not isinstance(retrieved, list) or not expected:
        return 0.0
    for rank, item in enumerate(retrieved, start=1):
        if item in expected:
            return 1.0 / rank
    return 0.0


CORE_SCORERS = [alert_match, status_match, assessment_match, gap_reported,
                citations_exact, budget_within]
MATRIX_SCORERS = CORE_SCORERS + [gaps_exact, budget_exact]
RAG_SCORERS = [recall_at_5, mrr]


def build_judge():
    """Faithfulness judge over the OpenAI-compatible endpoint.

    Only used with --planner llm: deterministic briefs are validated by the
    contract already, so a judge adds cost and noise there.
    """
    import os
    model = os.getenv("EVAL_JUDGE_MODEL")
    if not model:
        raise SystemExit(
            "The judge needs EVAL_JUDGE_MODEL plus OPENAI_API_KEY and "
            "OPENAI_BASE_URL in the environment.")
    return make_judge(
        name="faithfulness",
        instructions=(
            "You are given an incident brief and the alert it investigated. "
            "Judge whether the brief's assessment and citations are supported "
            "by the evidence it cites, and whether the gaps are plausible. "
            "Return 1 if the brief is faithful and internally consistent, else 0."
        ),
        model=f"openai:/{model}",
    )
