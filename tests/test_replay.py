import asyncio
import json
from pathlib import Path
import unittest

from sre_agent.chat_service import ApprovalRequest, ChatRequest, IncidentChat
from sre_agent.icm import get_icm, load_icms
from sre_agent.telemetry import load_replay


ROOT = Path(__file__).resolve().parents[1]


async def complete(messages):
    context = json.loads(messages[-1]["content"])
    if "available_actions" in context:
        completed = {row["action"] for row in context["completed_actions"]}
        for action in (
            "read_metrics", "read_logs", "read_traces",
            "retrieve_runbook", "read_deployments", "stop",
        ):
            if action in context["available_actions"] and action not in completed:
                return json.dumps({"action": action, "reason": "Resolve the next replay uncertainty."})
    observations = context["observations"]
    citation = observations[0].get("evidence_ids", [observations[0]["id"]])[0]
    return json.dumps({
        "status": "likely", "confidence": "medium",
        "assessment": "The selected evidence supports the replay incident diagnosis.",
        "rationale": "The ICM, scoped telemetry and matching runbook sections distinguish the leading cause.",
        "citations": [citation],
        "runbook_citations": [context["runbook_excerpts"][0]["section_id"]],
        "alternatives": [], "next_checks": ["Verify post-approval recovery metrics."],
    })


class ReplayTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.chat = IncidentChat(
            database=ROOT / "fixtures/evidence/telemetry.db",
            complete_factory=lambda: complete,
        )

    async def wait(self, session_id):
        while True:
            await asyncio.sleep(0.05)
            state = self.chat.workflow_state(session_id)
            if state["status"] != "running":
                return state

    async def test_catalog_and_all_replays_are_bounded(self):
        self.assertEqual(len(load_icms()), 6)
        self.assertEqual(
            [row["incident"] for row in self.chat.catalog()],
            ["ICM-48213", "ICM-48377", "ICM-48402",
             "ICM-48455", "ICM-48519", "ICM-48588"],
        )
        for icm in load_icms():
            replay = load_replay(ROOT / "fixtures/evidence" / f"{icm['id']}.json")
            self.assertEqual(replay.alert.app, "payment-replay")
            self.assertLessEqual(
                sum(row.kind == "log" for row in replay.telemetry), 180
            )
            self.assertTrue(all(row.incident == icm["id"] for row in replay.telemetry))

    async def test_bad_deploy_requires_approval_then_verifies(self):
        start = self.chat.start_workflow(ChatRequest(
            incident_id="ICM-48213",
            message="Investigate the payment failure and propose a safe action.",
        ))
        state = await self.wait(start["session_id"])
        self.assertEqual(state["status"], "needs_approval")
        proposal = state["result"]["autonomous"]["approval"]
        self.assertEqual(proposal["runbook"], "01")
        self.assertEqual(proposal["actions"][0]["code"], "rollback")
        self.assertFalse(any(
            "metrics_after_rollback" in str(value)
            for value in state["result"]["autonomous"].values()
        ))

        result = self.chat.decide_approval(ApprovalRequest(
            session_id=start["session_id"], decision="approve",
        ))
        self.assertEqual(result["autonomous"]["status"], "recovered")
        self.assertIn(
            "metrics_after_rollback.csv",
            result["autonomous"]["verification"],
        )

    async def test_rejection_does_not_reveal_post_approval_data(self):
        start = self.chat.start_workflow(ChatRequest(
            incident_id="ICM-48213", message="Investigate",
        ))
        state = await self.wait(start["session_id"])
        self.assertEqual(state["status"], "needs_approval")
        result = self.chat.decide_approval(ApprovalRequest(
            session_id=start["session_id"], decision="reject",
        ))
        self.assertEqual(result["autonomous"]["status"], "escalated")
        self.assertIsNone(result["autonomous"].get("verification"))
        self.assertEqual(result["autonomous"]["approval"]["decision"], "rejected")

    async def test_each_icm_selects_its_replay_runbook_and_action(self):
        expected = {
            "ICM-48213": ("01", "rollback"),
            "ICM-48377": ("02", "move_to_dlq"),
            "ICM-48402": ("03", "circuit_break"),
            "ICM-48455": ("04", "pause_job"),
            "ICM-48519": ("05", "pause_retries"),
            "ICM-48588": ("06", "scale"),
        }
        for incident_id, (runbook, action) in expected.items():
            start = self.chat.start_workflow(ChatRequest(
                incident_id=incident_id, message="Investigate this ICM.",
            ))
            state = await self.wait(start["session_id"])
            self.assertEqual(state["status"], "needs_approval")
            proposal = state["result"]["autonomous"]["approval"]
            self.assertEqual(proposal["runbook"], runbook)
            self.assertIn(action, {row["code"] for row in proposal["actions"]})

    def test_icm_api_source_record_has_ticket_details(self):
        record = get_icm("ICM-48377")
        self.assertEqual(record["title"], "Money debited, orders showing pending")
        self.assertEqual(record["severity"], "SEV1")


if __name__ == "__main__":
    unittest.main()
