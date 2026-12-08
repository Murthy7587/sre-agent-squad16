from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Probe(Contract):
    metric: str = Field(min_length=1)
    above: float
    hypothesis: str = Field(min_length=1)


class AppProfile(Contract):
    app: str
    probes: list[Probe] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def distinct_metrics(self):
        if len({p.metric for p in self.probes}) != len(self.probes):
            raise ValueError("duplicate metric")
        return self


class Alert(Contract):
    app: str
    incident: str
    symptom: str


class Evidence(Contract):
    id: str = Field(min_length=1)
    app: str
    incident: str
    metric: str
    value: float
    source: str


class Replay(Contract):
    alert: Alert
    evidence: list[Evidence]


class IncidentBrief(Contract):
    alert: Alert
    status: Literal["supported", "inconclusive"]
    assessment: str
    citations: list[str]
    evidence: list[Evidence]
    calls: int
    gaps: list[str]
    trace: list[str]

    @model_validator(mode="after")
    def check_citations(self):
        ids = {e.id for e in self.evidence}
        if len(ids) != len(self.evidence) or any(
            (e.app, e.incident) != (self.alert.app, self.alert.incident) for e in self.evidence
        ):
            raise ValueError("ambiguous or out-of-scope evidence")
        if not set(self.citations) <= ids or (self.status == "supported" and not self.citations):
            raise ValueError("unsupported citation")
        return self
