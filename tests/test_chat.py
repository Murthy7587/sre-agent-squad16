import asyncio
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from pydantic import ValidationError

from sre_agent.chat import ChatServer
from sre_agent.chat_service import (
    ChatError, ChatRequest, HISTORY_MESSAGES, IncidentChat, SESSION_TTL,
)
from sre_agent.planner import OpenAICompatibleCompletion
from sre_agent.telemetry import TOOLS, TelemetryBatch, load_replay
from sre_agent.telemetry_store import TelemetryStore, seed_database


ROOT = Path(__file__).resolve().parents[1]


def model_reply(messages):
    context = json.loads(messages[-1]["content"])
    if "incident_brief" in context:
        return json.dumps({
            "answer": "The sampled pool-acquisition failure happened before processor dispatch.",
            "citations": [context["observations"][0]["id"]],
            "runbook_citations": [context["runbook_excerpts"][-1]["section_id"]],
            "next_checks": ["Compare effective connection limits across gateway instances read-only."],
        })
    incident = context["alert"]["incident"]
    return json.dumps({
        "status": "likely", "confidence": "medium",
        "assessment": "Gateway pool contention is the likely cause." if incident == "P02"
                      else "JWT audience policy mismatch is rejecting authorization requests.",
        "rationale": "The configuration changed before the observed request failures.",
        "citations": [f"{incident}-D001", f"{incident}-L000"],
        "runbook_citations": ["PAY-LOG-pool" if incident == "P02" else "PAY-SEC-auth-policy"],
        "alternatives": [], "next_checks": ["Compare the effective configuration read-only."],
    })


@asynccontextmanager
async def sqlite_connection(path, *, telemetry, database=None):
    assert telemetry
    store = TelemetryStore(path=database) if database else TelemetryStore(replay=load_replay(path))

    async def read(tool, alert, services):
        payload = store.query(TOOLS[tool], alert.app, alert.incident, services,
                              alert.start.isoformat(), alert.end.isoformat())
        return TelemetryBatch.model_validate_json(json.dumps(payload))

    try:
        yield read
    finally:
        store.close()


class ChatTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.complete = AsyncMock(side_effect=model_reply)
        self.chat = IncidentChat(
            complete_factory=lambda: self.complete,
            active_incidents=[f"P{index:02}" for index in range(1, 7)],
        )
        self.connection = patch("sre_agent.chat_service.connect", side_effect=sqlite_connection).start()
        self.addCleanup(patch.stopall)

    async def start_chat(self, incident="P02"):
        return await self.chat.reply(ChatRequest(incident_id=incident, message="Explain the incident."))

    async def test_initial_diagnosis_and_grounded_followup_use_langchain(self):
        first = await self.chat.reply(ChatRequest(incident_id=" p02 ", message=" Explain this incident. "))
        self.assertEqual(first["phase"], "diagnosis")
        self.assertEqual(first["brief"]["calls"], 4)
        self.assertRegex(first["session_id"], r"^[0-9a-f]{32}$")
        self.assertEqual([row["operation"] for row in first["activity"]], [
            "mcp.read_logs", "mcp.read_traces", "mcp.read_metrics", "mcp.read_deployments",
            "runbook.retrieve", "llm.diagnose",
        ])
        initial = self.complete.await_args.args[0]
        self.assertEqual([row["role"] for row in initial], ["system", "system", "user"])
        self.assertEqual(json.loads(initial[-1]["content"])["operator_question"], "Explain this incident.")
        result = await self.chat.reply(ChatRequest(
            incident_id="P02", session_id=first["session_id"], message="Could TLS certificate rotation explain this?",
        ))
        self.assertEqual(result["phase"], "followup")
        self.assertEqual(result["session_id"], first["session_id"])
        self.assertEqual(self.connection.call_count, 1)
        self.assertEqual(self.complete.await_count, 2)
        messages = self.complete.await_args.args[0]
        self.assertEqual([row["role"] for row in messages], ["system", "system", "user", "assistant", "user"])
        self.assertIn("Current stage: chat_followup", messages[0]["content"])
        self.assertIn("Payments application prompt", messages[1]["content"])
        context = json.loads(messages[-1]["content"])
        self.assertTrue(context["snapshot_only"])
        self.assertTrue(all(row["incident"] == "P02" for row in context["observations"]))
        initial_sections = {row["section_id"] for row in first["runbooks"]}
        final_sections = {row["section_id"] for row in result["runbooks"]}
        self.assertTrue(final_sections - initial_sections)
        self.assertTrue(set(result["runbook_citations"]) <= final_sections)
        self.assertEqual([row["operation"] for row in result["activity"]], ["runbook.retrieve", "llm.chat_followup"])

    async def test_sessions_are_isolated_and_refresh_resets_history(self):
        first = await self.start_chat()
        second = await self.start_chat("P04")
        self.assertNotEqual(first["session_id"], second["session_id"])
        messages = self.complete.await_args.args[0]
        self.assertNotIn("P02-", json.dumps(messages))
        with self.assertRaises(ChatError) as error:
            await self.chat.reply(ChatRequest(incident_id="P04", message="Explain", session_id=first["session_id"]))
        self.assertEqual(error.exception.status, 409)
        await self.chat.reply(ChatRequest(incident_id="P02", message="Why?", session_id=first["session_id"]))
        refreshed = await self.chat.reply(ChatRequest(
            incident_id="P02", message="Reassess", session_id=first["session_id"], refresh=True,
        ))
        self.assertEqual(refreshed["phase"], "diagnosis")
        self.assertEqual(self.connection.call_count, 3)
        self.assertEqual(len(self.chat.sessions[first["session_id"]].history), 2)
        self.assertEqual(len(self.chat.sessions[second["session_id"]].history), 2)
        self.assertEqual(len(self.complete.await_args.args[0]), 3)

    async def test_bounded_history_and_concurrent_request_rejection(self):
        first = await self.start_chat()
        request = ChatRequest(incident_id="P02", message="Why?", session_id=first["session_id"])
        for _ in range(6):
            await self.chat.reply(request)
        conversation = self.chat.sessions[first["session_id"]]
        self.assertEqual(len(conversation.history), HISTORY_MESSAGES)
        self.assertEqual(len(self.complete.await_args.args[0]), HISTORY_MESSAGES + 3)
        started, release = asyncio.Event(), asyncio.Event()

        async def blocking(messages):
            started.set()
            await release.wait()
            return model_reply(messages)

        self.complete.side_effect = blocking
        pending = asyncio.create_task(self.chat.reply(request))
        await asyncio.wait_for(started.wait(), timeout=10)
        try:
            with self.assertRaises(ChatError) as error:
                await self.chat.reply(request)
            self.assertEqual(error.exception.status, 409)
        finally:
            release.set()
            await pending
        self.assertFalse(conversation.lock.locked())

    async def test_bad_model_outputs_do_not_enter_conversation_history(self):
        first = await self.start_chat()
        request = ChatRequest(incident_id="P02", message="Explain", session_id=first["session_id"])
        valid = {"answer": "Pool wait", "citations": ["P02-L000"],
                 "runbook_citations": ["PAY-LOG-pool"], "next_checks": []}
        bad = [valid | {"citations": ["P04-L000"]},
               valid | {"runbook_citations": ["FAKE-SEC-999"]},
               valid | {"action": "write_config"}]
        for response in [json.dumps(row) for row in bad] + ["not JSON", "x" * 64001]:
            self.complete.side_effect = None
            self.complete.return_value = response
            with self.subTest(response=response[:100]), self.assertRaises(ValueError):
                await self.chat.reply(request)
            conversation = self.chat.sessions[first["session_id"]]
            self.assertEqual(len(conversation.history), 2)
            self.assertFalse(conversation.lock.locked())

    async def test_failed_initial_request_releases_session_and_does_not_fallback(self):
        self.complete.side_effect = RuntimeError("provider unavailable")
        with self.assertRaisesRegex(RuntimeError, "provider unavailable"):
            await self.start_chat()
        self.assertEqual(self.chat.sessions, {})
        self.complete.side_effect = model_reply
        result = await self.start_chat()
        self.assertEqual(result["phase"], "diagnosis")

    async def test_followup_remembers_checks_and_failed_refresh_preserves_snapshot(self):
        first = await self.start_chat()
        request = ChatRequest(incident_id="P02", message="What next?", session_id=first["session_id"])
        previous = await self.chat.reply(request)
        await self.chat.reply(request.model_copy(update={"message": "Explain your previous suggested check."}))
        messages = self.complete.await_args.args[0]
        remembered = json.loads(messages[-2]["content"])
        self.assertEqual(remembered["next_checks"], previous["next_checks"])
        self.assertEqual(remembered["citations"], previous["citations"])
        conversation = self.chat.sessions[first["session_id"]]
        brief, history = conversation.brief, list(conversation.history)
        self.complete.side_effect = RuntimeError("provider unavailable")
        with self.assertRaisesRegex(RuntimeError, "provider unavailable"):
            await self.chat.reply(request.model_copy(update={"refresh": True}))
        self.assertIs(conversation.brief, brief)
        self.assertEqual(conversation.history, history)
        self.assertFalse(conversation.lock.locked())

    async def test_invalid_ids_expiry_and_session_capacity(self):
        for request in [ChatRequest(incident_id="UNKNOWN", message="Explain"),
                        ChatRequest(incident_id="P02", message="Explain", session_id="missing")]:
            with self.assertRaises(ChatError) as error:
                await self.chat.reply(request)
            self.assertEqual(error.exception.status, 404)
        self.complete.assert_not_awaited()
        with patch("sre_agent.chat_service.MAX_SESSIONS", 1):
            first = await self.start_chat()
            with self.assertRaises(ChatError) as error:
                await self.start_chat()
            self.assertEqual(error.exception.status, 503)
            self.chat.sessions[first["session_id"]].last_used -= SESSION_TTL + 1
            second = await self.start_chat()
            self.assertNotEqual(first["session_id"], second["session_id"])
            self.assertNotIn(first["session_id"], self.chat.sessions)

    def test_chat_request_rejects_empty_oversized_and_unknown_inputs(self):
        for data in [{"message": " "}, {"message": "x" * 2001}, {"message": "Explain", "action": "write"}]:
            with self.subTest(data=str(data)[:100]), self.assertRaises(ValidationError):
                ChatRequest.model_validate({"incident_id": "P02"} | data)


class ChatHTTPTests(unittest.TestCase):
    def test_browser_api_real_mcp_sqlite_and_local_http_provider(self):
        provider_messages = []

        class Provider(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                provider_messages.append(body["messages"])
                result = model_reply(body["messages"])
                context = json.loads(body["messages"][-1]["content"])
                if context["operator_question"] == "bad-citation":
                    result = result.replace("P02-D001", "P99-FAKE")
                payload = json.dumps({"choices": [{"message": {"content": result}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *_):
                pass

        with TemporaryDirectory() as temporary:
            database = Path(temporary) / "telemetry.db"
            seed_database(database, [load_replay(path) for path in (ROOT / "fixtures/evidence").glob("*.json")])
            provider = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
            provider_thread = Thread(target=provider.serve_forever, daemon=True)
            provider_thread.start()
            endpoint = f"http://127.0.0.1:{provider.server_port}/v1"
            chat = IncidentChat(database=database, complete_factory=lambda: OpenAICompatibleCompletion(
                api_key="local-test-key", model="test-model", endpoint=endpoint,
            ), active_incidents=[f"P{index:02}" for index in range(1, 7)])
            server = ChatServer(("127.0.0.1", 0), chat)
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with httpx.Client(base_url=f"http://127.0.0.1:{server.server_port}", timeout=60, trust_env=False) as client:
                    page = client.get("/")
                    self.assertEqual(page.status_code, 200)
                    self.assertIn("SRE agent at work", page.text)
                    self.assertIn("Incoming ICMs", page.text)
                    self.assertEqual(len(client.get("/api/icms").json()), 6)
                    self.assertEqual(client.get("/api/icms/ICM-48213").json()["id"], "ICM-48213")
                    self.assertNotIn("local-test-key", page.text)
                    self.assertEqual([row["incident"] for row in client.get("/api/incidents").json()],
                                     ["P01", "P02", "P03", "P04", "P05", "P06"])
                    request = {"incident_id": "P02", "message": "Investigate this incident"}
                    initial = client.post("/api/chat", json=request)
                    self.assertEqual(initial.status_code, 200, initial.text)
                    data = initial.json()
                    self.assertTrue(all(row["incident"] == "P02" and row["app"] == "payments"
                                        for row in data["brief"]["evidence"]))
                    self.assertTrue(all(row.get("backend") == "sqlite" for row in data["activity"][:4]))
                    followup = client.post("/api/chat", json=request | {
                        "message": "Why not processor latency?", "session_id": data["session_id"],
                    })
                    self.assertEqual(followup.status_code, 200, followup.text)
                    self.assertEqual(followup.json()["phase"], "followup")
                    self.assertEqual(len(provider_messages), 2)
                    self.assertEqual(client.post("/api/chat", json=request | {"incident_id": "UNKNOWN"}).status_code, 404)
                    self.assertEqual(client.post("/api/chat", json=request | {"action": "write"}).status_code, 400)
                    self.assertEqual(client.post("/api/chat", json=request, headers={"Origin": "https://unrelated.example"}).status_code, 403)
                    self.assertEqual(client.post("/api/chat", content="plain text").status_code, 415)
                    self.assertEqual(client.post("/api/chat", json=request | {"message": "x" * 9000}).status_code, 413)
                    self.assertEqual(client.get("/does-not-exist").status_code, 404)
                    with self.assertLogs("sre_agent.chat", level="ERROR"):
                        failed = client.post("/api/chat", json=request | {"message": "bad-citation"})
                    self.assertEqual(failed.status_code, 502)
                    self.assertIn("Investigation failed", failed.json()["error"])
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=10)
                provider.shutdown()
                provider.server_close()
                provider_thread.join(timeout=10)


if __name__ == "__main__":
    unittest.main()
