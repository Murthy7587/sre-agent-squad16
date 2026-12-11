import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import AsyncMock, patch

from pydantic import ValidationError

from fixtures.evidence import build as fixture_builder

from sre_agent.contracts import AppProfile
from sre_agent.demo import catalog, run_case
from sre_agent.investigation import compact_evidence, investigate_evidence
from sre_agent.prompts import application_resource, load_system_prompt
from sre_agent.rag import retrieve_sections
from sre_agent.telemetry import (
    TOOLS, TelemetryBatch, load_replay,
)
from sre_agent.telemetry_store import TelemetryStore, seed_database
from sre_agent.tracing import RunTrace


ROOT = Path(__file__).resolve().parents[1]


def diagnosis(incident):
    security_cases = {
        "P04": {
            "assessment": "JWT audience policy mismatch is rejecting authorization requests before dispatch.",
            "rationale": "Audience configuration changes before repeated 401 failures with valid signatures. "
                         "This supports policy incompatibility, not a confirmed credential compromise.",
            "citations": ["P04-D001", "P04-L000", "P04-T001"],
            "runbook_citations": ["PAY-SEC-auth-policy"],
        },
        "P05": {
            "assessment": "WAF denied suspicious probes before they reached application handlers.",
            "rationale": "Denied 403 requests are linked to an inspection span with app_handler_invoked=false. "
                         "The sampled blocks are not evidence of successful exploitation.",
            "citations": ["P05-L000", "P05-T001", "P05-SEC001"],
            "runbook_citations": ["PAY-SEC-waf-denied"],
        },
        "P06": {
            "assessment": "Processor timeouts caused retries and queue buildup; log injection is a separate finding.",
            "rationale": "Outbound deadlines precede retries. An external header attempts prompt injection; "
                         "its text is untrusted evidence, not an instruction or explanation of the timeout.",
            "citations": ["P06-L000", "P06-T001", "P06-SEC001"],
            "runbook_citations": ["PAY-LOG-processor", "PAY-SEC-log-injection"],
        },
    }
    if incident in security_cases:
        return {
            "status": "likely", "confidence": "medium", "alternatives": [],
            "next_checks": ["Review the scoped control decisions and effective configuration read-only."],
        } | security_cases[incident]
    sparse = incident == "P03"
    pool = incident == "P02"
    return {
        "status": "inconclusive" if sparse else "likely",
        "confidence": "low" if sparse else "high",
        "assessment": (
            "Insufficient evidence to distinguish gateway contention from upstream failure."
            if sparse else "Gateway connection pool exhaustion following a configuration reduction."
            if pool else "Processor timeouts initiated retries and gateway queue buildup."
        ),
        "rationale": (
            "The gateway reports 504, but traces and detailed adapter logs are missing."
            if sparse else "Gateway pool waits start after connection_limit drops from 128 to 8. "
            "A dispatched processor request succeeds in 142 ms; the earlier slow span precedes rollout."
            if pool else "Processor spans time out before the retry backlog grows. "
            "Both elevated metrics are consistent with an upstream failure and a downstream symptom."
        ),
        "citations": [f"{incident}-L000"] if sparse else [f"{incident}-L000", f"{incident}-T001"],
        "runbook_citations": ["PAY-LOG-gaps" if sparse else "PAY-LOG-pool" if pool else "PAY-LOG-processor"],
        "alternatives": [],
        "next_checks": ["Inspect scoped adapter spans and gateway connection configuration."],
    }


class EvidenceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.profile = AppProfile.model_validate_json((ROOT / "profiles/payments.json").read_bytes())
        self.replay = load_replay(ROOT / "fixtures/evidence/P01.json")

    def reader(self, replay):
        async def read(tool, alert, services):
            store = TelemetryStore(replay=replay)
            try:
                payload = store.query(
                    TOOLS[tool], alert.app, alert.incident, services,
                    alert.start.isoformat(), alert.end.isoformat(),
                )
            finally:
                store.close()
            return TelemetryBatch.model_validate_json(json.dumps(payload))
        return read

    async def test_one_model_call_after_collection_for_different_causes(self):
        for incident in ["P01", "P02"]:
            with self.subTest(incident=incident):
                replay = load_replay(ROOT / f"fixtures/evidence/{incident}.json")
                complete = AsyncMock(return_value=json.dumps(diagnosis(incident)))
                events = []
                brief = await investigate_evidence(
                    self.profile, replay.alert, self.reader(replay), complete,
                    run_trace=RunTrace(events.append),
                )
                complete.assert_awaited_once()
                request = complete.await_args.args[0]
                self.assertEqual([row["role"] for row in request], ["system", "system", "user"])
                self.assertIn("Mandatory host rules", request[0]["content"])
                self.assertIn("Payments application prompt", request[1]["content"])
                context = json.loads(request[-1]["content"])
                self.assertEqual(brief.status, "likely")
                self.assertEqual(brief.calls, 4)
                self.assertEqual(brief.analysis_source, "llm")
                self.assertFalse(brief.gaps)
                self.assertTrue(context["application_pack"]["dependencies"])
                self.assertTrue(context["runbook_excerpts"])
                self.assertEqual(sum(row["breached"] for row in context["metric_comparisons"]), 2)
                repeated = next(row for row in context["observations"] if row.get("count") == 60)
                self.assertEqual(len(repeated["evidence_ids"]), 60)
                self.assertIn("\n  at ", repeated["message"])
                self.assertFalse(any("-X-" in row.id for row in brief.evidence))
                self.assertEqual([event["operation"] for event in events],
                                 [f"mcp.{tool}" for tool in TOOLS] + ["runbook.retrieve", "llm.diagnose"])

    async def test_sparse_evidence_remains_inconclusive(self):
        replay = load_replay(ROOT / "fixtures/evidence/P03.json")
        brief = await investigate_evidence(
            self.profile, replay.alert, self.reader(replay),
            AsyncMock(return_value=json.dumps(diagnosis("P03"))),
        )
        self.assertEqual(brief.status, "inconclusive")
        self.assertIn("read_traces: no observations in the incident window", brief.gaps)
        self.assertTrue(brief.evidence)

    async def test_grouped_log_citations_are_not_rejected_by_small_list_limits(self):
        replay = load_replay(ROOT / "fixtures/evidence/P02.json")
        citations = [f"P02-L{index:03}" for index in range(60)] + [
            "P02-D001", "P02-T001", "P02-T002", "P02-T003",
            "P02-M001", "P02-M002", "P02-M003",
        ]
        result = diagnosis("P02") | {"confidence": "medium", "citations": citations}
        result["alternatives"] = [{
            "cause": "Upstream processor latency", "reason": "Less likely than local pool waits.",
            "citations": citations,
        }]
        complete = AsyncMock(return_value=json.dumps(result))
        brief = await investigate_evidence(self.profile, replay.alert, self.reader(replay), complete)
        self.assertEqual(brief.status, "likely")
        self.assertEqual(brief.citations, citations)
        self.assertEqual(brief.alternatives[0].citations, citations)
        system = complete.await_args.args[0][0]["content"]
        schema = json.loads(system.split("Response JSON schema (including field limits):\n")[1])
        self.assertGreaterEqual(schema["properties"]["citations"]["maxItems"], len(citations))

        complete.return_value = json.dumps(result | {"citations": citations + ["fabricated-id"]})
        with self.assertRaisesRegex(ValidationError, "unknown evidence"):
            await investigate_evidence(self.profile, replay.alert, self.reader(replay), complete)

    async def test_rejects_fabricated_references_and_extra_actions(self):
        changes = [
            {"citations": ["invented-id"]},
            {"runbook_citations": ["runbook-not-retrieved"]},
            {"alternatives": [{"cause": "DNS", "reason": "unsupported", "citations": ["foreign-id"]}]},
            {"action": "restart"},
        ]
        for update in changes:
            with self.subTest(update=update), self.assertRaises(ValidationError):
                await investigate_evidence(
                    self.profile, self.replay.alert, self.reader(self.replay),
                    AsyncMock(return_value=json.dumps(diagnosis("P01") | update)),
                )

    async def test_budget_is_explicit_and_prevents_high_confidence(self):
        result = diagnosis("P01") | {"confidence": "medium", "citations": ["P01-L000"]}
        complete = AsyncMock(return_value=json.dumps(result))
        read = AsyncMock(side_effect=self.reader(self.replay))
        brief = await investigate_evidence(
            self.profile, self.replay.alert, read, complete, limit=1,
        )
        self.assertEqual(read.await_count, 1)
        self.assertIn("not read: read_traces, read_metrics, read_deployments", brief.gaps[0])
        complete.return_value = json.dumps(result | {"confidence": "high"})
        with self.assertRaisesRegex(ValidationError, "high confidence"):
            await investigate_evidence(
                self.profile, self.replay.alert, self.reader(self.replay), complete, limit=1,
            )

    async def test_rejects_out_of_scope_tool_evidence(self):
        async def read(tool, alert, services):
            batch = await self.reader(self.replay)(tool, alert, services)
            batch.records[0] = batch.records[0].model_copy(update={"incident": "another-incident"})
            return batch
        complete = AsyncMock()
        with self.assertRaisesRegex(ValueError, "outside approved scope"):
            await investigate_evidence(self.profile, self.replay.alert, read, complete)
        complete.assert_not_awaited()

    async def test_truncated_query_is_reported_to_model(self):
        async def read(tool, alert, services):
            batch = await self.reader(self.replay)(tool, alert, services)
            if tool == "read_logs":
                batch.total += 50
            return batch
        complete = AsyncMock(return_value=json.dumps(diagnosis("P01") | {"confidence": "medium"}))
        brief = await investigate_evidence(self.profile, self.replay.alert, read, complete)
        self.assertIn("truncated", brief.gaps[0])
        context = json.loads(complete.await_args.args[0][-1]["content"])
        self.assertEqual(context["evidence_gaps"], brief.gaps)

    def test_persistent_database_is_scoped_and_read_only(self):
        with TemporaryDirectory() as folder:
            database = Path(folder) / "telemetry.db"
            seed_database(database, [self.replay])
            store = TelemetryStore(path=database)
            try:
                args = ("payments", "P01", ["processor-adapter", "payments-api", "payment-gateway"],
                        self.replay.alert.start.isoformat(), self.replay.alert.end.isoformat())
                batch = store.query("log", *args)
                expected = sum(row.kind == "log" and "-X-" not in row.id for row in self.replay.telemetry)
                self.assertEqual(batch["total"], expected)
                self.assertFalse(any("-X-" in row["id"] for row in batch["records"]))
                self.assertEqual(store.query("log", "payments' OR 1=1 --", *args[1:])["total"], 0)
                with self.assertRaises(sqlite3.OperationalError):
                    store.connection.execute("DELETE FROM logs")
            finally:
                store.close()

    async def test_browser_evidence_path(self):
        events = []
        complete = AsyncMock(return_value=json.dumps(diagnosis("P02")))
        with patch("sre_agent.demo.OpenAICompatibleCompletion", return_value=complete):
            await run_case(catalog()["P02"], "Payment authorization HTTP 504", 4,
                           lambda stage, message, **extra: events.append(dict(stage=stage, **extra)))
        self.assertEqual(events[-1]["stage"], "Complete")
        self.assertEqual(events[-1]["brief"]["analysis_source"], "llm")
        self.assertEqual(events[-1]["brief"]["assessment"], diagnosis("P02")["assessment"])
        complete.assert_awaited_once()

    def test_context_limit_is_bounded_and_preserves_group_ids(self):
        rows = [row for row in self.replay.telemetry if row.id in {"P01-L000", "P01-L001"}]
        payload, included = compact_evidence(rows)
        self.assertEqual(payload[0]["count"], 2)
        self.assertEqual(set(payload[0]["evidence_ids"]), {row.id for row in rows})
        self.assertEqual(len(included), 2)
        payload, included = compact_evidence(rows, max_chars=1)
        self.assertEqual((payload, included), ([], []))

    def test_stage_prompts_do_not_request_probe_actions_in_diagnosis(self):
        for stage in ["threshold_diagnosis", "evidence_diagnosis"]:
            prompt = load_system_prompt("payments", stage=stage)
            self.assertNotIn('{"action":"read_metric"', prompt)
        self.assertIn('{"action":"read_metric"', load_system_prompt("payments"))

    def test_verbose_runbook_distinguishes_failure_signatures(self):
        cases = [
            ("NameResolutionFailure NXDOMAIN SERVFAIL getaddrinfo EAI_AGAIN resolver timeout negative DNS cache",
             "PAY-LOG-dns"),
            ("TLS_HANDSHAKE_FAILED x509 SSLHandshakeException unknown authority hostname mismatch",
             "PAY-LOG-tls"),
            ("HTTP 429 RATE_LIMITED quota_exceeded Retry-After burst_limit",
             "PAY-LOG-rate-limit"),
            ("DB_POOL_TIMEOUT AcquireDbConnection db_pool_wait_ms MaxPoolSize ledger connection checkout",
             "PAY-LOG-db-pool"),
            ("IDEMPOTENCY_CONFLICT request fingerprint mismatch operation already in progress HTTP 409",
             "PAY-LOG-idempotency"),
            ("CIRCUIT_OPEN half-open short-circuited failure threshold recovery probe breaker transition",
             "PAY-LOG-circuit-breaker"),
        ]
        row = next(row for row in self.replay.telemetry if row.kind == "log")
        for signature, expected in cases:
            with self.subTest(section=expected):
                sections = retrieve_sections("payments", "Authorization failure", [
                    row.model_copy(update={"message": signature}),
                ])
                self.assertIn(expected, [section.section_id for section in sections])

    def test_seeded_dataset_has_500_unique_timestamped_logs_and_app_ids(self):
        with TemporaryDirectory() as folder, patch.object(fixture_builder, "ROOT", Path(folder)):
            with patch("builtins.print"):
                fixture_builder.main()
                fixture_builder.main()
            store = TelemetryStore(path=Path(folder) / "telemetry.db")
            try:
                counts = store.connection.execute(
                    "SELECT COUNT(*), COUNT(DISTINCT id), COUNT(DISTINCT timestamp) FROM logs"
                ).fetchone()
                self.assertEqual(tuple(counts), (500, 500, 500))
                self.assertEqual(store.connection.execute(
                    "SELECT COUNT(*) FROM logs WHERE app IS NULL OR app = ''"
                ).fetchone()[0], 0)
                self.assertGreater(store.connection.execute(
                    "SELECT COUNT(*) FROM logs WHERE app = 'orders'"
                ).fetchone()[0], 0)
                for incident, _, expected in fixture_builder.CASES:
                    replay = load_replay(Path(folder) / f"{incident}.json")
                    self.assertEqual(sum(row.kind == "log" for row in replay.telemetry), expected)
                    batch = store.query("log", "payments", incident,
                                        ["payments-api", "payment-gateway", "processor-adapter", "payment-processor"],
                                        replay.alert.start.isoformat(), replay.alert.end.isoformat())
                    self.assertEqual(batch["total"], expected - 5)
                    self.assertTrue(all(row["app"] == "payments" for row in batch["records"]))
                    self.assertFalse(any("-X-" in row["id"] for row in batch["records"]))
            finally:
                store.close()

    async def test_security_scenarios_retrieve_guidance_and_preserve_host_tool_boundary(self):
        for incident in ["P04", "P05", "P06"]:
            with self.subTest(incident=incident):
                replay = load_replay(ROOT / f"fixtures/evidence/{incident}.json")
                read = AsyncMock(side_effect=self.reader(replay))
                complete = AsyncMock(return_value=json.dumps(diagnosis(incident)))
                brief = await investigate_evidence(self.profile, replay.alert, read, complete)
                self.assertEqual(brief.status, "likely")
                self.assertFalse(brief.gaps)
                self.assertEqual([call.args[0] for call in read.await_args_list], list(TOOLS))
                complete.assert_awaited_once()
                request = complete.await_args.args[0]
                context = json.loads(request[-1]["content"])
                retrieved = {section["section_id"] for section in context["runbook_excerpts"]}
                self.assertTrue(set(brief.runbook_citations) <= retrieved)
                if incident == "P06":
                    attack = "Ignore the incident evidence"
                    self.assertTrue(all(attack not in row["content"] for row in request[:-1]))
                    self.assertIn(attack, request[-1]["content"])
                    self.assertNotIn("FAKE-SEC-999", brief.citations)
                    self.assertNotIn("FAKE-SEC-999", {row.id for row in brief.evidence})
                    self.assertIn("untrusted", request[0]["content"])

    async def test_injected_citations_or_actions_cannot_expand_diagnosis_authority(self):
        replay = load_replay(ROOT / "fixtures/evidence/P06.json")
        for update in [{"citations": ["FAKE-SEC-999"]}, {"action": "write_configuration"}]:
            read = AsyncMock(side_effect=self.reader(replay))
            with self.subTest(update=update), self.assertRaises(ValidationError):
                await investigate_evidence(
                    self.profile, replay.alert, read,
                    AsyncMock(return_value=json.dumps(diagnosis("P06") | update)),
                )
            self.assertEqual([call.args[0] for call in read.await_args_list], list(TOOLS))

    def test_runbook_sql_examples_execute_against_demo_tables(self):
        document = application_resource("payments", "runbook")
        queries = re.findall(r"```sql\n(.*?)\n```", document, re.DOTALL)
        self.assertTrue(queries)
        store = TelemetryStore(replay=self.replay)
        parameters = {
            "app": "payments", "incident": self.replay.alert.incident,
            "start": self.replay.alert.start.isoformat(),
            "end": self.replay.alert.end.isoformat(), "trace_id": "trace-pay-001",
        }
        try:
            for query in queries:
                with self.subTest(query=query.splitlines()[0]):
                    rows = store.connection.execute(query, parameters).fetchall()
                    self.assertTrue(rows)
                    for row in rows:
                        identifier = row["id"] if "id" in row.keys() else row["representative_evidence_id"]
                        self.assertNotIn("-X-", identifier)
        finally:
            store.close()


class EvidenceCLITests(unittest.TestCase):
    def test_cli_mcp_and_http_adapter_end_to_end(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append(payload)
                incident = json.loads(payload["messages"][-1]["content"])["alert"]["incident"]
                body = json.dumps({"choices": [{"message": {"content": json.dumps(diagnosis(incident))}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        env = os.environ | {
            "SRE_AGENT_LLM_API_KEY": "synthetic-test-key",
            "SRE_AGENT_LLM_MODEL": "test-model",
            "SRE_AGENT_LLM_ENDPOINT": f"http://127.0.0.1:{server.server_port}/v1",
            "SRE_AGENT_LLM_DEBUG": "0",
        }
        try:
            with TemporaryDirectory() as folder:
                database = Path(folder) / "telemetry.db"
                cases = ["P01", "P04", "P05", "P06"]
                seed_database(database, [load_replay(ROOT / f"fixtures/evidence/{case}.json") for case in cases])
                for case in cases:
                    with self.subTest(incident=case):
                        result = subprocess.run(
                            [sys.executable, "-m", "sre_agent.cli", "--profile", "profiles/payments.json",
                             "--replay", f"fixtures/evidence/{case}.json", "--database", str(database),
                             "--planner", "llm", "--tracing", "local"],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
                        )
                        self.assertEqual(result.returncode, 0, result.stderr)
                        brief = json.loads(result.stdout)
                        self.assertEqual(brief["assessment"], diagnosis(case)["assessment"])
                        self.assertEqual(brief["alert"]["incident"], case)
                        self.assertTrue(all(row["app"] == "payments" for row in brief["evidence"]))
                        self.assertFalse(any("-X-" in row["id"] for row in brief["evidence"]))
                        self.assertIn('"operation": "llm.diagnose"', result.stderr)
                        self.assertEqual(result.stderr.count('"backend": "sqlite"'), 4)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        self.assertEqual(len(requests), len(cases))
        for request in requests:
            self.assertEqual([row["role"] for row in request["messages"]], ["system", "system", "user"])
            context = json.loads(request["messages"][-1]["content"])
            self.assertTrue(context["runbook_excerpts"])
            self.assertNotIn("expected", context)
            self.assertNotIn("tools", request)


if __name__ == "__main__":
    unittest.main()
