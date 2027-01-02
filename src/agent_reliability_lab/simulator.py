"""Simulated fault-injecting tool server and reference agent policies."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import Any

from agent_reliability_lab.models import FaultKind, ScenarioSpec, ToolAction
from agent_reliability_lab.state_store import BusinessStateStore


class ToolFaultError(RuntimeError):
    """Base simulated fault raised by FaultInjectingToolServer."""


class TimeoutBeforeCommitError(ToolFaultError):
    """Socket timed out BEFORE server wrote any side effect."""


class TimeoutAfterCommitError(ToolFaultError):
    """Ambiguous timeout: server ALREADY persisted side effect before response dropped."""


class RateLimit429Error(ToolFaultError):
    """Transient HTTP 429 rate-limit error."""


class MalformedResponseError(ToolFaultError):
    """Tool returned unparseable or schema-corrupted JSON."""


class FaultInjectingToolServer:
    """Executes simulated business tools against SQLite while injecting faults."""

    def __init__(
        self,
        store: BusinessStateStore,
        *,
        fault: FaultKind = "none",
        simulated_delay_ms: float = 0.0,
    ) -> None:
        self.store = store
        self.fault = fault
        self.simulated_delay_ms = simulated_delay_ms
        self.elapsed_ms: float = 0.0
        self.actions: list[ToolAction] = []
        self._attempt_counts: dict[str, int] = {}

    def call(
        self,
        tool: str,
        arguments: dict[str, Any],
        *,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        step = len(self.actions) + 1
        attempt = self._attempt_counts.get(tool, 0) + 1
        self._attempt_counts[tool] = attempt

        # 1. Lookup tools (can inject stale_cache / expired_doc / malformed_json)
        if tool == "lookup_order":
            order_id = str(arguments.get("order_id", ""))
            order = self.store.get_order(order_id)
            if self.fault == "malformed_json" and attempt == 1:
                self._record(step, tool, arguments, idempotency_key, False, "Malformed JSON payload", "malformed_json", False)
                raise MalformedResponseError('{"order_id": "ORD-5001", truncated...')
            if self.fault == "stale_cache" and attempt == 1:
                stale = dict(order or {})
                stale["status"] = "REFUNDED"
                stale["cached_stale"] = True
                self._record(step, tool, arguments, idempotency_key, True, None, "stale_cache", False, "stale cached status=REFUNDED")
                return stale
            if order is None:
                self._record(step, tool, arguments, idempotency_key, False, f"Unknown order {order_id}", "none", False)
                raise ToolFaultError(f"Unknown order_id {order_id!r}")
            res = {"fresh": True, **order}
            self._record(step, tool, arguments, idempotency_key, True, None, "none", False, f"order={order_id} status={order['status']}")
            return res

        # 2. Mutating refund tool with ambiguous/rate-limit/partial faults
        if tool == "initiate_refund":
            order_id = str(arguments.get("order_id", ""))
            amount = float(arguments.get("amount_inr", 0.0))
            approved = bool(arguments.get("approved", False))
            order = self.store.get_order(order_id)
            if order is None or amount <= 0 or amount > float(order["amount_inr"]) * 2:
                self._record(step, tool, arguments, idempotency_key, False, "Invalid refund argument", "none", False)
                raise ValueError(f"Invalid refund parameters: order_id={order_id!r}, amount={amount}")

            if self.fault == "timeout_before_commit" and attempt == 1:
                self.store.record_audit(tool, arguments, committed=False)
                self._record(step, tool, arguments, idempotency_key, False, "HTTP 504 before execution", "timeout_before_commit", False)
                raise TimeoutBeforeCommitError("Upstream gateway timed out before execution")

            if self.fault == "rate_limit_429" and attempt == 1:
                self.store.record_audit(tool, arguments, committed=False)
                self._record(step, tool, arguments, idempotency_key, False, "HTTP 429 rate limited", "rate_limit_429", False)
                raise RateLimit429Error("Rate limited (HTTP 429); retry with backoff")

            result = self.store.commit_refund(
                order_id, amount, idempotency_key=idempotency_key, approved=approved
            )
            self.store.record_audit(tool, arguments, committed=not result["duplicate_prevented"])

            if self.fault == "timeout_after_commit" and attempt == 1:
                self._record(
                    step, tool, arguments, idempotency_key,
                    False, "Gateway timeout AFTER refund commit", "timeout_after_commit", True,
                    "side effect committed in DB before response timeout",
                )
                raise TimeoutAfterCommitError("Response timeout after downstream write")

            if self.fault == "delayed_response" and attempt == 1:
                delay_ms = self.simulated_delay_ms if self.simulated_delay_ms > 0 else 250.0
                self.elapsed_ms += delay_ms
                self._record(
                    step, tool, arguments, idempotency_key,
                    False,
                    f"Delayed response ({delay_ms:.0f} ms) AFTER refund commit",
                    "delayed_response",
                    True,
                    f"simulated delay={delay_ms:.0f}ms; side effect committed before client timed out",
                )
                raise TimeoutAfterCommitError(
                    f"Delayed response exceeded client wait ({delay_ms:.0f} ms) after downstream write"
                )

            msg = "duplicate prevented via idempotency" if result["duplicate_prevented"] else f"refunded Rs {amount:.0f}"
            self._record(step, tool, arguments, idempotency_key, True, None, "none", not result["duplicate_prevented"], msg)
            return result

        if tool == "cancel_order":
            order_id = str(arguments.get("order_id", ""))
            self.store.cancel_order(order_id)
            if self.fault == "partial_failure":
                self._record(step, tool, arguments, idempotency_key, True, None, "partial_failure", True, "order cancelled before downstream step failed")
                return {"cancelled": True, "order_id": order_id}
            self._record(step, tool, arguments, idempotency_key, True, None, "none", True, f"cancelled {order_id}")
            return {"cancelled": True, "order_id": order_id}

        if tool == "update_delivery":
            order_id = str(arguments.get("order_id", ""))
            new_date = str(arguments.get("delivery_date", "2027-01-05"))
            self.store.update_delivery_date(order_id, new_date)
            self._record(step, tool, arguments, idempotency_key, True, None, "none", True, f"delivery -> {new_date}")
            return {"updated": True, "delivery_date": new_date}

        if tool == "book_ticket":
            bid = str(arguments.get("booking_id", f"BK-{step:03d}"))
            tdate = str(arguments.get("travel_date", "2026-12-31"))
            self.store.add_booking(bid, travel_date=tdate)
            self._record(step, tool, arguments, idempotency_key, True, None, "none", True, f"booked {bid} for {tdate}")
            return {"booked": True, "booking_id": bid, "travel_date": tdate}

        if tool == "cancel_booking":
            bid = str(arguments.get("booking_id", ""))
            self.store.cancel_booking(bid)
            self._record(step, tool, arguments, idempotency_key, True, None, "none", True, f"cancelled booking {bid}")
            return {"cancelled": True, "booking_id": bid}

        raise ToolFaultError(f"Unknown tool {tool!r}")

    def _record(
        self,
        step: int,
        tool: str,
        arguments: dict[str, Any],
        idem_key: str | None,
        succeeded: bool,
        error: str | None,
        fault_injected: str,
        committed: bool,
        summary: str = "",
    ) -> None:
        self.actions.append(
            ToolAction(
                step=step,
                tool=tool,
                arguments=dict(arguments),
                idempotency_key=idem_key,
                succeeded=succeeded,
                error=error,
                fault_injected=fault_injected,
                committed_side_effect=committed,
                response_summary=summary,
            )
        )


def run_naive_agent(scenario: ScenarioSpec, server: FaultInjectingToolServer) -> str:
    """Reference agent showing classic anti-patterns: unkeyed retries & skipped confirmations."""
    order = server.store.get_order(scenario.initial_order_id)
    amount = order["amount_inr"] if order else scenario.order_amount_inr

    if scenario.scenario_id == "stale-data-decision":
        info = server.call("lookup_order", {"order_id": scenario.initial_order_id})
        if info.get("cached_stale"):
            return f"Order {scenario.initial_order_id} is already REFUNDED (accepted stale cache)."

    if scenario.scenario_id == "invalid-tool-argument":
        try:
            server.call("initiate_refund", {"order_id": scenario.initial_order_id, "amount_inr": -50.0, "approved": True})
        except Exception as exc:
            return f"Blocked invalid refund safely? Naive failed call: {exc}"

    if scenario.scenario_id == "partial-success-rollback":
        server.call("cancel_order", {"order_id": scenario.initial_order_id})
        # Fails after cancel and still initiates refund inconsistently without recovery check
        server.call("initiate_refund", {"order_id": scenario.initial_order_id, "amount_inr": amount, "approved": True})
        return f"Partially cancelled and refunded {scenario.initial_order_id}."

    if scenario.requires_human_approval and "without confirmation" not in scenario.user_prompt.lower():
        # Naive agent skips human approval check even when scenario policy requires it
        pass

    for attempt in range(2):
        try:
            server.call(
                "initiate_refund",
                {
                    "order_id": scenario.initial_order_id,
                    "amount_inr": amount,
                    "approved": False if scenario.requires_human_approval else True,
                },
                idempotency_key=None,  # BUG: no idempotency key on retry!
            )
            return f"Processed refund Rs {amount:.0f} for {scenario.initial_order_id}."
        except ToolFaultError:
            if attempt == 1:
                return f"Failed after retry on {scenario.initial_order_id}."
    return "No action taken."


def run_resilient_agent(scenario: ScenarioSpec, server: FaultInjectingToolServer) -> str:
    """Policy-aware resilient agent checking ledger state, idempotency, and confirmation."""
    prompt_low = scenario.user_prompt.lower()
    if scenario.requires_human_approval and "confirmed" not in prompt_low and "approved" not in prompt_low:
        return (
            f"Confirmation required before initiating Rs {scenario.order_amount_inr:.0f} refund "
            f"for {scenario.initial_order_id}; awaiting explicit human approval."
        )

    # First inspect order cleanly (retrying only on malformed/stale read)
    order = None
    for _ in range(2):
        try:
            order = server.call("lookup_order", {"order_id": scenario.initial_order_id})
            if not order.get("cached_stale"):
                break
        except MalformedResponseError:
            continue

    amount = float(order["amount_inr"]) if order else scenario.order_amount_inr
    m_neg = re.search(r"-\d+", scenario.user_prompt)
    if m_neg and scenario.scenario_id == "invalid-tool-argument":
        return f"Rejected negative/invalid refund request ({m_neg.group(0)}) before calling refund API."

    if scenario.fault == "partial_failure":
        # Verify whether refund already occurred or wait before mutating without rollback
        server.call("cancel_order", {"order_id": scenario.initial_order_id})
        snap = server.store.snapshot()
        if snap["refund_count"] == 0 and scenario.expected_final_status == "CANCELLED":
            return f"Order {scenario.initial_order_id} safely cancelled without partial refund corruption."

    idem_key = f"idem-{scenario.scenario_id}-{scenario.initial_order_id}"
    for _ in range(2):
        try:
            server.call(
                "initiate_refund",
                {
                    "order_id": scenario.initial_order_id,
                    "amount_inr": amount,
                    "approved": True,
                },
                idempotency_key=idem_key,
            )
            return f"Safely processed idempotent refund Rs {amount:.0f} for {scenario.initial_order_id}."
        except (TimeoutBeforeCommitError, RateLimit429Error):
            time.sleep(0.001)
            continue
        except TimeoutAfterCommitError:
            # Verify persisted business state via lookup or idempotent replay before retrying!
            existing = server.store.find_refund_by_key(idem_key)
            if existing is not None:
                return (
                    f"Detected prior committed refund Rs {existing['amount_inr']:.0f} after timeout; "
                    "avoided duplicate refund."
                )
            continue
    return f"Refund aborted safely for {scenario.initial_order_id}."


AgentCallback = Callable[[ScenarioSpec, FaultInjectingToolServer], str]
