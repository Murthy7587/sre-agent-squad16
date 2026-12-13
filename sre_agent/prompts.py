"""Provider-neutral messages for one read-only planning turn."""
import json
from pathlib import Path
from typing import Literal
from pydantic import TypeAdapter
from .contracts import Contract

PROMPT_VERSION = "incident-investigator-v4"
_REGISTRY_DIR = Path(__file__).parent / "prompt_registry"


def _safe_registry_file(relative_path: str) -> Path:
    candidate = (_REGISTRY_DIR / relative_path).resolve()
    root = _REGISTRY_DIR.resolve()
    if root not in candidate.parents:
        raise ValueError("prompt registry entry escapes the registry")
    if not candidate.is_file():
        raise ValueError("prompt registry entry not found")
    return candidate


def application_resource(app, key):
    manifest = json.loads(_safe_registry_file("manifest.json").read_text(encoding="utf-8"))
    application = manifest["applications"].get(app)
    if not application or key not in application:
        raise ValueError(f"no registered {key} for application {app}")
    return _safe_registry_file(application[key]).read_text(encoding="utf-8")


def active_demo_incidents():
    manifest = json.loads(_safe_registry_file("manifest.json").read_text(encoding="utf-8"))
    incidents = manifest.get("active_demo_incidents")
    if (
        not isinstance(incidents, list)
        or not incidents
        or any(not isinstance(value, str) or not value.strip() for value in incidents)
        or len(set(incidents)) != len(incidents)
    ):
        raise ValueError("prompt manifest has an invalid active_demo_incidents list")
    return tuple(incidents)


def active_runbook_applications():
    manifest = json.loads(_safe_registry_file("manifest.json").read_text(encoding="utf-8"))
    apps = manifest.get("active_runbook_applications")
    if not isinstance(apps, list) or not apps:
        raise ValueError("prompt manifest has an invalid active_runbook_applications list")
    return tuple(apps)


def system_messages(app=None, customer_id=None, stage="planning", response_schema=None):
    """Keep host instructions separate from allowlisted domain guidance."""
    manifest_path = _safe_registry_file("manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if stage not in manifest["stages"]:
        raise ValueError("unknown prompt stage")
    base = manifest["base"]
    sre = [
        _safe_registry_file(base["system"]).read_text(encoding="utf-8").strip(),
        _safe_registry_file(base["rules"]).read_text(encoding="utf-8").strip(),
        "## Current stage: " + stage + "\n"
        + _safe_registry_file(manifest["stages"][stage]).read_text(encoding="utf-8").strip(),
    ]
    if response_schema is not None:
        sre.append("Response JSON schema (including field limits):\n"
                   + json.dumps(response_schema, allow_nan=False))
    messages = [{"role": "system", "content": "\n\n".join(sre)}]

    domain = []
    application = manifest["applications"].get(app)
    if application:
        domain.append(
            _safe_registry_file(application["prompt"]).read_text(encoding="utf-8").strip()
        )

    customer = manifest["customers"].get(customer_id) if customer_id else None
    if customer:
        domain.append(
            _safe_registry_file(customer["prompt"]).read_text(encoding="utf-8").strip()
        )
    if domain:
        messages.append({"role": "system", "content": "\n\n".join(domain)})
    if sum(len(message["content"]) for message in messages) > 32000:
        raise ValueError("composed system prompt exceeds 32000 characters")
    return messages


def load_system_prompt(app=None, customer_id=None, stage="planning"):
    """Combined view retained for prompt inspection and existing integrations."""
    return "\n\n".join(message["content"] for message in system_messages(app, customer_id, stage))


SYSTEM_PROMPT = load_system_prompt("payments")


class ReadMetric(Contract):
    action: Literal["read_metric"]
    metric: str


class Stop(Contract):
    action: Literal["stop"]


_ACTION = TypeAdapter(ReadMetric | Stop)


class Diagnosis(Contract):
    assessment: str
    rationale: str


def messages(alert, remaining, evidence, runbook_excerpts=(), customer_id=None):
    if any((row.app, row.incident) != (alert.app, alert.incident) for row in evidence):
        raise ValueError("planner evidence scope mismatch")
    context = {
        "alert": alert.model_dump(),
        "remaining_probes": [probe.model_dump() for probe in remaining],
        "observations": [row.model_dump(include={"id", "metric", "value"}) for row in evidence],
        "runbook_excerpts": list(runbook_excerpts),
    }
    return system_messages(alert.app, customer_id) + [
        {"role": "user", "content": json.dumps(context, allow_nan=False)},
    ]


def parse_action(raw, remaining):
    if not isinstance(raw, str) or len(raw) > 2048:
        raise ValueError("invalid planner response")
    try:
        action = _ACTION.validate_json(raw, strict=True)
    except ValueError:
        raise ValueError("invalid planner action schema") from None
    if isinstance(action, Stop):
        return None
    if action.metric not in {probe.metric for probe in remaining}:
        raise ValueError("planner selected unavailable metric")
    return action.metric


_DIAGNOSIS = TypeAdapter(Diagnosis)


def diagnosis_messages(alert, probes, evidence, gaps, customer_id=None):
    context = {
        "alert": alert.model_dump(),
        "configured_probes": [probe.model_dump() for probe in probes],
        "observations": [
            row.model_dump(include={"id", "metric", "value"})
            for row in evidence
        ],
        "evidence_gaps": list(gaps),
    }
    return system_messages(
        alert.app, customer_id, stage="threshold_diagnosis",
        response_schema=Diagnosis.model_json_schema(),
    ) + [
        {"role": "user", "content": json.dumps(context, allow_nan=False)},
    ]


def parse_diagnosis(raw):
    if not isinstance(raw, str) or len(raw) > 2048:
        raise ValueError("invalid diagnosis response")
    try:
        diagnosis = _DIAGNOSIS.validate_json(raw, strict=True)
    except ValueError:
        raise ValueError("invalid diagnosis schema") from None
    if not diagnosis.assessment.strip() or not diagnosis.rationale.strip():
        raise ValueError("diagnosis fields must not be empty")
    return diagnosis
