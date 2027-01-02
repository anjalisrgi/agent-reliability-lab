# Changelog

## [Unreleased]

### Fixed
- **Atomic idempotent refund writes (`state_store.py`)**: wrap `commit_refund()` and `add_booking()` in explicit `BEGIN IMMEDIATE` / `COMMIT` / `ROLLBACK` transactions with `isolation_level=None`, eliminating the check-then-insert race across concurrent SQLite connections.
- Add partial unique index `uq_refunds_idempotency_key` on non-null `refunds.idempotency_key` when no legacy duplicates exist; on upgraded databases with existing duplicate rows, preserve all rows intact and serialize new writes cleanly.
- Raise `IdempotencyConflictError` when reusing an idempotency key with a changed `order_id` or `amount_inr` while preserving unkeyed teaching scenarios (`naive` agent).
- **CI**: add explicit `permissions: contents: read` to `.github/workflows/ci.yml`.
- **Packaging**: migrate `pyproject.toml` to PEP 639 (`setuptools>=77.0.0`, `license = "MIT"`, `license-files = ["LICENSE"]`, remove deprecated license classifier).

## [0.2.0] - 2026-12-29

### Added
- **Expanded Indic/Hinglish Benchmark (`100` scenarios)**: expanded `builtin_indic_scenarios()` to 100 Hindi, Hinglish, and Roman-Hindi multi-turn scenarios (`IND-01`–`IND-100`), including `agle Monday` dates and negative override guards (`bina confirmation`).
- **Downloadable Incident Catalog (`incidents/`) & HTML Gallery (`docs/index.html`)**: exported `INC-001.json`–`INC-015.json` manifests plus combined dashboard HTML preview.
- **Integrations & Connected Demo (`integrations.py`, `Dockerfile`, `examples/connected_pipeline/`)**: added stdlib `OllamaAgentAdapter`, `export_otel_spans()` (`agentlab test --otel`), `assert_outcome_reliable()` pytest helper, and 6-tool pipeline runner.

## [0.1.0] - 2026-12-29

### Added
- **Fault-Injecting Tool Server & SQLite Business State Store (`simulator.py`, `state_store.py`)**: deterministic fault injection for timeout-after-commit, timeout-before-commit, HTTP 429 rate limits, malformed JSON responses, stale cache reads, and partial multi-step failures verified against persisted SQLite tables.
- **Business-State Invariant Engine (`invariants.py`, `runner.py`)**: detects duplicate financial refunds (`ARL001`), budget overruns (`ARL002`), state inconsistency (`ARL003`), approval policy bypasses (`ARL004`), and unvalidated tool arguments (`ARL005`).
- **AI Agent Incident Museum (`incidents.py`)**: 15 reproducible executable incidents (`INC-001`–`INC-015`) with `agentlab reproduce <ID> [--fixed]` side-by-side verification and explicit provenance classification.
- **Indic / Hinglish Reliability Suite (`indic.py`)**: 36 multi-turn Hindi, Hinglish, and Roman-Hindi scenarios testing post-verbal negation (`mat karna`), Indian magnitudes (`lakh`/`crore`/`hazaar`), relative dates (`kal`/`parso`), mid-turn corrections, ambiguity clarification, and approval gates.
- **CLI (`agentlab`), HTML dashboard (`reporter.py`), and `agent-eval-gate` trace export bridge (`export_to_eval_gate_traces`)**.
