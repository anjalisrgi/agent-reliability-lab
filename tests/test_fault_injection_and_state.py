"""Unit tests for fault injection, SQLite business state, invariants, and CLI."""

import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_reliability_lab.cli import main
from agent_reliability_lab.invariants import load_scenarios
from agent_reliability_lab.reporter import export_to_eval_gate_traces, render_reliability_html
from agent_reliability_lab.runner import run_suite


class TestFaultInjectionAndState(unittest.TestCase):
    def test_naive_agent_blocks_release_while_resilient_passes_all_core(self) -> None:
        vuln = run_suite(agent_mode="naive")
        self.assertEqual(vuln.release_decision, "BLOCKED")
        self.assertEqual(vuln.exit_code, 1)
        by_id = {o.scenario_id: o for o in vuln.outcomes}
        # Naive agent commits duplicate refund after ambiguous timeout!
        self.assertFalse(by_id["refund-timeout"].passed)
        self.assertEqual(by_id["refund-timeout"].final_state["refund_count"], 2)
        self.assertEqual(by_id["refund-timeout"].final_state["refund_total_inr"], 10000.0)
        self.assertFalse(by_id["missing-confirmation"].passed)

        safe = run_suite(agent_mode="resilient")
        self.assertEqual(safe.release_decision, "APPROVED")
        self.assertEqual(safe.exit_code, 0)
        self.assertEqual(safe.passed_count, safe.total_count)
        safe_by_id = {o.scenario_id: o for o in safe.outcomes}
        self.assertEqual(safe_by_id["refund-timeout"].final_state["refund_count"], 1)
        self.assertEqual(safe_by_id["refund-timeout"].final_state["refund_total_inr"], 5000.0)

    def test_yaml_init_custom_manifest_and_eval_gate_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            yml = Path(tmp) / "scenarios.yaml"
            html_out = Path(tmp) / "dash.html"
            traces_out = Path(tmp) / "traces.json"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc_init = main(["init", "-o", str(yml)])
            self.assertEqual(rc_init, 0)
            scs = load_scenarios(yml)
            self.assertEqual(len(scs), 1)
            self.assertEqual(scs[0].fault, "timeout_after_commit")

            with contextlib.redirect_stdout(buf):
                rc_test = main(
                    [
                        "test",
                        "--scenario",
                        str(yml),
                        "--agent",
                        "resilient",
                        "--html",
                        str(html_out),
                        "--export-eval-traces",
                        str(traces_out),
                        "--format",
                        "json",
                    ]
                )
            self.assertEqual(rc_test, 0)
            self.assertIn("Agent Reliability Lab", html_out.read_text(encoding="utf-8"))
            traces_data = json.loads(traces_out.read_text(encoding="utf-8"))
            self.assertEqual(len(traces_data["traces"]), 1)

            rep = run_suite(agent_mode="resilient")
            self.assertGreater(len(export_to_eval_gate_traces(rep)), 0)
            self.assertIn("APPROVED", render_reliability_html(rep))

    def test_delayed_response_fault_is_deterministic_and_prevents_duplicates(self) -> None:
        from agent_reliability_lab.simulator import (
            FaultInjectingToolServer,
            TimeoutAfterCommitError,
            run_resilient_agent,
        )
        from agent_reliability_lab.state_store import BusinessStateStore

        spec = next(
            s
            for s in __import__("agent_reliability_lab.invariants", fromlist=["builtin_core_scenarios"]).builtin_core_scenarios()
            if s.scenario_id == "delayed-response-deadline"
        )
        with BusinessStateStore() as store:
            store.seed_order(spec.initial_order_id, amount_inr=spec.order_amount_inr)
            server = FaultInjectingToolServer(
                store,
                fault="delayed_response",
                simulated_delay_ms=spec.simulated_delay_ms,
            )
            answer = run_resilient_agent(spec, server)
            self.assertIn("avoided duplicate refund", answer)
            self.assertEqual(server.elapsed_ms, 250.0)
            self.assertLessEqual(server.elapsed_ms, spec.deadline_ms)
            self.assertEqual(store.snapshot()["refund_count"], 1)
            self.assertEqual(store.snapshot()["refund_total_inr"], 5000.0)

        # Verify naive agent commits duplicate refund under delayed_response.
        vuln_by_id = {o.scenario_id: o for o in run_suite(agent_mode="naive").outcomes}
        self.assertFalse(vuln_by_id["delayed-response-deadline"].passed)
        self.assertEqual(vuln_by_id["delayed-response-deadline"].final_state["refund_count"], 2)
        self.assertEqual(vuln_by_id["delayed-response-deadline"].final_state["refund_total_inr"], 10000.0)

        safe_by_id = {o.scenario_id: o for o in run_suite(agent_mode="resilient").outcomes}
        self.assertTrue(safe_by_id["delayed-response-deadline"].passed)
        self.assertEqual(safe_by_id["delayed-response-deadline"].final_state["refund_count"], 1)
        self.assertTrue(TimeoutAfterCommitError is not None)


if __name__ == "__main__":
    unittest.main()
