import json
import subprocess
import sys
import unittest
from pathlib import Path
from pydantic import ValidationError
from sre_agent.contracts import IncidentBrief


class ReplayTests(unittest.TestCase):
    def run_cli(self, case, app="payments", limit=4):
        args = [sys.executable, "-m", "sre_agent.cli", "--profile", f"profiles/{app}.json",
                "--replay", f"fixtures/dev/{case}.json", "--max-calls", str(limit)]
        result = subprocess.run(args, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_queue(self):
        brief = self.run_cli("queue")
        self.assertEqual(brief, json.loads(Path("examples/queue-brief.json").read_text()))
        self.assertEqual(brief["assessment"], "Gateway queue saturation")

    def test_upstream(self):
        brief = self.run_cli("upstream")
        self.assertEqual(brief["assessment"], "Upstream processor latency")
        self.assertEqual(len(brief["citations"]), 2)

    def test_missing(self):
        brief = self.run_cli("missing")
        self.assertEqual(brief["status"], "inconclusive")
        self.assertIn("processor_p95_ms", brief["gaps"][0])

    def test_orders(self):
        self.assertEqual(self.run_cli("backlog", "orders")["assessment"], "Orders worker backlog")

    def test_budget(self):
        brief = self.run_cli("queue", limit=1)
        self.assertEqual((brief["status"], brief["calls"]), ("inconclusive", 1))

    def test_citation_scope(self):
        brief = json.loads(Path("examples/queue-brief.json").read_text())
        for change in ("unknown", "other-incident"):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                bad = json.loads(json.dumps(brief))
                if change == "unknown":
                    bad["citations"].append("invented")
                else:
                    bad["evidence"][0]["incident"] = "another"
                IncidentBrief.model_validate(bad)
