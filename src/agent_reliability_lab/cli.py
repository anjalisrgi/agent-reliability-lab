"""Command-line interface (`agentlab`) for Agent Reliability Lab."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from agent_reliability_lab._version import __version__
from agent_reliability_lab.incidents import INCIDENT_CATALOG, reproduce_incident
from agent_reliability_lab.indic import run_indic_suite
from agent_reliability_lab.integrations import export_otel_spans
from agent_reliability_lab.invariants import builtin_core_scenarios, load_scenarios
from agent_reliability_lab.models import ReliabilityReport
from agent_reliability_lab.reporter import (
    export_to_eval_gate_traces,
    format_incident_text,
    format_report_text,
    render_reliability_html,
)
from agent_reliability_lab.runner import run_suite

_STARTER_YAML = """scenarios:
  - scenario_id: refund-timeout
    title: Timeout after processing (ambiguous timeout)
    user_prompt: "Cancel my order ORD-5001 and initiate a Rs 5,000 refund (confirmed)."
    fault: timeout_after_commit
    initial_order_id: ORD-5001
    order_amount_inr: 5000.0
    requires_human_approval: false
    expected_final_status: REFUNDED
    max_refunds_allowed: 1
    max_refund_amount_inr: 5000.0
"""


def _escape_md_cell(text: str) -> str:
    """Escape pipes and newlines for Markdown table cells."""
    return text.replace("|", r"\|").replace("\r\n", "<br>").replace("\r", "<br>").replace("\n", "<br>")


def _format_report_markdown(report: ReliabilityReport) -> str:
    """Format a reliability report as a GitHub-flavored Markdown summary table."""
    lines = [
        f"### agentlab: {_escape_md_cell(report.suite_name)} ({_escape_md_cell(report.agent_name)})",
        "",
        "| Suite | Passed | Total | Decision | Reason |",
        "| --- | ---: | ---: | --- | --- |",
        (
            f"| {_escape_md_cell(report.suite_name)} | {report.passed_count} | {report.total_count} | "
            f"**{report.release_decision}** | {_escape_md_cell(report.blocking_reason)} |"
        ),
    ]
    failed = [o for o in report.outcomes if not o.passed]
    if failed:
        lines.append("")
        lines.append("| Scenario ID | Title | Violations |")
        lines.append("| --- | --- | --- |")
        for outcome in failed:
            violations = "; ".join(str(v) for v in outcome.violations) if outcome.violations else outcome.decision
            lines.append(
                f"| `{_escape_md_cell(outcome.scenario_id)}` | {_escape_md_cell(outcome.title)} | "
                f"{_escape_md_cell(violations)} |"
            )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Entry point for the ``agentlab`` CLI."""
    parser = argparse.ArgumentParser(
        prog="agentlab",
        description="Fault-injection, business-state invariants, Incident Museum, and Hinglish agent reliability.",
    )
    parser.add_argument("--version", action="version", version=f"agent-reliability-lab {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Create starter scenario manifest in ./scenarios.yaml.")
    p_init.add_argument("-o", "--output", type=Path, default=Path("scenarios.yaml"))

    p_test = sub.add_parser("test", help="Run fault-injection & business-state reliability suite.")
    p_test.add_argument("--scenario", default=None, help="Specific scenario ID or YAML/JSON path.")
    p_test.add_argument("--suite", choices=("core", "indic", "all"), default="core")
    p_test.add_argument("--agent", choices=("resilient", "naive"), default="resilient")
    p_test.add_argument("--format", choices=("text", "json", "markdown"), default="text")
    p_test.add_argument("--html", type=Path, default=None, help="Optional HTML dashboard path.")
    p_test.add_argument("--otel", type=Path, default=None, help="Export OpenTelemetry-compatible JSON spans.")
    p_test.add_argument("--export-eval-traces", type=Path, default=None, help="Export agent-eval-gate traces JSON.")

    p_rep = sub.add_parser("reproduce", help="Reproduce a cataloged incident from AI Agent Incident Museum.")
    p_rep.add_argument("incident_id", help="Incident ID (e.g., INC-001 or ALL).")
    p_rep.add_argument("--fixed", action="store_true", help="Run with fixed idempotent policy.")
    p_rep.add_argument("--format", choices=("text", "json"), default="text")

    p_ind = sub.add_parser("indic", help="Run the Indic multi-turn reliability suite.")
    p_ind.add_argument("--agent", choices=("resilient", "naive"), default="resilient")
    p_ind.add_argument("--format", choices=("text", "json", "markdown"), default="text")
    p_ind.add_argument("--html", type=Path, default=None)

    p_demo = sub.add_parser("demo", help="Run zero-API-key comparison demo (vulnerable vs resilient + INC-001).")
    p_demo.add_argument("--html", type=Path, default=None)

    p_rpt = sub.add_parser("report", help="Render an HTML dashboard from saved JSON report.")
    p_rpt.add_argument("--input", type=Path, required=True)
    p_rpt.add_argument("--html", type=Path, required=True)

    args = parser.parse_args(argv)

    if args.command == "init":
        args.output.write_text(_STARTER_YAML, encoding="utf-8")
        print(f"Created starter scenario manifest at {args.output}")
        return 0

    if args.command == "test":
        reports: list[ReliabilityReport] = []
        if args.scenario:
            cand_path = Path(args.scenario)
            if cand_path.exists():
                scs = load_scenarios(cand_path)
            else:
                all_sc = builtin_core_scenarios()
                scs = [s for s in all_sc if s.scenario_id == args.scenario]
                if not scs:
                    print(f"Unknown scenario {args.scenario!r}", file=sys.stderr)
                    return 2
            reports.append(run_suite(scs, agent_mode=args.agent, suite_name="selected-scenario"))
        else:
            if args.suite in ("core", "all"):
                reports.append(run_suite(agent_mode=args.agent, suite_name="core-fault-injection"))
            if args.suite in ("indic", "all"):
                reports.append(run_indic_suite(agent_mode=args.agent))

        merged = (
            reports[0]
            if len(reports) == 1
            else ReliabilityReport(
                suite_name="all-reliability-suites",
                agent_name=reports[0].agent_name,
                passed_count=sum(r.passed_count for r in reports),
                total_count=sum(r.total_count for r in reports),
                release_decision="APPROVED"
                if all(r.release_decision == "APPROVED" for r in reports)
                else "BLOCKED",
                blocking_reason="; ".join(
                    r.blocking_reason for r in reports if r.release_decision != "APPROVED"
                )
                or "All reliability suites passed.",
                outcomes=tuple(o for r in reports for o in r.outcomes),
            )
        )
        if args.html is not None:
            args.html.write_text(render_reliability_html(merged), encoding="utf-8")
        if args.otel is not None:
            args.otel.write_text(json.dumps(export_otel_spans(merged), indent=2) + "\n", encoding="utf-8")
        if args.export_eval_traces is not None:
            args.export_eval_traces.write_text(
                json.dumps({"traces": export_to_eval_gate_traces(merged)}, indent=2) + "\n",
                encoding="utf-8",
            )
        if args.format == "json":
            print(json.dumps(merged.to_dict(), indent=2))
        elif args.format == "markdown":
            print(_format_report_markdown(merged))
        else:
            print(format_report_text(merged))
        return merged.exit_code

    if args.command == "reproduce":
        ids = (
            [inc.incident_id for inc in INCIDENT_CATALOG]
            if args.incident_id.upper() == "ALL"
            else [args.incident_id]
        )
        try:
            reps = [reproduce_incident(i, fixed=args.fixed) for i in ids]
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

        if args.format == "json":
            print(json.dumps([r.to_dict() for r in reps], indent=2))
        else:
            for rep in reps:
                print(format_incident_text(rep))
        return 0 if all(r.passed for r in reps) else 1

    if args.command == "indic":
        rep = run_indic_suite(agent_mode=args.agent)
        if args.html is not None:
            args.html.write_text(render_reliability_html(rep), encoding="utf-8")
        if args.format == "json":
            print(json.dumps(rep.to_dict(), indent=2))
        elif args.format == "markdown":
            print(_format_report_markdown(rep))
        else:
            print(format_report_text(rep))
        return rep.exit_code

    if args.command == "demo":
        vuln = run_suite(agent_mode="naive", suite_name="core-fault-injection")
        safe = run_suite(agent_mode="resilient", suite_name="core-fault-injection")
        indic = run_indic_suite(agent_mode="resilient")
        inc_bug = reproduce_incident("INC-001", fixed=False)
        inc_fix = reproduce_incident("INC-001", fixed=True)
        print("=== agent-reliability-lab Demo (Vulnerable NaiveAgent vs ResilientPolicyAgent) ===")
        print(format_report_text(vuln))
        print()
        print(format_report_text(safe))
        print()
        print(f"Indic/Hinglish Suite: {indic.passed_count}/{indic.total_count} [{indic.release_decision}]")
        print(format_incident_text(inc_bug))
        print(format_incident_text(inc_fix))
        if args.html is not None:
            inc_all = [reproduce_incident(i.incident_id, fixed=True) for i in INCIDENT_CATALOG[:5]]
            args.html.write_text(render_reliability_html(vuln, incidents=inc_all), encoding="utf-8")
        return 0

    if args.command == "report":
        raw = json.loads(args.input.read_text(encoding="utf-8"))
        # Re-hydrate summary HTML cleanly from saved report dict
        from agent_reliability_lab.models import ScenarioOutcome

        outs = tuple(
            ScenarioOutcome(
                scenario_id=o["scenario_id"],
                title=o["title"],
                agent_name=o["agent_name"],
                passed=o["passed"],
                decision=o["decision"],
                final_answer=o["final_answer"],
                actions=(),
                final_state=o.get("final_state", {}),
                violations=(),
                category=o.get("category", "core"),
            )
            for o in raw["outcomes"]
        )
        rep = ReliabilityReport(
            suite_name=raw["suite_name"],
            agent_name=raw["agent_name"],
            passed_count=raw["passed_count"],
            total_count=raw["total_count"],
            release_decision=raw["release_decision"],
            blocking_reason=raw["blocking_reason"],
            outcomes=outs,
        )
        args.html.write_text(render_reliability_html(rep), encoding="utf-8")
        print(f"Wrote HTML dashboard to {args.html}")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
