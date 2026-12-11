"""Planners may select an available metric or stop by returning None."""
import os
import json
import sys
from typing import Protocol
import httpx
from .prompts import (
    diagnosis_messages,
    messages,
    parse_action,
    parse_diagnosis,
)
from .contracts import Alert, Evidence, Probe


class Planner(Protocol):
    async def choose(self, alert: Alert, remaining: tuple[Probe, ...],
                     evidence: tuple[Evidence, ...]) -> str | None: ...


class DeterministicPlanner:
    async def choose(self, alert, remaining, evidence):
        return remaining[0].metric if remaining else None


class OpenAICompatibleCompletion:
    """Call an OpenAI or Azure OpenAI chat-completions endpoint."""

    def __init__(
        self,
        api_key=None,
        model=None,
        endpoint=None,
        api_version=None,
        timeout=30,
        client=None,
    ):
        self.api_key = api_key or os.getenv("SRE_AGENT_LLM_API_KEY")
        self.model = model or os.getenv("SRE_AGENT_LLM_MODEL")
        self.endpoint = endpoint or os.getenv("SRE_AGENT_LLM_ENDPOINT")
        self.api_version = api_version or os.getenv(
            "SRE_AGENT_LLM_API_VERSION", "2024-10-21"
        )
        self.timeout = timeout
        self.client = client

        if not self.api_key:
            raise ValueError("SRE_AGENT_LLM_API_KEY is required for the llm planner")
        if not self.model:
            raise ValueError("SRE_AGENT_LLM_MODEL is required for the llm planner")

    def _request(self):
        if self.endpoint:
            endpoint = self.endpoint.rstrip("/")
        else:
            endpoint = "https://api.openai.com/v1"

        if ".openai.azure.com" in endpoint:
            if endpoint.endswith("/chat/completions"):
                url = endpoint
            else:
                url = (
                    f"{endpoint}/openai/deployments/{self.model}/"
                    f"chat/completions?api-version={self.api_version}"
                )
            headers = {"api-key": self.api_key}
        else:
            url = (
                endpoint
                if endpoint.endswith("/chat/completions")
                else f"{endpoint}/chat/completions"
            )
            headers = {"Authorization": f"Bearer {self.api_key}"}
        return url, headers

    async def __call__(self, messages):
        url, headers = self._request()
        payload = {
            "model": self.model,
            "messages": messages,
        }
        owns_client = self.client is None
        client = self.client or httpx.AsyncClient(timeout=self.timeout)
        try:
            response = await client.post(
                url,
                headers={**headers, "Content-Type": "application/json"},
                json=payload,
            )
            try:
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                detail = response.text.strip().replace("\n", " ")
                if len(detail) > 1000:
                    detail = detail[:1000] + "..."
                raise ValueError(
                    f"LLM provider returned HTTP {response.status_code}: {detail}"
                ) from exc
        finally:
            if owns_client:
                await client.aclose()

        body = response.json()
        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ValueError("LLM response did not contain assistant message content") from exc
        if os.getenv("SRE_AGENT_LLM_DEBUG") == "1":
            print(
                json.dumps(
                    {"llm_response": content},
                    ensure_ascii=False,
                ),
                file=sys.stderr,
            )
        return content


class LLMPlanner:
    """Inject an async completion callback that accepts role-separated messages."""
    def __init__(self, complete=None, runbook_excerpts=(), customer_id=None):
        self.complete = complete
        self.runbook_excerpts = tuple(runbook_excerpts)
        self.customer_id = customer_id

    async def choose(self, alert, remaining, evidence):
        if self.complete is None:
            raise NotImplementedError("LLM planner placeholder: provider adapter is not configured")
        request = messages(alert, remaining, evidence, self.runbook_excerpts, self.customer_id)
        return parse_action(await self.complete(request), remaining)

    async def diagnose(self, alert, probes, evidence, gaps):
        if self.complete is None:
            raise NotImplementedError("LLM planner placeholder: provider adapter is not configured")
        request = diagnosis_messages(
            alert,
            probes,
            evidence,
            gaps,
            self.customer_id,
        )
        return parse_diagnosis(await self.complete(request))
