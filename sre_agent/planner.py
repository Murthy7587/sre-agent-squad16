"""Planners may select an available metric or stop by returning None."""
from typing import Protocol
from .contracts import Alert, Evidence, Probe


class Planner(Protocol):
    async def choose(self, alert: Alert, remaining: tuple[Probe, ...],
                     evidence: tuple[Evidence, ...]) -> str | None: ...


class DeterministicPlanner:
    async def choose(self, alert, remaining, evidence):
        return remaining[0].metric if remaining else None


class LLMPlanner:
    """Implement the provider call here; preserve the Planner return contract."""
    async def choose(self, alert, remaining, evidence):
        raise NotImplementedError("LLM planner placeholder: provider adapter is not configured")
