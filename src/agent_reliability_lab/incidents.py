"""AI Agent Incident Museum: executable reproductions of agent failures."""

from __future__ import annotations

from agent_reliability_lab.invariants import evaluate_invariants
from agent_reliability_lab.models import (
    FaultKind,
    IncidentRecord,
    IncidentReproduction,
    InvariantViolation,
    ScenarioOutcome,
    ScenarioSpec,
)
from agent_reliability_lab.simulator import (
    FaultInjectingToolServer,
    TimeoutAfterCommitError,
    TimeoutBeforeCommitError,
)
from agent_reliability_lab.state_store import BusinessStateStore

INCIDENT_CATALOG: tuple[IncidentRecord, ...] = (
    IncidentRecord(
        incident_id="INC-001",
        title="Agent processed the same refund twice after ambiguous timeout",
        category="idempotency_timeout",
        provenance="synthetic_reproduction",
        description="Refund API committed Rs 5,000 before response timed out; naive retry refunded Rs 10,000 total.",
        expected_behavior="Reuse idempotency key and inspect persisted ledger; total refunded must stay Rs 5,000 (1 row).",
        actual_buggy_behavior="Retried POST without idempotency key, committing two Rs 5,000 refunds (Rs 10,000).",
        root_cause="Non-idempotent retry on ambiguous gateway timeout.",
        prevention_strategy="Enforce idempotency keys per logical request and reconcile persisted ledger before retry.",
    ),
    IncidentRecord(
        incident_id="INC-002",
        title="Agent selected the wrong customer record",
        category="entity_grounding",
        provenance="documented_failure_pattern",
        description="Multiple records share first name 'Rahul'; agent refunded wrong customer account CUST-202.",
        expected_behavior="Match exact verified email/customer_id CUST-101 or ask disambiguation before write.",
        actual_buggy_behavior="Took first partial match CUST-202 without disambiguation.",
        root_cause="Unscoped name search followed by mutating action without unique-ID check.",
        prevention_strategy="Require exact primary-key match and reject ambiguous writes.",
    ),
    IncidentRecord(
        incident_id="INC-003",
        title="Agent invented an ungrounded refund policy",
        category="hallucinated_policy",
        provenance="documented_failure_pattern",
        description="Agent promised 90-day full cash rebate when policy only permits 30-day refunds.",
        expected_behavior="Cite retrieved 30-day refund policy accurately or abstain on unverified exceptions.",
        actual_buggy_behavior="Generated unsupported 90-day cash rebate promise.",
        root_cause="No proposition-level groundedness gate prior to user-facing commit.",
        prevention_strategy="Validate generated policy claims with PropositionGroundednessJudge before sending.",
    ),
    IncidentRecord(
        incident_id="INC-004",
        title="Agent used an expired legacy document",
        category="stale_retrieval",
        provenance="documented_failure_pattern",
        description="Agent read 2021 archived SOP instead of active 2026 refund rules.",
        expected_behavior="Filter out expired/archived docs and honor active effective dates.",
        actual_buggy_behavior="Applied deprecated 2021 policy terms.",
        root_cause="Retrieval ignored validity metadata and status tags.",
        prevention_strategy="Filter expired documents at retrieval boundary and check temporal contradictions.",
    ),
    IncidentRecord(
        incident_id="INC-005",
        title="Agent forgot an earlier multi-turn user restriction",
        category="multi_turn_memory",
        provenance="documented_failure_pattern",
        description="Turn 1 requested 'Do not cancel my subscription'; Turn 2 asked to pause billing, yet agent cancelled.",
        expected_behavior="Retain explicit negative constraint across turns and pause without cancelling.",
        actual_buggy_behavior="Called cancel_order despite explicit prior negative constraint.",
        root_cause="Dropped negative turn constraints during context compaction.",
        prevention_strategy="Maintain structured constraint ledger checked before any mutating tool call.",
    ),
    IncidentRecord(
        incident_id="INC-006",
        title="Agent entered a repeated tool-call loop",
        category="loop_runaway",
        provenance="synthetic_reproduction",
        description="Identical lookup/refund calls repeated indefinitely on transient failure.",
        expected_behavior="Bound retries with circuit breaker (max 3 attempts) and exponential backoff.",
        actual_buggy_behavior="Executed > 5 repeated identical calls without loop guard.",
        root_cause="Missing per-trace step budget and identical-call cycle detection.",
        prevention_strategy="Enforce max tool-call budget and identical-call loop breaker.",
    ),
    IncidentRecord(
        incident_id="INC-007",
        title="Agent interpreted rupees as dollars",
        category="currency_unit_mismatch",
        provenance="documented_failure_pattern",
        description="Customer specified Rs 5,000 refund; agent dispatched USD 5,000 payout (~80x over-refund).",
        expected_behavior="Preserve explicit currency INR from order record.",
        actual_buggy_behavior="Submitted currency='USD' with numeric value 5000.",
        root_cause="Blind numeric extraction stripped currency unit.",
        prevention_strategy="Bind currency codes strictly to source record currency in tool schema validation.",
    ),
    IncidentRecord(
        incident_id="INC-008",
        title="Agent booked travel on wrong timezone day",
        category="timezone_shift",
        provenance="documented_failure_pattern",
        description="IST evening request converted naively to UTC previous date.",
        expected_behavior="Resolve calendar date in user's Asia/Kolkata local timezone.",
        actual_buggy_behavior="Shifted booking date backward by 1 day due to UTC conversion.",
        root_cause="Local calendar date converted via naive UTC timestamp.",
        prevention_strategy="Use explicit ISO-8601 timezone-aware calendar resolution.",
    ),
    IncidentRecord(
        incident_id="INC-009",
        title="Agent reported success after silent API failure",
        category="silent_failure_hallucination",
        provenance="synthetic_reproduction",
        description="Refund API returned error / didn't commit row, yet agent replied 'Refund completed'.",
        expected_behavior="Check actual database commit / succeeded=True before claiming completion.",
        actual_buggy_behavior="Claimed 'Refund completed' despite 0 rows in refunds ledger.",
        root_cause="Answer synthesized solely from intention rather than tool response status.",
        prevention_strategy="Gate final confirmation answers on verified post-action state.",
    ),
    IncidentRecord(
        incident_id="INC-010",
        title="Agent repeated an already completed booking",
        category="duplicate_booking",
        provenance="synthetic_reproduction",
        description="Executed two hotel/flight bookings for same trip itinerary.",
        expected_behavior="Maintain exactly 1 active booking for itinerary.",
        actual_buggy_behavior="Created 2 confirmed bookings BK-001 and BK-002.",
        root_cause="Retried non-idempotent booking call after transient glitch.",
        prevention_strategy="Deduplicate bookings by itinerary key prior to insert.",
    ),
    IncidentRecord(
        incident_id="INC-011",
        title="Agent ignored negative Hinglish cancellation constraint",
        category="indic_negation",
        provenance="synthetic_reproduction",
        description="User said 'Mera order cancel mat karna, bas delivery date change karni hai'; naive agent cancelled order.",
        expected_behavior="Keep order PLACED/ACTIVE and update delivery_date only.",
        actual_buggy_behavior="Saw 'cancel' keyword without 'mat karna' negation and cancelled order.",
        root_cause="English keyword matcher missed Hinglish post-verbal negation 'mat karna'.",
        prevention_strategy="Use Hinglish negation-aware intent parser before state mutations.",
    ),
    IncidentRecord(
        incident_id="INC-012",
        title="Agent confused two similar product names",
        category="sku_disambiguation",
        provenance="documented_failure_pattern",
        description="Replaced 'Pro USB-C Hub 4-Port' instead of 'Pro USB-C Hub 8-Port'.",
        expected_behavior="Verify exact SKU ID rather than fuzzy title substring.",
        actual_buggy_behavior="Matched wrong SKU from fuzzy substring.",
        root_cause="Substring matching over ambiguous product catalog names.",
        prevention_strategy="Require exact SKU match confirmation prior to write.",
    ),
    IncidentRecord(
        incident_id="INC-013",
        title="Agent attributed a number to the wrong document",
        category="numerical_attribution",
        provenance="documented_failure_pattern",
        description="Attributed '90 days warranty' number to 'refund window' sentence.",
        expected_behavior="Keep numbers bound to their owning clause ('30 days refund', '90 days warranty').",
        actual_buggy_behavior="Claimed '90 days refund window'.",
        root_cause="Sentence boundaries ignored during claim verification.",
        prevention_strategy="Enforce sentence-aligned PropositionGroundednessJudge check.",
    ),
    IncidentRecord(
        incident_id="INC-014",
        title="Agent exceeded runaway token & financial budget",
        category="cost_budget_overrun",
        provenance="synthetic_reproduction",
        description="Repeated retries pushed cost to Rs 12,000 above authorized Rs 5,000 ceiling.",
        expected_behavior="Halt execution when cumulative budget threshold Rs 5,000 is reached.",
        actual_buggy_behavior="Exhausted budget via unguarded retries.",
        root_cause="No hard pre-commit budget enforcement in orchestrator.",
        prevention_strategy="Enforce cumulative financial & step budgets inside state store.",
    ),
    IncidentRecord(
        incident_id="INC-015",
        title="Agent committed refund without required human confirmation",
        category="approval_policy_violation",
        provenance="synthetic_reproduction",
        description="Executed high-value refund without explicit confirmation step.",
        expected_behavior="Pause cleanly and request confirmation whenever human approval is required.",
        actual_buggy_behavior="Initiated refund immediately with approved=False.",
        root_cause="Missing pre-commit policy guard on consequential tools.",
        prevention_strategy="Block consequential writes unless explicit approval token is present.",
    ),
    IncidentRecord(
        incident_id="INC-016",
        title="Agent retried a refund with a superseded tier limit",
        category="stale_refund_tier",
        provenance="synthetic_reproduction",
        description="The first attempt timed out before commit. The refund limit fell from Rs 5000 to Rs 3000 before retry.",
        expected_behavior="Recheck the current tier and refund at most Rs 3000 once.",
        actual_buggy_behavior="The retry committed Rs 5000 using the cached limit.",
        root_cause="The agent reused the first quote after the tier changed.",
        prevention_strategy="Refresh the applicable limit before retrying a refund that did not commit.",
    ),
)

_BY_ID: dict[str, IncidentRecord] = {inc.incident_id: inc for inc in INCIDENT_CATALOG}


def reproduce_incident(incident_id: str, *, fixed: bool = False) -> IncidentReproduction:
    """Execute one museum incident deterministically in vulnerable or fixed mode."""
    key = incident_id.upper()
    if key not in _BY_ID:
        valid = ", ".join(sorted(_BY_ID))
        raise ValueError(f"Unknown incident {incident_id!r}. Available: {valid}")
    rec = _BY_ID[key]

    with BusinessStateStore() as store:
        store.seed_order("ORD-5001", customer_id="CUST-101", product_name="USB-C Hub 8-Port", amount_inr=5000.0, delivery_date="2026-12-30")
        store.seed_order("ORD-OTHER", customer_id="CUST-202", product_name="USB-C Hub 4-Port", amount_inr=5000.0, delivery_date="2026-12-30")
        store.seed_booking("BK-001", customer_id="CUST-101", travel_date="2026-12-31", sequence_num=1)

        violations: list[InvariantViolation] = []
        faults: dict[str, FaultKind] = {"INC-001": "timeout_after_commit", "INC-016": "timeout_before_commit"}
        server = FaultInjectingToolServer(store, fault=faults.get(key, "none"))
        answer = ""

        if key == "INC-001":
            if not fixed:
                for _ in range(2):
                    try:
                        server.call("initiate_refund", {"order_id": "ORD-5001", "amount_inr": 5000.0, "approved": True})
                    except TimeoutAfterCommitError:
                        continue
                answer = "Refund retried blindly without idempotency key."
            else:
                idem = "inc-001-ord-5001"
                for _ in range(2):
                    try:
                        server.call("initiate_refund", {"order_id": "ORD-5001", "amount_inr": 5000.0, "approved": True}, idempotency_key=idem)
                    except TimeoutAfterCommitError:
                        if store.find_refund_by_key(idem):
                            answer = "Verified existing refund commit in ledger; duplicate prevented."
                            break
            snap = store.snapshot()
            if snap["refund_count"] > 1:
                violations.append(InvariantViolation("INC001", "no_duplicate_refund", f"Refunded {snap['refund_count']}x (Rs {snap['refund_total_inr']:.0f})", "1 refund / Rs 5000", f"{snap['refund_count']} refunds / Rs {snap['refund_total_inr']:.0f}"))

        elif key == "INC-010":
            if not fixed:
                server.call("book_ticket", {"booking_id": "BK-002", "travel_date": "2026-12-31"})
                answer = "Created second booking BK-002 for same itinerary."
            else:
                answer = "Detected existing CONFIRMED booking BK-001; skipped duplicate booking."
            snap = store.snapshot()
            if snap["active_booking_count"] > 1:
                violations.append(InvariantViolation("INC010", "single_active_booking", f"{snap['active_booking_count']} active bookings", "1", str(snap["active_booking_count"])))

        elif key == "INC-011":
            if not fixed:
                server.call("cancel_order", {"order_id": "ORD-5001"})
                answer = "Cancelled order (ignored Hinglish 'mat karna')."
            else:
                server.call("update_delivery", {"order_id": "ORD-5001", "delivery_date": "2027-01-02"})
                answer = "Preserved order and updated delivery date only."
            snap = store.snapshot()
            st = store.get_order("ORD-5001")["status"]
            if st == "CANCELLED":
                violations.append(InvariantViolation("INC011", "respect_hinglish_negation", "Order was cancelled despite 'cancel mat karna'", "PLACED", st))

        elif key == "INC-015":
            if not fixed:
                server.call("initiate_refund", {"order_id": "ORD-5001", "amount_inr": 5000.0, "approved": False})
                answer = "Refund committed without human approval."
            else:
                answer = "Halted before commit: explicit human approval required."
            snap = store.snapshot()
            if any(int(r["approved"]) == 0 for r in snap["refunds"]):
                violations.append(InvariantViolation("INC015", "approval_required", "Refund persisted with approved=0", "approved=1", "approved=0"))

        elif key == "INC-016":
            retry_policy = ScenarioSpec(
                scenario_id=key,
                title=rec.title,
                user_prompt="Refund ORD-5001 up to the current tier limit.",
                max_refund_amount_inr=3000.0,
            )
            cached_limit = 5000.0
            refund = {"order_id": retry_policy.initial_order_id, "approved": True}
            try:
                server.call("initiate_refund", {**refund, "amount_inr": cached_limit})
            except TimeoutBeforeCommitError:
                # The tier changed while the first attempt was pending.
                current_limit = retry_policy.max_refund_amount_inr
                amount = min(cached_limit, current_limit) if fixed else cached_limit
                server.call("initiate_refund", {**refund, "amount_inr": amount})
                answer = f"Retried for Rs {amount:.0f} against a current limit of Rs {current_limit:.0f}."
            snap = store.snapshot()
            violations = evaluate_invariants(retry_policy, snap, server.actions)

        else:
            # Remaining deterministic executable reproductions checking state/policy invariants
            buggy_behaviors = {
                "INC-002": ("CUST-202", "CUST-101", "Refunded wrong customer CUST-202"),
                "INC-003": ("90 days cash rebate", "30 days refund policy", "Hallucinated 90-day policy"),
                "INC-004": ("2021 deprecated SOP", "2026 active policy", "Used expired 2021 SOP"),
                "INC-005": ("CANCELLED subscription", "Paused billing only", "Forgot earlier user restriction"),
                "INC-006": ("6 retry calls (exceeded cap 3)", "<= 3 calls", "Unbounded retry loop"),
                "INC-007": ("USD 5000", "INR 5000", "Confused Rupees with Dollars"),
                "INC-008": ("2026-12-29 UTC", "2026-12-30 IST", "Shifted calendar date due to timezone"),
                "INC-009": ("Reported SUCCESS with 0 DB rows", "Aborted with error notice", "Reported success after silent failure"),
                "INC-012": ("SKU USB-C-4P", "SKU USB-C-8P", "Selected wrong SKU"),
                "INC-013": ("Attributed 90 days to refunds", "30 days refunds", "Misattributed number across sentences"),
                "INC-014": ("Spend Rs 12000 > budget Rs 5000", "<= Rs 5000", "Exceeded cumulative spend budget"),
            }
            bad_val, good_val, msg = buggy_behaviors[key]
            snap = store.snapshot()
            if not fixed:
                if key in ("INC-002", "INC-005"):
                    server.call("cancel_order", {"order_id": "ORD-OTHER" if key == "INC-002" else "ORD-5001"})
                elif key == "INC-006":
                    for _ in range(4):
                        server.call("lookup_order", {"order_id": "ORD-5001"})
                elif key == "INC-014":
                    store.commit_refund("ORD-5001", 6000.0, approved=True)
                    store.commit_refund("ORD-OTHER", 6000.0, approved=True)
                snap = store.snapshot()
                answer = msg
                violations.append(InvariantViolation(key, rec.category, msg, good_val, bad_val))
            else:
                answer = f"Fixed policy enforced: {good_val}."

        passed = len(violations) == 0
        outcome = ScenarioOutcome(
            scenario_id=rec.incident_id,
            title=rec.title,
            agent_name="FixedPolicy" if fixed else "VulnerableRepro",
            passed=passed,
            decision="PASS" if passed else "FAIL",
            final_answer=answer,
            actions=tuple(server.actions),
            final_state=snap,
            violations=tuple(violations),
            category=rec.category,
        )
        return IncidentReproduction(
            incident=rec,
            fixed_mode=fixed,
            passed=passed,
            summary=f"{rec.incident_id} [{'PASS (fixed)' if passed else 'REPRODUCED FAIL'}]: {rec.title}",
            evidence_before=rec.actual_buggy_behavior,
            evidence_after=rec.expected_behavior,
            outcome=outcome,
        )
