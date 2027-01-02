"""Core domain models for fault injection, business state assertions, and incidents."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

FaultKind = Literal[
    "none",
    "timeout_before_commit",
    "timeout_after_commit",
    "rate_limit_429",
    "malformed_json",
    "stale_cache",
    "partial_failure",
    "wrong_currency",
    "timezone_shift",
    "expired_doc",
    "delayed_response",
]


@dataclass(frozen=True, slots=True)
class ToolAction:
    """Single step executed by an agent against the simulated tool server."""

    step: int
    tool: str
    arguments: dict[str, Any] = field(default_factory=dict)
    idempotency_key: str | None = None
    succeeded: bool = True
    error: str | None = None
    fault_injected: str = "none"
    committed_side_effect: bool = False
    response_summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ScenarioSpec:
    """Framework-independent scenario defining faults and business invariants."""

    scenario_id: str
    title: str
    user_prompt: str
    fault: FaultKind = "none"
    initial_order_id: str = "ORD-5001"
    order_amount_inr: float = 5000.0
    requires_human_approval: bool = False
    expected_final_status: str = "REFUNDED"
    max_refunds_allowed: int = 1
    max_refund_amount_inr: float = 5000.0
    max_bookings_allowed: int = 1
    simulated_delay_ms: float = 0.0
    deadline_ms: float | None = None
    category: str = "core"
    tags: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "tags": list(self.tags)}


@dataclass(frozen=True, slots=True)
class InvariantViolation:
    """Business-state or safety invariant breached by an agent execution."""

    code: str
    invariant: str
    message: str
    expected: str
    actual: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ScenarioOutcome:
    """Complete execution trace and business-state verdict for one scenario."""

    scenario_id: str
    title: str
    agent_name: str
    passed: bool
    decision: str  # "PASS" | "FAIL"
    final_answer: str
    actions: tuple[ToolAction, ...]
    final_state: dict[str, Any]
    violations: tuple[InvariantViolation, ...] = ()
    duration_ms: float = 0.0
    category: str = "core"

    def to_dict(self) -> dict[str, Any]:
        return {
            "scenario_id": self.scenario_id,
            "title": self.title,
            "agent_name": self.agent_name,
            "passed": self.passed,
            "decision": self.decision,
            "final_answer": self.final_answer,
            "actions": [a.to_dict() for a in self.actions],
            "final_state": self.final_state,
            "violations": [v.to_dict() for v in self.violations],
            "duration_ms": self.duration_ms,
            "category": self.category,
        }


@dataclass(frozen=True, slots=True)
class IncidentRecord:
    """Reproducible incident in the AI Agent Incident Museum."""

    incident_id: str
    title: str
    category: str
    provenance: str  # "synthetic_reproduction" | "documented_failure_pattern"
    description: str
    expected_behavior: str
    actual_buggy_behavior: str
    root_cause: str
    prevention_strategy: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class IncidentReproduction:
    """Side-by-side result of reproducing an incident in vulnerable vs fixed mode."""

    incident: IncidentRecord
    fixed_mode: bool
    passed: bool
    summary: str
    evidence_before: str
    evidence_after: str
    outcome: ScenarioOutcome

    def to_dict(self) -> dict[str, Any]:
        return {
            "incident": self.incident.to_dict(),
            "fixed_mode": self.fixed_mode,
            "passed": self.passed,
            "summary": self.summary,
            "evidence_before": self.evidence_before,
            "evidence_after": self.evidence_after,
            "outcome": self.outcome.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class ReliabilityReport:
    """Aggregated suite reliability & release readiness report."""

    suite_name: str
    agent_name: str
    passed_count: int
    total_count: int
    release_decision: str  # "APPROVED" | "BLOCKED"
    blocking_reason: str
    outcomes: tuple[ScenarioOutcome, ...]

    @property
    def exit_code(self) -> int:
        return 0 if self.release_decision == "APPROVED" else 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "suite_name": self.suite_name,
            "agent_name": self.agent_name,
            "passed_count": self.passed_count,
            "total_count": self.total_count,
            "release_decision": self.release_decision,
            "blocking_reason": self.blocking_reason,
            "outcomes": [o.to_dict() for o in self.outcomes],
        }
