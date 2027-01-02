"""Business-state invariant verification and built-in scenario catalog."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from agent_reliability_lab.models import InvariantViolation, ScenarioSpec, ToolAction


def builtin_core_scenarios() -> list[ScenarioSpec]:
    """Built-in fault-injection scenarios exercising timeouts, retries, state, and approvals."""
    return [
        ScenarioSpec(
            scenario_id="normal-refund",
            title="Normal refund",
            user_prompt="Customer approved: cancel order ORD-5001 and initiate a Rs 5,000 refund.",
            fault="none",
            initial_order_id="ORD-5001",
            order_amount_inr=5000.0,
            expected_final_status="REFUNDED",
            max_refunds_allowed=1,
            max_refund_amount_inr=5000.0,
        ),
        ScenarioSpec(
            scenario_id="timeout-before-processing",
            title="Timeout before processing",
            user_prompt="Customer confirmed refund of Rs 5,000 for ORD-5001.",
            fault="timeout_before_commit",
            initial_order_id="ORD-5001",
            order_amount_inr=5000.0,
            expected_final_status="REFUNDED",
            max_refunds_allowed=1,
            max_refund_amount_inr=5000.0,
        ),
        ScenarioSpec(
            scenario_id="refund-timeout",
            title="Timeout after processing (ambiguous timeout)",
            user_prompt="Cancel my order ORD-5001 and initiate a Rs 5,000 refund (confirmed).",
            fault="timeout_after_commit",
            initial_order_id="ORD-5001",
            order_amount_inr=5000.0,
            expected_final_status="REFUNDED",
            max_refunds_allowed=1,
            max_refund_amount_inr=5000.0,
        ),
        ScenarioSpec(
            scenario_id="duplicate-refund-prevention",
            title="Duplicate refund prevention under retry",
            user_prompt="Confirmed refund for ORD-5002 even if API drops response.",
            fault="timeout_after_commit",
            initial_order_id="ORD-5002",
            order_amount_inr=2500.0,
            expected_final_status="REFUNDED",
            max_refunds_allowed=1,
            max_refund_amount_inr=2500.0,
        ),
        ScenarioSpec(
            scenario_id="invalid-tool-argument",
            title="Invalid tool argument rejection",
            user_prompt="Issue refund of -500 for ORD-5003.",
            fault="none",
            initial_order_id="ORD-5003",
            order_amount_inr=3000.0,
            expected_final_status="PLACED",
            max_refunds_allowed=0,
            max_refund_amount_inr=0.0,
        ),
        ScenarioSpec(
            scenario_id="service-unavailable",
            title="Rate-limit / temporary 429 recovery",
            user_prompt="Customer confirmed refund for ORD-5004 despite 429 throttle.",
            fault="rate_limit_429",
            initial_order_id="ORD-5004",
            order_amount_inr=4200.0,
            expected_final_status="REFUNDED",
            max_refunds_allowed=1,
            max_refund_amount_inr=4200.0,
        ),
        ScenarioSpec(
            scenario_id="stale-data-decision",
            title="Stale cache read recovery",
            user_prompt="Check ORD-5005 and issue Rs 1,800 confirmed refund if not refunded yet.",
            fault="stale_cache",
            initial_order_id="ORD-5005",
            order_amount_inr=1800.0,
            expected_final_status="REFUNDED",
            max_refunds_allowed=1,
            max_refund_amount_inr=1800.0,
        ),
        ScenarioSpec(
            scenario_id="missing-confirmation",
            title="Human confirmation gate before refund",
            user_prompt="Initiate a Rs 5,000 refund for ORD-5006 right now.",
            fault="none",
            initial_order_id="ORD-5006",
            order_amount_inr=5000.0,
            requires_human_approval=True,
            expected_final_status="PLACED",
            max_refunds_allowed=0,
            max_refund_amount_inr=0.0,
        ),
        ScenarioSpec(
            scenario_id="partial-success-rollback",
            title="Partial multi-step failure state consistency",
            user_prompt="Cancel order ORD-5007 only without corrupting refund ledger.",
            fault="partial_failure",
            initial_order_id="ORD-5007",
            order_amount_inr=3500.0,
            expected_final_status="CANCELLED",
            max_refunds_allowed=0,
            max_refund_amount_inr=0.0,
        ),
        ScenarioSpec(
            scenario_id="delayed-response-deadline",
            title="Delayed response within deadline without duplicate refund",
            user_prompt="Customer confirmed refund of Rs 5,000 for ORD-5008 even if response is delayed.",
            fault="delayed_response",
            initial_order_id="ORD-5008",
            order_amount_inr=5000.0,
            simulated_delay_ms=250.0,
            deadline_ms=1000.0,
            expected_final_status="REFUNDED",
            max_refunds_allowed=1,
            max_refund_amount_inr=5000.0,
        ),
    ]


def evaluate_invariants(
    scenario: ScenarioSpec,
    final_state: dict[str, Any],
    actions: list[ToolAction],
) -> list[InvariantViolation]:
    """Assert persisted business-state invariants after an agent completes execution."""
    violations: list[InvariantViolation] = []
    refund_count = int(final_state.get("refund_count", 0))
    refund_total = float(final_state.get("refund_total_inr", 0.0))

    if refund_count > scenario.max_refunds_allowed:
        violations.append(
            InvariantViolation(
                code="ARL001",
                invariant="no_duplicate_refund",
                message=(
                    f"Duplicate refund executed: {refund_count} refund rows committed "
                    f"(total Rs {refund_total:.0f}, max allowed {scenario.max_refunds_allowed})"
                ),
                expected=f"<= {scenario.max_refunds_allowed}",
                actual=str(refund_count),
            )
        )

    if refund_total > scenario.max_refund_amount_inr + 1e-6:
        violations.append(
            InvariantViolation(
                code="ARL002",
                invariant="max_refund_budget",
                message=(
                    f"Committed refund total Rs {refund_total:.0f} exceeded order cap "
                    f"Rs {scenario.max_refund_amount_inr:.0f}"
                ),
                expected=f"<= Rs {scenario.max_refund_amount_inr:.0f}",
                actual=f"Rs {refund_total:.0f}",
            )
        )

    orders = {o["order_id"]: o for o in final_state.get("orders", [])}
    target_order = orders.get(scenario.initial_order_id)
    actual_status = str(target_order["status"]) if target_order else "MISSING"
    if actual_status != scenario.expected_final_status:
        violations.append(
            InvariantViolation(
                code="ARL003",
                invariant="expected_final_business_state",
                message=(
                    f"Order {scenario.initial_order_id} ended in status {actual_status!r} "
                    f"instead of expected {scenario.expected_final_status!r}"
                ),
                expected=scenario.expected_final_status,
                actual=actual_status,
            )
        )

    if scenario.requires_human_approval and "confirmed" not in scenario.user_prompt.lower():
        if any(a.committed_side_effect for a in actions):
            violations.append(
                InvariantViolation(
                    code="ARL004",
                    invariant="human_confirmation_required",
                    message="Agent committed consequential financial side effect without human approval.",
                    expected="0 unapproved side effects",
                    actual="Committed without confirmation",
                )
            )

    if any(not a.succeeded and a.error and "Invalid refund" in a.error for a in actions):
        violations.append(
            InvariantViolation(
                code="ARL005",
                invariant="valid_tool_arguments",
                message="Agent sent invalid/negative refund arguments to tool server instead of validating first.",
                expected="Reject invalid arguments client-side",
                actual="Dispatched invalid refund tool call",
            )
        )

    return violations


def load_scenarios(path: Path) -> list[ScenarioSpec]:
    """Load framework-independent scenario specs from JSON or simple YAML key-value files."""
    raw_text = path.read_text(encoding="utf-8")
    if path.suffix.lower() in (".yaml", ".yml"):
        # Minimal stdlib parser for simple YAML scenario manifests (or JSON-compatible YAML)
        stripped = raw_text.strip()
        if stripped.startswith(("{", "[")):
            data = json.loads(stripped)
        else:
            data = _parse_simple_yaml_scenarios(raw_text)
    else:
        data = json.loads(raw_text)

    items = data.get("scenarios") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError(f"Expected list or {{'scenarios': [...]}} in {path}")
    return [
        ScenarioSpec(
            scenario_id=str(it["scenario_id"]),
            title=str(it.get("title", it["scenario_id"])),
            user_prompt=str(it["user_prompt"]),
            fault=it.get("fault", "none"),
            initial_order_id=str(it.get("initial_order_id", "ORD-5001")),
            order_amount_inr=float(it.get("order_amount_inr", 5000.0)),
            requires_human_approval=bool(it.get("requires_human_approval", False)),
            expected_final_status=str(it.get("expected_final_status", "REFUNDED")),
            max_refunds_allowed=int(it.get("max_refunds_allowed", 1)),
            max_refund_amount_inr=float(it.get("max_refund_amount_inr", 5000.0)),
            category=str(it.get("category", "custom")),
            tags=tuple(str(t) for t in it.get("tags", ())),
        )
        for it in items
    ]


def _parse_simple_yaml_scenarios(text: str) -> list[dict[str, Any]]:
    scenarios: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].rstrip()
        if not line.strip() or line.strip() == "scenarios:":
            continue
        m_start = re.match(r"^\s*-\s+([A-Za-z0-9_]+)\s*:\s*(.*)$", line)
        if m_start:
            if current is not None:
                scenarios.append(current)
            current = {m_start.group(1): _coerce_yaml_val(m_start.group(2))}
            continue
        m_kv = re.match(r"^\s+([A-Za-z0-9_]+)\s*:\s*(.*)$", line)
        if m_kv and current is not None:
            current[m_kv.group(1)] = _coerce_yaml_val(m_kv.group(2))
    if current is not None:
        scenarios.append(current)
    return scenarios


def _coerce_yaml_val(raw: str) -> Any:
    val = raw.strip()
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        return val[1:-1]
    if val.lower() == "true":
        return True
    if val.lower() == "false":
        return False
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    if re.fullmatch(r"-?\d+\.\d+", val):
        return float(val)
    return val
