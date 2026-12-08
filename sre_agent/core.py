from .contracts import IncidentBrief
from .memory import IncidentMemory
from .rag import retrieve


async def investigate(profile, alert, read, limit=4, lookup=retrieve, memory=None):
    if profile.app != alert.app:
        raise ValueError("alert and profile apps differ")
    if not 1 <= limit <= 16:
        raise ValueError("tool limit must be between 1 and 16")
    memory = memory or IncidentMemory()
    probes = lookup(profile, alert.symptom)
    trace = [f"Consider {probe.hypothesis}" for probe in probes]
    gaps, matches = [], []
    calls = 0
    for probe in probes:
        if calls == limit:
            gaps.append("tool budget exhausted")
            break
        calls += 1
        try:
            rows = await read(alert, probe.metric)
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
    if not supported and not gaps:
        gaps.append("no unique hypothesis supported")
    return IncidentBrief(alert=alert, status="supported" if supported else "inconclusive",
                         assessment=matches[0][0].hypothesis if supported else "Insufficient discriminating evidence",
                         citations=[r.id for r in memory.recall()] if supported else [],
                         evidence=memory.recall(), calls=calls, gaps=gaps, trace=trace)
