"""Unit tests for the eval scorers, run without an LLM or a tracking server."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluation import scorers


def _brief(**overrides):
    brief = {
        "alert": {"app": "payments", "incident": "I01", "symptom": "HTTP 504"},
        "status": "supported",
        "assessment": "Gateway queue saturation",
        "gaps": [],
        "citations": ["I01-E1"],
        "calls": 2,
    }
    brief.update(overrides)
    return brief


def _exp(**overrides):
    exp = {
        "alert": {"app": "payments", "incident": "I01", "symptom": "HTTP 504"},
        "status": "supported",
        "assessment": "Gateway queue saturation",
        "gap": None,
        "gaps": None,
        "citations": ["I01-E1"],
        "max_calls": 4,
    }
    exp.update(overrides)
    return exp


def _run(scorer, outputs, exp):
    return scorer.run(inputs={}, outputs=outputs, expectations=exp)


def test_failed_cli_run_fails_every_scorer():
    for scorer in scorers.CORE_SCORERS + scorers.MATRIX_SCORERS:
        assert _run(scorer, {"error": "boom"}, _exp()) is False


def test_status_and_assessment():
    assert _run(scorers.status_match, _brief(), _exp()) is True
    assert _run(scorers.status_match, _brief(status="inconclusive"), _exp()) is False
    assert _run(scorers.assessment_match, _brief(), _exp()) is True
    # inconclusive expectation has no assessment: any assessment passes
    assert _run(scorers.assessment_match, _brief(assessment="x"),
                _exp(status="inconclusive", assessment=None)) is True


def test_gap_reported_both_modes():
    assert _run(scorers.gap_reported, _brief(), _exp()) is True
    assert _run(scorers.gap_reported, _brief(gaps=["no unique hypothesis supported"]),
                _exp(gap="no unique hypothesis supported")) is True
    # expected gap must appear; unexpected gaps fail only in exact mode
    assert _run(scorers.gap_reported, _brief(gaps=["tool budget exhausted"]),
                _exp(gap="no unique hypothesis supported")) is False


def test_gaps_exact_matrix_mode():
    assert _run(scorers.gaps_exact, _brief(gaps=["tool budget exhausted"]),
                _exp(gaps=["tool budget exhausted"])) is True
    assert _run(scorers.gaps_exact, _brief(gaps=["a"]),
                _exp(gaps=["a", "b"])) is False


def test_citations_exact():
    assert _run(scorers.citations_exact, _brief(citations=["I01-E1", "I01-E2"]),
                _exp(citations=["I01-E2", "I01-E1"])) is True  # order-insensitive
    assert _run(scorers.citations_exact, _brief(citations=["I01-E1"]),
                _exp(citations=["I01-E1", "I01-E2"])) is False


def test_budget_both_modes():
    assert _run(scorers.budget_within, _brief(calls=4), _exp()) is True
    assert _run(scorers.budget_within, _brief(calls=5), _exp()) is False
    assert _run(scorers.budget_within, _brief(calls=0), _exp()) is False
    assert _run(scorers.budget_exact, _brief(calls=4), _exp()) is True
    assert _run(scorers.budget_exact, _brief(calls=3), _exp()) is False


def test_rag_recall_and_mrr():
    expected = ["gateway_queue_depth", "processor_p95_ms"]
    assert scorers._recall_at_k(["gateway_queue_depth", "other"], expected, 5) == 0.5
    assert scorers._recall_at_k(expected + ["other"] * 10, expected, 5) == 1.0
    assert scorers._recall_at_k(["x", "gateway_queue_depth"], expected, 5) == 0.5
    assert scorers._mrr(["gateway_queue_depth", "x"], expected) == 1.0
    assert scorers._mrr(["x", "processor_p95_ms"], expected) == 0.5
    assert scorers._mrr(["x"], expected) == 0.0
    assert scorers._recall_at_k("not a list", expected, 5) == 0.0
    assert scorers._mrr(None, expected) == 0.0


def test_rag_records_match_stub():
    """The rag labels must describe what retrieve returns today: all probes."""
    from evaluation.suites import load_rag_cases
    from sre_agent.contracts import AppProfile
    from sre_agent.rag import retrieve
    root = Path(__file__).resolve().parents[1]
    for record in load_rag_cases():
        app, symptom = record["inputs"]["app"], record["inputs"]["symptom"]
        profile = AppProfile.model_validate_json(
            (root / "profiles" / f"{app}.json").read_bytes())
        assert [p.metric for p in retrieve(profile, symptom)] == \
            record["expectations"]["probes"]
