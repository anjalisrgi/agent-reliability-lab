# Architecture Decision Records (ADRs)

## ADR-001: Persisted SQLite Business State over String-Only Return Assertions

- **Decision:** Execute all tool mutations against real transactional SQLite tables (`orders`, `refunds`, `bookings`, `audit_log`) and assert invariants on the committed rows after execution.
- **Consequence:** An agent that triggers a refund, hits an ambiguous socket timeout, and blindly retries creates two rows in `refunds` (`Rs 10,000` vs `Rs 5,000`), even if the final chat reply claims success once.

## ADR-002: Consolidating the AI Agent Incident Museum Inside `agent-reliability-lab`

- **Decision:** House all 16 executable incidents (`INC-001`–`INC-016`) alongside core fault-injection invariants via `agentlab reproduce <ID> [--fixed]` rather than maintaining a disconnected Markdown-only repository.
- **Consequence:** Every incident runs reproducibly in CI with provenance explicitly labeled (`synthetic_reproduction` vs `documented_failure_pattern`).
