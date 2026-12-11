from .contracts import IncidentBrief
from .memory import IncidentMemory
from .rag import retrieve
from .planner import DeterministicPlanner
from .tracing import RunTrace


async def investigate(profile, alert, read, limit=4, lookup=retrieve, memory=None,
                      planner=None, run_trace=None):
    if profile.app != alert.app:
        raise ValueError("alert and profile apps differ")
    if not 1 <= limit <= 16:
        raise ValueError("tool limit must be between 1 and 16")
    memory = memory or IncidentMemory()
    probes = lookup(profile, alert.symptom)
    trace = [f"Consider {probe.hypothesis}" for probe in probes]
    gaps, matches = [], []
    calls = 0
    planner = planner or DeterministicPlanner()
    run_trace = run_trace or RunTrace()
    allowed = {p.metric: p for p in profile.probes}
    remaining = {p.metric: allowed[p.metric] for p in probes if p.metric in allowed}
    if len(remaining) != len(probes):
        raise ValueError("lookup returned unapproved or duplicate probes")
    while remaining:
        if calls == limit:
            gaps.append("tool budget exhausted")
            break
        with run_trace.span("planner.choose") as event:
            metric = await planner.choose(alert, tuple(remaining.values()), tuple(memory.recall()))
            if metric is None:
                gaps.append("planner stopped before completing evidence checks")
                event["outcome"] = "stopped"
                break
            if metric not in remaining:
                raise ValueError("planner requested an unapproved or repeated metric")
            probe = remaining.pop(metric)
            event["metric"] = metric
        calls += 1
        try:
            with run_trace.span("mcp.read_metric") as event:
                event["metric"] = probe.metric
                rows = await read(alert, probe.metric)
                event["observations"] = len(rows)
            if len(rows) != 1:
                raise ValueError("expected one observation")
            row = rows[0]
            if (row.app, row.incident, row.metric) != (alert.app, alert.incident, probe.metric):
                raise ValueError("observation scope mismatch")
            memory.record(row)
        except (ValueError, KeyError, IndexError, TypeError, TimeoutError) as exc:
            gaps.append(f"{probe.metric}: {exc}")
            continue
        elevated = row.value > probe.above
        trace.append(f"{probe.metric}: {row.value} {'>' if elevated else '<='} {probe.above}")
        if elevated:
            matches.append((probe, row))
    supported = len(matches) == 1 and not gaps
    proposed_assessment = (
        matches[0][0].hypothesis
        if supported
        else "Insufficient discriminating evidence"
    )
    if hasattr(planner, "diagnose"):
        try:
            diagnosis = await planner.diagnose(
                alert,
                tuple(probes),
                tuple(memory.recall()),
                tuple(gaps),
            )
            if diagnosis.assessment != proposed_assessment:
                supported = False
                proposed_assessment = "Insufficient discriminating evidence"
                if "LLM assessment differed from host evidence conclusion" not in gaps:
                    gaps.append("LLM assessment differed from host evidence conclusion")
            else:
                trace.append(f"LLM rationale: {diagnosis.rationale}")
        except (ValueError, KeyError, IndexError, TypeError, TimeoutError):
            supported = False
            proposed_assessment = "Insufficient discriminating evidence"
            if "LLM diagnosis unavailable or invalid" not in gaps:
                gaps.append("LLM diagnosis unavailable or invalid")
    if not supported and not gaps:
        gaps.append("no unique hypothesis supported")
    return IncidentBrief(alert=alert, status="supported" if supported else "inconclusive",
                         assessment=proposed_assessment if supported else "Insufficient discriminating evidence",
                         citations=[r.id for r in memory.recall()] if supported else [],
                         evidence=memory.recall(), calls=calls, gaps=gaps, trace=trace)
