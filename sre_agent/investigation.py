"""Deterministic evidence collection followed by one grounded LLM diagnosis."""
import json

from .adaptive import select_action
from .prompts import application_resource, system_messages
from .rag import retrieve_sections
from .telemetry import TOOLS, ApplicationPack, EvidenceBrief, EvidenceDiagnosis
from .tracing import RunTrace


def compact_evidence(records, max_chars=50000):
    groups = {}
    for row in records:
        key = (
            (row.kind, row.service, row.source, row.level, row.message, row.trace_id)
            if row.kind == "log" else (row.id,)
        )
        groups.setdefault(key, []).append(row)
    payload, included = [], []
    used = 2
    ordered = sorted(groups.values(), key=lambda group: (
        group[0].kind == "log", group[0].level not in {"ERROR", "WARN"},
        min(row.timestamp for row in group), group[0].id,
    ))
    for group in ordered:
        entry = group[0].model_dump(mode="json", exclude_none=True)
        if group[0].kind == "log":
            entry.update(
                count=len(group), evidence_ids=[row.id for row in group],
                first_seen=min(row.timestamp for row in group).isoformat(),
                last_seen=max(row.timestamp for row in group).isoformat(),
            )
        size = len(json.dumps(entry)) + (2 if payload else 0)
        if used + size <= max_chars:
            payload.append(entry)
            included.extend(group)
            used += size
    return payload, sorted(included, key=lambda row: (row.timestamp, row.id))


async def investigate_evidence(profile, alert, read, complete, limit=4,
                               customer_id=None, run_trace=None, question=None,
                               adaptive=False):
    if profile.app != alert.app:
        raise ValueError("alert and profile apps differ")
    if not 1 <= limit <= 16:
        raise ValueError("tool limit must be between 1 and 16")
    pack = ApplicationPack.model_validate_json(application_resource(alert.app, "pack"))
    if pack.app != alert.app or alert.service not in pack.services:
        raise ValueError("alert service is outside the registered application pack")
    trace = run_trace or RunTrace()
    records, gaps, seen, sections = [], [], set(), []
    calls = 0

    async def read_scoped(tool):
        nonlocal calls
        kind = TOOLS[tool]
        calls += 1
        with trace.span(f"mcp.{tool}") as event:
            batch = await read(tool, alert, tuple(pack.services))
            event.update(observations=len(batch.records), total=batch.total, backend=batch.backend)
        if batch.total > len(batch.records):
            gaps.append(f"{tool}: returned {len(batch.records)} of {batch.total} records (truncated)")
        if not batch.records and kind != "deployment":
            gaps.append(f"{tool}: no observations in the incident window")
        for row in batch.records:
            if ((row.app, row.incident, row.kind) != (alert.app, alert.incident, kind)
                    or row.service not in pack.services
                    or not alert.start <= row.timestamp < alert.end):
                raise ValueError(f"{tool}: evidence outside approved scope, kind or window")
            if row.id in seen:
                raise ValueError("duplicate evidence ID")
            seen.add(row.id)
            records.append(row)
        return batch

    if adaptive:
        called, history, rounds = set(), [], 0
        while rounds < 8:
            rounds += 1
            observations, supplied = compact_evidence(records)
            available = [
                tool for tool in TOOLS
                if tool not in called and calls < limit
            ]
            if not sections:
                available.append("retrieve_runbook")
            available.append("stop")
            with trace.span("llm.select_tool") as event:
                action = await select_action(
                    alert.app, alert, pack, complete, available, observations,
                    gaps, sections, history, customer_id=customer_id,
                )
                event.update(action=action.action, reason=action.reason)
            if action.action == "stop":
                if not records or not sections:
                    history.append({
                        "action": "stop",
                        "reason": action.reason,
                        "result": "rejected: require one evidence read and RAG",
                    })
                    continue
                history.append({
                    "action": "stop", "reason": action.reason, "result": "accepted",
                })
                break
            called.add(action.action)
            if action.action in TOOLS:
                batch = await read_scoped(action.action)
                history.append({
                    "action": action.action,
                    "reason": action.reason,
                    "result": f"{len(batch.records)} observations; total={batch.total}",
                })
            else:
                with trace.span("runbook.retrieve") as event:
                    sections = retrieve_sections(alert.app, alert.symptom, supplied, gaps)
                    event["section_ids"] = [section.section_id for section in sections]
                history.append({
                    "action": "retrieve_runbook",
                    "reason": action.reason,
                    "result": [section.section_id for section in sections],
                })
        else:
            gaps.append("adaptive investigation planning budget exhausted before stop")
        observations, supplied = compact_evidence(records)
        if not sections:
            with trace.span("runbook.retrieve") as event:
                sections = retrieve_sections(alert.app, alert.symptom, supplied, gaps)
                event["section_ids"] = [section.section_id for section in sections]
                event["forced_by_host"] = True
            gaps.append("runbook retrieval forced after adaptive planner omitted it")
    else:
        for tool in TOOLS:
            if calls == limit:
                gaps.append(f"tool budget exhausted; not read: {', '.join(list(TOOLS)[calls:])}")
                break
            await read_scoped(tool)
        observations, supplied = compact_evidence(records)
        with trace.span("runbook.retrieve") as event:
            sections = retrieve_sections(alert.app, alert.symptom, supplied, gaps)
            event["section_ids"] = [section.section_id for section in sections]
    if len(supplied) != len(records):
        gaps.append(f"context budget: omitted {len(records) - len(supplied)} collected records")
    evidence_reconciliation = None
    if alert.app == "payment-replay":
        with trace.span("evidence.reconcile") as event:
            evidence_reconciliation = {
                "records": len(supplied),
                "kinds": {
                    kind: sum(row.kind == kind for row in supplied)
                    for kind in ("log", "metric", "trace", "deployment")
                },
                "services": sorted({row.service for row in supplied}),
                "metrics": sorted({row.metric for row in supplied if row.metric}),
                "gaps": list(gaps),
            }
            event.update(**evidence_reconciliation)
    thresholds = {probe.metric: probe.above for probe in profile.probes}
    context = {
        "alert": alert.model_dump(mode="json"),
        "application_pack": pack.model_dump(),
        "observations": observations,
        "metric_comparisons": [
            {"evidence_id": row.id, "metric": row.metric, "value": row.value,
             "unit": row.unit, "above": thresholds[row.metric],
             "breached": row.value > thresholds[row.metric]}
            for row in supplied if row.kind == "metric" and row.metric in thresholds
        ],
        "evidence_gaps": gaps,
        "runbook_excerpts": [section.model_dump() for section in sections],
    }
    if evidence_reconciliation is not None:
        context["evidence_reconciliation"] = evidence_reconciliation
    if question is not None:
        context["operator_question"] = question
    request = system_messages(
        alert.app, customer_id, stage="evidence_diagnosis",
        response_schema=EvidenceDiagnosis.model_json_schema(),
    ) + [
        {"role": "user", "content": json.dumps(context, allow_nan=False)},
    ]
    with trace.span("llm.diagnose") as event:
        raw = await complete(request)
        if not isinstance(raw, str) or len(raw) > 64000:
            raise ValueError("invalid or oversized LLM diagnosis response")
        diagnosis = EvidenceDiagnosis.model_validate_json(raw, strict=True)
        brief = EvidenceBrief(
            **diagnosis.model_dump(), alert=alert, evidence=supplied,
            runbooks=sections, gaps=gaps, calls=calls,
        )
        event.update(status=brief.status, confidence=brief.confidence)
    return brief
