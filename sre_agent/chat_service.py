"""LangChain orchestration and bounded, incident-isolated demo conversations."""
import asyncio
import json
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock, Thread
from time import monotonic
from typing import Literal
from uuid import uuid4

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.runnables import RunnableLambda
from langsmith import tracing_context
from pydantic import Field, field_validator

from .contracts import AppProfile, Contract
from .errors import exception_summary
from .investigation import compact_evidence, investigate_evidence
from .mcp_client import connect
from .planner import OpenAICompatibleCompletion
from .prompts import active_demo_incidents, system_messages
from .rag import retrieve_sections
from .replay_recovery import approve as approve_replay, propose as propose_replay
from .telemetry import MAX_CITATIONS, EvidenceBrief, TelemetryReplay, load_replay
from .tracing import RunTrace


ROOT = Path(__file__).resolve().parents[1]
HISTORY_MESSAGES = 8
SESSION_TTL = 3600
MAX_SESSIONS = 32


class ChatRequest(Contract):
    incident_id: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=2000)
    session_id: str | None = Field(default=None, min_length=1, max_length=64)
    refresh: bool = False

    @field_validator("incident_id", "message")
    @classmethod
    def trimmed(cls, value, info):
        value = value.strip()
        if not value:
            raise ValueError("incident ID and message cannot be blank")
        return value.upper() if info.field_name == "incident_id" else value


class ChatAnswer(Contract):
    answer: str = Field(min_length=1, max_length=6000)
    citations: list[str] = Field(max_length=MAX_CITATIONS)
    runbook_citations: list[str] = Field(max_length=6)
    next_checks: list[str] = Field(max_length=5)


class ApprovalRequest(Contract):
    session_id: str = Field(min_length=1, max_length=64)
    decision: Literal["approve", "reject"]


class ChatError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


@dataclass
class Conversation:
    incident_id: str
    brief: EvidenceBrief | None = None
    history: list[BaseMessage] = field(default_factory=list)
    last_used: float = field(default_factory=monotonic)
    lock: Lock = field(default_factory=Lock)
    autonomous: dict | None = None
    workflow_status: str = "idle"
    workflow_events: list[dict] = field(default_factory=list)
    workflow_result: dict | None = None
    workflow_error: str | None = None


def langchain_completion(complete):
    async def invoke(prompt):
        roles = {"system": "system", "human": "user", "ai": "assistant"}
        request = [{"role": roles[message.type], "content": message.content}
                   for message in prompt.to_messages()]
        raw = await complete(request)
        if not isinstance(raw, str) or len(raw) > 64000:
            raise ValueError("invalid or oversized LLM chat response")
        return raw

    return RunnableLambda(invoke)


def brief_answer(brief):
    lines = [brief.assessment, f"Status: {brief.status}. Confidence: {brief.confidence}.", brief.rationale]
    lines.extend(f"Alternative: {row.cause}. {row.reason}" for row in brief.alternatives)
    lines.extend(f"Evidence gap: {gap}" for gap in brief.gaps)
    return "\n\n".join(lines)


class IncidentChat:
    def __init__(
        self, database=None, root=ROOT, complete_factory=None,
        customer_id=None, active_incidents=None,
    ):
        self.database = database
        self.root = Path(root)
        self.complete_factory = complete_factory or (lambda: OpenAICompatibleCompletion(timeout=60))
        self.customer_id = customer_id
        self.active_incidents = tuple(
            active_incidents if active_incidents is not None else active_demo_incidents()
        )
        self.incidents = {}
        for path in sorted((self.root / "fixtures" / "evidence").glob("*.json")):
            replay = load_replay(path)
            if not isinstance(replay, TelemetryReplay):
                continue
            identifier = replay.alert.incident
            if identifier not in self.active_incidents:
                continue
            if identifier in self.incidents:
                raise ValueError(f"duplicate incident in chat catalog: {identifier}")
            self.incidents[identifier] = (path, replay.alert)
        missing = set(self.active_incidents) - set(self.incidents)
        if missing:
            raise ValueError("active incident fixtures not found: " + ", ".join(sorted(missing)))
        if not self.incidents:
            raise ValueError("no evidence incidents found; build the synthetic fixtures first")
        self.sessions = {}
        self.session_lock = Lock()
        self.investigation_chain = RunnableLambda(self._investigate)

    def catalog(self):
        return [alert.model_dump(mode="json") for _, alert in self.incidents.values()]

    def start_workflow(self, request):
        if request.session_id is not None:
            raise ChatError("Start a workflow without a session_id.", 400)
        identifier, conversation = self._conversation(request)
        conversation.workflow_status = "running"
        conversation.workflow_events = [{
            "operation": "workflow.started",
            "summary": f"Accepted {request.incident_id}; starting the replay investigation.",
        }]
        conversation.workflow_result = None
        conversation.workflow_error = None
        conversation.lock.release()

        def run():
            try:
                result = asyncio.run(self.reply(ChatRequest(
                    incident_id=request.incident_id,
                    message=request.message,
                    session_id=identifier,
                )))
                with self.session_lock:
                    current = self.sessions.get(identifier)
                    if current is not None:
                        current.workflow_result = result
                        current.workflow_status = (
                            "needs_approval"
                            if result.get("autonomous", {}).get("status") == "needs_approval"
                            else "complete"
                        )
                        current.workflow_events.append({
                            "operation": "workflow.complete",
                            "summary": current.workflow_status,
                        })
            except BaseException as exc:
                with self.session_lock:
                    current = self.sessions.get(identifier)
                    if current is not None:
                        current.workflow_status = "error"
                        current.workflow_error = exception_summary(exc)
                        current.workflow_events.append({
                            "operation": "workflow.error",
                            "summary": current.workflow_error,
                        })

        Thread(target=run, name=f"workflow-{identifier}", daemon=True).start()
        return {
            "session_id": identifier,
            "incident_id": request.incident_id,
            "status": "running",
        }

    def workflow_state(self, session_id):
        with self.session_lock:
            conversation = self.sessions.get(session_id)
            if conversation is None:
                raise ChatError("Workflow session expired or was not found.", 404)
            return {
                "session_id": session_id,
                "incident_id": conversation.incident_id,
                "status": conversation.workflow_status,
                "events": list(conversation.workflow_events),
                "result": conversation.workflow_result,
                "error": conversation.workflow_error,
            }

    def _conversation(self, request):
        if request.incident_id not in self.incidents:
            raise ChatError("Unknown incident ID. Choose an incident from the list.", 404)
        now = monotonic()
        with self.session_lock:
            for identifier, conversation in list(self.sessions.items()):
                if now - conversation.last_used > SESSION_TTL and not conversation.lock.locked():
                    del self.sessions[identifier]
            identifier = request.session_id
            if identifier is not None:
                conversation = self.sessions.get(identifier)
                if conversation is None:
                    raise ChatError("Chat session expired or was not found. Start a new chat.", 404)
                if conversation.incident_id != request.incident_id:
                    raise ChatError("This chat belongs to another incident. Start a new chat.", 409)
            else:
                if len(self.sessions) >= MAX_SESSIONS:
                    raise ChatError("The demo chat session limit is reached. Restart the server or wait for expiry.", 503)
                identifier = uuid4().hex
                conversation = Conversation(request.incident_id)
                self.sessions[identifier] = conversation
            if not conversation.lock.acquire(blocking=False):
                raise ChatError("A reply is already running for this chat. Wait for it to finish.", 409)
            return identifier, conversation

    async def _investigate(self, context):
        request, complete, events = context["request"], context["complete"], context["events"]
        emit = context.get("emit", events.append)
        path, alert = self.incidents[request.incident_id]
        profile = AppProfile.model_validate_json(
            (self.root / "profiles" / f"{alert.app}.json").read_bytes()
        )
        prompt = ChatPromptTemplate.from_messages([MessagesPlaceholder("messages")])
        chain = prompt | langchain_completion(complete)

        async def completion(messages):
            return await chain.ainvoke({"messages": messages})

        async with connect(path, telemetry=True, database=self.database) as read:
            return await investigate_evidence(
                profile, alert, read, completion, customer_id=self.customer_id,
                run_trace=RunTrace(emit), question=request.message,
                adaptive=alert.app == "payment-replay",
            )

    async def _followup(self, request, conversation, complete, events):
        brief = conversation.brief
        observations, supplied = compact_evidence(brief.evidence)
        trace = RunTrace(events.append)
        with trace.span("runbook.retrieve") as event:
            fresh = retrieve_sections(brief.alert.app, request.message, ())
            sections = {section.section_id: section for section in brief.runbooks + fresh}
            event["section_ids"] = list(sections)
        previous = brief.model_dump(mode="json", exclude={"evidence", "runbooks"})
        context = {
            "incident_brief": previous, "observations": observations,
            "runbook_excerpts": [section.model_dump() for section in sections.values()],
            "operator_question": request.message,
            "snapshot_only": True,
        }
        systems = system_messages(
            brief.alert.app, self.customer_id, stage="chat_followup",
            response_schema=ChatAnswer.model_json_schema(),
        )
        prompt = ChatPromptTemplate.from_messages([
            MessagesPlaceholder("systems"), MessagesPlaceholder("history"), ("human", "{context}"),
        ])

        def validate(raw):
            answer = ChatAnswer.model_validate_json(raw, strict=True)
            if not set(answer.citations) <= {row.id for row in supplied}:
                raise ValueError("chat response cites unknown incident evidence")
            if not set(answer.runbook_citations) <= set(sections):
                raise ValueError("chat response cites a runbook that was not retrieved")
            return answer

        chain = prompt | langchain_completion(complete) | RunnableLambda(validate)
        with trace.span("llm.chat_followup"):
            answer = await chain.ainvoke({
                "systems": systems,
                "history": conversation.history[-HISTORY_MESSAGES:],
                "context": json.dumps(context, allow_nan=False),
            })
        return answer, list(sections.values())

    async def reply(self, request):
        identifier, conversation = self._conversation(request)
        events = []
        def emit(event):
            events.append(event)
            conversation.workflow_events.append(event)
        try:
            complete = self.complete_factory()
            if conversation.brief is None or request.refresh:
                with tracing_context(enabled=False):
                    brief = await self.investigation_chain.ainvoke({
                        "request": request, "complete": complete, "events": events,
                        "emit": emit,
                    })
                conversation.brief = brief
                conversation.history.clear()
                conversation.autonomous = (
                    propose_replay(brief)
                    if brief.alert.app == "payment-replay"
                    else None
                )
                if conversation.autonomous:
                    for event in conversation.autonomous["timeline"]:
                        emit(event)
                supplied_runbooks = brief.runbooks
                answer = brief_answer(brief)
                citations, runbooks, checks = brief.citations, brief.runbook_citations, brief.next_checks
                phase = "diagnosis"
            else:
                with tracing_context(enabled=False):
                    result, supplied_runbooks = await self._followup(request, conversation, complete, events)
                answer = result.answer
                citations, runbooks, checks = result.citations, result.runbook_citations, result.next_checks
                phase = "followup"
            conversation.history.extend([
                HumanMessage(content=request.message),
                AIMessage(content=json.dumps({
                    "answer": answer, "citations": citations,
                    "runbook_citations": runbooks, "next_checks": checks,
                })),
            ])
            conversation.history = conversation.history[-HISTORY_MESSAGES:]
            return {
                "session_id": identifier, "incident_id": request.incident_id,
                "answer": answer, "citations": citations, "runbook_citations": runbooks,
                "next_checks": checks, "phase": phase, "activity": events,
                "brief": conversation.brief.model_dump(mode="json"),
                "runbooks": [section.model_dump() for section in supplied_runbooks],
                "autonomous": conversation.autonomous,
            }
        except BaseException:
            if conversation.brief is None and conversation.workflow_status != "running":
                with self.session_lock:
                    self.sessions.pop(identifier, None)
            raise
        finally:
            conversation.last_used = monotonic()
            conversation.lock.release()

    def decide_approval(self, request):
        with self.session_lock:
            conversation = self.sessions.get(request.session_id)
            if conversation is None or conversation.brief is None:
                raise ChatError("Workflow session expired or has no diagnosis.", 404)
            if conversation.workflow_status != "needs_approval":
                raise ChatError("This workflow is not awaiting an approval decision.", 409)
            if not conversation.lock.acquire(blocking=False):
                raise ChatError("A workflow operation is already running.", 409)
        try:
            approved = request.decision == "approve"
            previous = conversation.autonomous
            conversation.autonomous = approve_replay(
                conversation.brief, previous, approved,
            )
            conversation.workflow_result["autonomous"] = conversation.autonomous
            conversation.workflow_events.extend(
                conversation.autonomous["timeline"][len(previous["timeline"]):]
            )
            conversation.workflow_result["phase"] = "approval-result"
            conversation.workflow_status = (
                "complete" if approved else "escalated"
            )
            return conversation.workflow_result
        finally:
            conversation.last_used = monotonic()
            conversation.lock.release()
