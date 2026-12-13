"""LangChain planner for bounded evidence exploration."""
import json
from typing import Literal

from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.runnables import RunnableLambda
from pydantic import Field

from .contracts import Contract
from .prompts import system_messages


class AdaptiveAction(Contract):
    action: Literal[
        "read_logs", "read_traces", "read_metrics",
        "read_deployments", "retrieve_runbook", "stop",
    ]
    reason: str = Field(min_length=1, max_length=500)


TOOLS = {
    "read_logs": "Read scoped logs and error signatures.",
    "read_traces": "Read scoped request/dependency spans.",
    "read_metrics": "Read scoped impact and system metrics.",
    "read_deployments": "Read scoped changes/configuration evidence.",
    "retrieve_runbook": "Retrieve matching runbook sections from RAG.",
    "stop": "Stop collection when more evidence is unlikely to change the diagnosis.",
}


def runnable(complete):
    async def invoke(prompt):
        request = [
            {"role": "system" if message.type == "system" else "user",
             "content": message.content}
            for message in prompt.to_messages()
        ]
        raw = await complete(request)
        if not isinstance(raw, str) or len(raw) > 64000:
            raise ValueError("invalid adaptive planner response")
        return AdaptiveAction.model_validate_json(raw, strict=True)
    return RunnableLambda(invoke)


async def select_action(app, alert, pack, complete, available, observations,
                        gaps, sections, history, customer_id=None):
    context = {
        "alert": alert.model_dump(mode="json"),
        "application_pack": pack.model_dump(),
        "available_actions": {
            name: TOOLS[name] for name in available if name in TOOLS
        },
        "completed_actions": history,
        "observations": observations,
        "evidence_gaps": gaps,
        "runbook_excerpts": [section.model_dump() for section in sections],
    }
    prompt = ChatPromptTemplate.from_messages([
        MessagesPlaceholder("systems"), ("human", "{context}"),
    ])
    chain = prompt | runnable(complete)
    action = await chain.ainvoke({
        "systems": system_messages(
            app, customer_id, stage="adaptive_planning",
            response_schema=AdaptiveAction.model_json_schema(),
        ),
        "context": json.dumps(context, allow_nan=False),
    })
    if action.action not in available:
        raise ValueError(f"adaptive planner selected unavailable action: {action.action}")
    return action
