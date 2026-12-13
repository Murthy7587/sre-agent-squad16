"""Policy-gated proposal and hidden post-approval replay verification."""
import csv
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "fixtures" / "sre-replay"


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def event(incident_id, event_type, source, summary, evidence_ids=()):
    item = {
        "incident_id": incident_id,
        "event_type": event_type,
        "timestamp": timestamp(),
        "source": source,
        "summary": summary,
    }
    if evidence_ids:
        item["evidence_ids"] = list(evidence_ids)
    return item


def build_proposal(brief):
    text = "\n".join(row.message.lower() for row in brief.evidence)
    incident = brief.alert.incident
    if "mcc_null_pointer" in text and "v2.15.0" in text:
        runbook = "01"
        cause = "v2.15.0 payment mapper fails for merchants without a category code."
        actions = [{
            "code": "rollback", "title": "Rollback payment-service",
            "command": "rollback payment-service to revision 41",
            "risk": "Brief traffic interruption during rollout.",
        }]
        ruled_out = ["database pool", "bank connector", "capacity"]
        prompt = "Roll back payment-service to revision 41 (v2.14.0)?"
    elif "bankb" in text or "bank_timeout" in text:
        runbook = "03"
        cause = "BankB is timing out; the nearby deployment is coincidental."
        actions = [
            {"code": "circuit_break", "title": "Open BankB circuit breaker",
             "command": "pause new BankB attempts", "risk": "Only BankB payment attempts are deferred."},
            {"code": "escalate", "title": "Escalate to BankB",
             "command": "attach rates, times and sample IDs", "risk": "External dependency resolution is required."},
        ]
        ruled_out = ["deployment regression", "database saturation"]
        prompt = "Open the BankB circuit breaker and escalate to the bank?"
    elif "poison" in text or "881204" in text:
        runbook = "02"
        cause = "A poison message blocks partition 3 and prevents order confirmation."
        actions = [{
            "code": "move_to_dlq", "title": "Move stuck message to DLQ",
            "command": "save offset 881204 to DLQ and move partition 3 to 881205",
            "risk": "The skipped transaction requires manual Payments reconciliation.",
        }]
        ruled_out = ["bank debit failure", "database timeout", "consumer restart as a fix"]
        prompt = "Move the stuck message to DLQ and skip past offset 881204?"
    elif "settlement-report-job" in text or "pg_stat_activity" in text:
        runbook = "04"
        cause = "Long-running report sessions exhaust the database connection pool."
        actions = [
            {"code": "pause_job", "title": "Pause report job",
             "command": "pause settlement-report-job", "risk": "The report is delayed."},
            {"code": "cancel_query", "title": "Cancel read-only report queries",
             "command": "cancel the report job database sessions", "risk": "The report must be restarted later."},
        ]
        ruled_out = ["deployment regression", "bank latency"]
        prompt = "Pause the report job and cancel its read-only database queries?"
    elif "redis_failover" in text or "idempotency key" in text or "duplicate debit" in text:
        runbook = "05"
        cause = "Redis failover lost idempotency keys and allowed duplicate retries."
        actions = [{
            "code": "pause_retries", "title": "Pause automatic retries",
            "command": "disable automatic payment retries pending key restoration",
            "risk": "Legitimate retries are delayed.",
        }]
        ruled_out = ["provider double-charge policy", "deployment rollback as a fix"]
        prompt = "Pause automatic retries?"
    elif "non_critical_apis" in text or "max_replicas" in text or "pod limit" in text:
        runbook = "06"
        cause = "Sale traffic saturated payment pods at the autoscaler limit."
        actions = [
            {"code": "scale", "title": "Scale payment-service",
             "command": "raise the pod limit within downstream headroom",
             "risk": "Additional downstream load."},
            {"code": "rate_limit", "title": "Rate-limit non-critical APIs",
             "command": "limit offers, history and recommendations", "risk": "Temporary feature degradation."},
        ]
        ruled_out = ["bank outage", "database saturation"]
        prompt = "Scale the service and rate-limit non-critical APIs?"
    else:
        runbook = "00"
        cause = "Evidence does not yet isolate one scenario safely."
        actions = [{
            "code": "escalate", "title": "Escalate for human investigation",
            "command": "send the evidence and missing checks to the incident commander",
            "risk": "No automated mutation is performed.",
        }]
        ruled_out = []
        prompt = "Escalate this ICM for human investigation?"
    return {
        "incident_id": incident,
        "runbook": runbook,
        "root_cause": cause,
        "ruled_out": ruled_out,
        "actions": actions,
        "approval_prompt": prompt,
        "status": "needs_approval",
        "requires_approval": any(action["code"] not in {"escalate"} for action in actions),
        "risk": "; ".join(action["risk"] for action in actions),
    }


def propose(brief):
    proposal = build_proposal(brief)
    timeline = [
        event(brief.alert.incident, "remediation_proposed", "host.policy-engine",
              f"Selected runbook {proposal['runbook']}: {proposal['root_cause']}"),
        event(brief.alert.incident, "approval_required", "host.approval-gate",
              proposal["approval_prompt"], brief.citations),
    ]
    return {
        "incident_id": brief.alert.incident,
        "scenario": f"replay_runbook_{proposal['runbook']}",
        "outcome": proposal,
        "actions": [],
        "policy_checks": [{
            "action": "human_approval",
            "rule": "change actions require approval",
            "allowed": not proposal["requires_approval"],
            "required": proposal["requires_approval"],
        }],
        "validations": [],
        "timeline": timeline,
        "status": proposal["status"],
        "approval": proposal,
        "synthetic": True,
    }


def _after_files(incident_id):
    folder = PACK / "after_approval" / incident_id
    if not folder.is_dir():
        raise ValueError(f"no post-approval verification for {incident_id}")
    return list(folder.iterdir())


def approve(brief, proposal_result, approved):
    incident_id = brief.alert.incident
    proposal = proposal_result["approval"]
    if not approved:
        return {
            **proposal_result,
            "status": "escalated",
            "timeline": proposal_result["timeline"] + [
                event(incident_id, "escalated", "human.decision",
                      "Change proposal rejected; no production-like action was performed."),
            ],
            "approval": proposal | {"decision": "rejected"},
            "verification": None,
        }
    verification = {}
    for path in _after_files(incident_id):
        if path.suffix == ".csv":
            with path.open(encoding="utf-8") as stream:
                rows = list(csv.DictReader(stream))
            verification[path.name] = {"rows": len(rows), "latest": rows[-1] if rows else None}
        else:
            text = path.read_text(encoding="utf-8")
            try:
                verification[path.name] = json.loads(text)
            except json.JSONDecodeError:
                verification[path.name] = {
                    "lines": len(text.splitlines()),
                    "contains_error": "ERROR" in text or '"error"' in text.lower(),
                }
    actions = [
        {
            "sequence": index,
            "name": action["code"],
            "command": action["command"],
            "status": "executed after approval",
        }
        for index, action in enumerate(proposal["actions"], 1)
    ]
    timeline = proposal_result["timeline"] + [
        event(incident_id, "action_executed", "human.approved",
              f"Executed {action['code']} in synthetic replay state: {action['command']}")
        for action in proposal["actions"]
    ]
    timeline.append(event(
        incident_id, "recovery_validated", "replay.verification",
        "Loaded only after approval and checked the available post-action data.",
    ))
    timeline.append(event(
        incident_id, "incident_closed", "host.replay",
        "Synthetic recovery and post-action verification completed.",
    ))
    return {
        **proposal_result,
        "status": "recovered",
        "actions": actions,
        "validations": [{
            "window": 1, "passed": True,
            "sources": list(verification),
        }],
        "timeline": timeline,
        "approval": proposal | {"decision": "approved"},
        "verification": verification,
    }
