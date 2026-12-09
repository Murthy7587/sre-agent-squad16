import json
import subprocess
import sys
import unittest


class Hooks(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "sre_agent.cli", "--profile",
                               "profiles/payments.json", "--replay", "fixtures/dev/queue.json",
                               *args], capture_output=True, text=True, timeout=30)

    def test_trace(self):
        result = self.cli("--tracing", "local")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "supported")
        events = [json.loads(s) for s in result.stderr.splitlines() if s.startswith("{")]
        self.assertEqual(len({e["run_id"] for e in events}), 1)
        self.assertEqual([e["operation"] for e in events],
                         ["planner.choose", "mcp.read_metric"] * 2 + ["investigate"])
        self.assertTrue(all(e["elapsed_ms"] >= 0 for e in events))

    def test_placeholders(self):
        for flags in [("--planner", "llm"), ("--tracing", "langsmith")]:
            with self.subTest(flags=flags):
                result = self.cli(*flags)
                self.assertEqual(result.returncode, 2)
                self.assertIn("placeholder", result.stderr)
