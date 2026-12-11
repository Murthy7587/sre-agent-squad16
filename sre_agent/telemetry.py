"""Contracts for the synthetic, multi-source evidence investigation."""
import json
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from .contracts import Alert, Contract, Replay


EvidenceKind = Literal["log", "metric", "trace", "deployment"]
TOOLS = {
    "read_logs": "log",
    "read_traces": "trace",
    "read_metrics": "metric",
    "read_deployments": "deployment",
}
MAX_RECORDS_PER_TOOL = 200
MAX_CITATIONS = MAX_RECORDS_PER_TOOL * len(TOOLS)


class TelemetryAlert(Alert):
    service: str = Field(min_length=1)
    start: AwareDatetime
    end: AwareDatetime

    @model_validator(mode="after")
    def valid_window(self):
        if self.start >= self.end:
            raise ValueError("incident start must precede end")
        return self


class TelemetryRecord(Contract):
    id: str = Field(min_length=1)
    app: str
    incident: str
    service: str = Field(min_length=1)
    timestamp: AwareDatetime
    source: str = Field(min_length=1)
    kind: EvidenceKind
    message: str = Field(min_length=1, max_length=8000)
    level: Literal["DEBUG", "INFO", "WARN", "ERROR"] = "INFO"
    trace_id: str | None = None
    duration_ms: float | None = Field(default=None, ge=0)
    metric: str | None = None
    value: float | None = None
    unit: str | None = None

    @model_validator(mode="after")
    def required_payload(self):
        if self.kind == "metric" and (
            not self.metric or self.value is None or not self.unit
        ):
            raise ValueError("metric evidence requires metric, value and unit")
        if self.kind == "trace" and (not self.trace_id or self.duration_ms is None):
            raise ValueError("trace evidence requires trace_id and duration_ms")
        return self


class TelemetryReplay(Contract):
    alert: TelemetryAlert
    telemetry: list[TelemetryRecord] = Field(max_length=10000)


class TelemetryBatch(Contract):
    records: list[TelemetryRecord] = Field(max_length=MAX_RECORDS_PER_TOOL)
    total: int = Field(ge=0)
    backend: Literal["sqlite"] = "sqlite"

    @model_validator(mode="after")
    def valid_total(self):
        if self.total < len(self.records):
            raise ValueError("telemetry total is smaller than the returned records")
        return self


class ApplicationPack(Contract):
    app: str
    services: list[str] = Field(min_length=1)
    dependencies: dict[str, list[str]]


class RunbookSection(Contract):
    section_id: str
    app: str
    version: str
    title: str
    text: str


class Alternative(Contract):
    cause: str = Field(min_length=1, max_length=300)
    reason: str = Field(min_length=1, max_length=1500)
    citations: list[str] = Field(max_length=MAX_CITATIONS)


class EvidenceDiagnosis(Contract):
    status: Literal["likely", "inconclusive"]
    confidence: Literal["low", "medium", "high"]
    assessment: str = Field(min_length=1, max_length=500)
    rationale: str = Field(min_length=1, max_length=4000)
    citations: list[str] = Field(max_length=MAX_CITATIONS)
    runbook_citations: list[str] = Field(max_length=6)
    alternatives: list[Alternative] = Field(max_length=4)
    next_checks: list[str] = Field(min_length=1, max_length=5)


class EvidenceBrief(EvidenceDiagnosis):
    alert: TelemetryAlert
    analysis_source: Literal["llm"] = "llm"
    evidence: list[TelemetryRecord]
    runbooks: list[RunbookSection]
    gaps: list[str]
    calls: int

    @model_validator(mode="after")
    def valid_references(self):
        ids = {row.id for row in self.evidence}
        if len(ids) != len(self.evidence):
            raise ValueError("duplicate evidence ID")
        if any(
            (row.app, row.incident) != (self.alert.app, self.alert.incident)
            or not self.alert.start <= row.timestamp < self.alert.end
            for row in self.evidence
        ):
            raise ValueError("evidence outside incident scope or window")
        citations = self.citations + [
            citation for alternative in self.alternatives for citation in alternative.citations
        ]
        if not set(citations) <= ids:
            raise ValueError("diagnosis cites unknown evidence")
        sections = {section.section_id for section in self.runbooks}
        if any(section.app != self.alert.app for section in self.runbooks):
            raise ValueError("runbook application mismatch")
        if not set(self.runbook_citations) <= sections:
            raise ValueError("diagnosis cites a runbook that was not retrieved")
        if self.status == "likely" and (not self.citations or not self.runbook_citations):
            raise ValueError("likely diagnosis requires evidence and runbook citations")
        if self.confidence == "high" and (self.gaps or self.status == "inconclusive"):
            raise ValueError("high confidence requires a likely diagnosis without evidence gaps")
        return self


def load_replay(path: Path) -> Replay | TelemetryReplay:
    raw = path.read_bytes()
    model = TelemetryReplay if "telemetry" in json.loads(raw) else Replay
    return model.model_validate_json(raw)


