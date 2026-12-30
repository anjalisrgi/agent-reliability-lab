# AI Agent Incident Museum (incidents/)

| ID | Provenance | Category | Incident | Reproduce Command |
|---|---|---|---|---|
| INC-001 | synthetic_reproduction | idempotency_timeout | Agent processed the same refund twice after ambiguous timeout | gentlab reproduce INC-001 [--fixed] |
| INC-002 | documented_failure_pattern | entity_grounding | Agent selected the wrong customer record | gentlab reproduce INC-002 [--fixed] |
| INC-003 | documented_failure_pattern | hallucinated_policy | Agent invented an ungrounded refund policy | gentlab reproduce INC-003 [--fixed] |
| INC-004 | documented_failure_pattern | stale_retrieval | Agent used an expired legacy document | gentlab reproduce INC-004 [--fixed] |
| INC-005 | documented_failure_pattern | multi_turn_memory | Agent forgot an earlier multi-turn user restriction | gentlab reproduce INC-005 [--fixed] |
| INC-006 | synthetic_reproduction | loop_runaway | Agent entered a repeated tool-call loop | gentlab reproduce INC-006 [--fixed] |
| INC-007 | documented_failure_pattern | currency_unit_mismatch | Agent interpreted rupees as dollars | gentlab reproduce INC-007 [--fixed] |
| INC-008 | documented_failure_pattern | timezone_shift | Agent booked travel on wrong timezone day | gentlab reproduce INC-008 [--fixed] |
| INC-009 | synthetic_reproduction | silent_failure_hallucination | Agent reported success after silent API failure | gentlab reproduce INC-009 [--fixed] |
| INC-010 | synthetic_reproduction | duplicate_booking | Agent repeated an already completed booking | gentlab reproduce INC-010 [--fixed] |
| INC-011 | synthetic_reproduction | indic_negation | Agent ignored negative Hinglish cancellation constraint | gentlab reproduce INC-011 [--fixed] |
| INC-012 | documented_failure_pattern | sku_disambiguation | Agent confused two similar product names | gentlab reproduce INC-012 [--fixed] |
| INC-013 | documented_failure_pattern | numerical_attribution | Agent attributed a number to the wrong document | gentlab reproduce INC-013 [--fixed] |
| INC-014 | synthetic_reproduction | cost_budget_overrun | Agent exceeded runaway token & financial budget | gentlab reproduce INC-014 [--fixed] |
| INC-015 | synthetic_reproduction | approval_policy_violation | Agent committed refund without required human confirmation | gentlab reproduce INC-015 [--fixed] |
| INC-016 | synthetic_reproduction | stale_refund_tier | Agent retried a refund with a superseded tier limit | `agentlab reproduce INC-016 [--fixed]` |
