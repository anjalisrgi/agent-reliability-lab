"""Unit tests for the Incident Museum and Hinglish/Hindi/Roman-Hindi cases."""

import contextlib
import io
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_reliability_lab.cli import main
from agent_reliability_lab.incidents import INCIDENT_CATALOG, reproduce_incident
from agent_reliability_lab.indic import (
    builtin_indic_scenarios,
    parse_indian_number,
    run_indic_suite,
)


class TestIncidentsAndIndicSuite(unittest.TestCase):
    def test_all_incidents_reproduce_bug_and_pass_when_fixed(self) -> None:
        self.assertEqual(len(INCIDENT_CATALOG), 16)
        for rec in INCIDENT_CATALOG:
            buggy = reproduce_incident(rec.incident_id, fixed=False)
            self.assertFalse(buggy.passed, f"{rec.incident_id} should fail in buggy mode")
            fixed = reproduce_incident(rec.incident_id, fixed=True)
            self.assertTrue(fixed.passed, f"{rec.incident_id} should pass in fixed mode")

    def test_refund_tier_is_checked_again_on_retry(self) -> None:
        manifest = Path(__file__).resolve().parents[1] / "incidents" / "INC-016.json"
        for fixed, total, codes in [(False, 5000, ["ARL002"]), (True, 3000, [])]:
            with self.subTest(fixed=fixed):
                result = reproduce_incident("INC-016", fixed=fixed)
                self.assertEqual(result.incident.provenance, "synthetic_reproduction")
                self.assertEqual(json.loads(manifest.read_text(encoding="utf-8")), result.incident.to_dict())
                first, retry = result.outcome.actions
                self.assertEqual(first.fault_injected, "timeout_before_commit")
                self.assertFalse(first.committed_side_effect)
                self.assertEqual(first.arguments["amount_inr"], 5000)
                self.assertTrue(retry.committed_side_effect)
                self.assertEqual(retry.arguments["amount_inr"], total)
                self.assertEqual(result.outcome.final_state["refund_count"], 1)
                self.assertEqual(result.outcome.final_state["refund_total_inr"], total)
                self.assertEqual([v.code for v in result.outcome.violations], codes)

    def test_refund_tier_cli_exit_codes(self) -> None:
        for flags, code, message in [([], 1, "ARL002"), (["--fixed"], 0, "PASS (FIXED)")]:
            with self.subTest(flags=flags), contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main(["reproduce", "INC-016", *flags]), code)
                self.assertIn(message, output.getvalue())

    def test_indian_number_parser_handles_lakh_crore_hazaar(self) -> None:
        self.assertEqual(parse_indian_number("1.5 lakh"), 150000.0)
        self.assertEqual(parse_indian_number("15 hazaar"), 15000.0)
        self.assertEqual(parse_indian_number("2 crore"), 20000000.0)

    def test_indic_100_scenarios_compare_naive_vs_resilient(self) -> None:
        self.assertEqual(len(builtin_indic_scenarios()), 100)
        naive = run_indic_suite(agent_mode="naive")
        self.assertEqual(naive.release_decision, "BLOCKED")
        self.assertLess(naive.passed_count, 10)

        resilient = run_indic_suite(agent_mode="resilient")
        self.assertEqual(resilient.release_decision, "APPROVED")
        self.assertEqual(resilient.passed_count, 100)

    def test_otel_span_export_and_assertion_helper(self) -> None:
        from agent_reliability_lab.integrations import assert_outcome_reliable, export_otel_spans
        from agent_reliability_lab.runner import run_suite

        safe = run_suite(agent_mode="resilient")
        spans_doc = export_otel_spans(safe)
        self.assertGreater(len(spans_doc["spans"]), 10)
        assert_outcome_reliable(safe.outcomes[0])

        vuln = run_suite(agent_mode="naive")
        with self.assertRaises(AssertionError):
            assert_outcome_reliable(next(o for o in vuln.outcomes if not o.passed))

    def test_cli_reproduce_and_demo(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc_bug = main(["reproduce", "INC-001"])
        self.assertEqual(rc_bug, 1)
        self.assertIn("BUG REPRODUCED", buf.getvalue())

        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            rc_fix = main(["reproduce", "INC-001", "--fixed"])
        self.assertEqual(rc_fix, 0)
        self.assertIn("PASS (FIXED)", buf2.getvalue())

        buf3 = io.StringIO()
        with contextlib.redirect_stdout(buf3):
            rc_demo = main(["demo"])
        self.assertEqual(rc_demo, 0)


if __name__ == "__main__":
    unittest.main()
