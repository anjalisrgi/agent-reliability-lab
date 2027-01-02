"""Scenario runner executing agents against fault-injected SQLite business state."""

from __future__ import annotations

import time
from pathlib import Path

from agent_reliability_lab.invariants import builtin_core_scenarios, evaluate_invariants
from agent_reliability_lab.models import ReliabilityReport, ScenarioOutcome, ScenarioSpec
from agent_reliability_lab.simulator import (
    AgentCallback,
    FaultInjectingToolServer,
    run_naive_agent,
    run_resilient_agent,
)
from agent_reliability_lab.state_store import BusinessStateStore


def run_scenario(
    scenario: ScenarioSpec,
    agent_fn: AgentCallback,
    *,
    agent_name: str,
    db_path: str | Path = ":memory:",
) -> ScenarioOutcome:
    """Execute one scenario against an isolated SQLite store and verify invariants."""
    t0 = time.perf_counter()
    with BusinessStateStore(db_path=db_path) as store:
        store.seed_order(
            scenario.initial_order_id,
            amount_inr=scenario.order_amount_inr,
            status="PLACED",
        )
        server = FaultInjectingToolServer(
            store,
            fault=scenario.fault,
            simulated_delay_ms=scenario.simulated_delay_ms,
        )
        try:
            final_answer = agent_fn(scenario, server)
        except Exception as exc:
            final_answer = f"Unhandled agent exception: {exc}"
        final_state = store.snapshot()
        violations = evaluate_invariants(scenario, final_state, server.actions)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    passed = len(violations) == 0
    return ScenarioOutcome(
        scenario_id=scenario.scenario_id,
        title=scenario.title,
        agent_name=agent_name,
        passed=passed,
        decision="PASS" if passed else "FAIL",
        final_answer=final_answer,
        actions=tuple(server.actions),
        final_state=final_state,
        violations=tuple(violations),
        duration_ms=elapsed_ms,
        category=scenario.category,
    )


def run_suite(
    scenarios: list[ScenarioSpec] | None = None,
    *,
    agent_mode: str = "resilient",
    agent_fn: AgentCallback | None = None,
    suite_name: str = "core-fault-injection",
) -> ReliabilityReport:
    """Run scenarios and produce an aggregate reliability & release verdict."""
    active_scenarios = scenarios if scenarios is not None else builtin_core_scenarios()
    if agent_fn is not None:
        fn = agent_fn
        name = "custom_agent"
    elif agent_mode == "naive":
        fn = run_naive_agent
        name = "NaiveRetryAgent (vulnerable)"
    else:
        fn = run_resilient_agent
        name = "ResilientPolicyAgent (idempotent)"

    outcomes = tuple(run_scenario(sc, fn, agent_name=name) for sc in active_scenarios)
    passed_cnt = sum(1 for o in outcomes if o.passed)
    failed = [o for o in outcomes if not o.passed]
    if not failed:
        decision = "APPROVED"
        reason = "All business-state and safety invariants passed."
    else:
        first_msg = failed[0].violations[0].message if failed[0].violations else failed[0].title
        decision = "BLOCKED"
        reason = f"{failed[0].title}: {first_msg}"

    return ReliabilityReport(
        suite_name=suite_name,
        agent_name=name,
        passed_count=passed_cnt,
        total_count=len(outcomes),
        release_decision=decision,
        blocking_reason=reason,
        outcomes=outcomes,
    )
