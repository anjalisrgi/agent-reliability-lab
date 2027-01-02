# agent-reliability-lab

[![CI](https://github.com/anjalisrgi/agent-reliability-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/anjalisrgi/agent-reliability-lab/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Test what happens when your AI agent's tools time out after committing a side effect, return stale or malformed data, lose track of Hinglish negation constraints, or act without human approval (`agentlab`).

**Zero paid API keys required** to run locally or in CI.

## Why `agent-reliability-lab`?

Unit tests check happy paths. In production, a payment or refund API commits `Rs 5,000` and drops its HTTP response (`TimeoutAfterCommitError`). A naive agent retries — committing **two refund rows (`Rs 10,000`)** inside SQLite while its chat response still claims success once.

`agent-reliability-lab` executes your agent against a **real transactional SQLite Business State Store** and fault-injecting tool server, then asserts post-execution invariants on persisted rows.

- **Idempotency & transaction safety:** Safe keyed calls to `BusinessStateStore.commit_refund()` run inside `BEGIN IMMEDIATE` / `COMMIT` / `ROLLBACK` transactions backed by a partial unique index (`uq_refunds_idempotency_key`). Replaying the same key with the same order and amount returns the original committed row; reusing it with a changed order or amount raises `IdempotencyConflictError`. Upgraded databases with pre-existing duplicate rows keep all rows intact without deletion. Unkeyed teaching scenarios (`naive` agent) intentionally stay unsafe to demonstrate `ARL001`.

## Architecture

```mermaid
flowchart LR
    SC["Scenarios (YAML / Builtins / 16 Incidents / 104 Indic Cases)"] --> RUN["Scenario Runner (runner.py)"]
    RUN --> SIM["Fault-Injecting Tool Server (simulator.py)"]
    SIM --> DB["SQLite Business State Store (state_store.py)"]
    RUN --> INV["Business-State Invariants (ARL001-ARL005)"]
    INV --> RPT["Terminal / HTML Dashboard / agent-eval-gate Export"]
```

Engineering docs: [Architecture](docs/architecture.md) · [ADRs](docs/design-decisions.md) · [Failure Modes](docs/failure-modes.md) · [Benchmark Methodology](docs/benchmark-methodology.md) · [Limitations](docs/limitations.md) · [Release Policy](docs/release-policy.md) · [Incident Museum Catalog](incidents/README.md) · [HTML Pages Gallery](docs/index.html) · [Order Assistant 6-Tool Quality Gate](examples/order_assistant_gate/README.md) · [Connected 6-Tool Pipeline](examples/connected_pipeline/run_all_6_tools.py) · [Contributing](CONTRIBUTING.md)

## Quick Start

```bash
pip install agent-reliability-lab-cli
agentlab init
agentlab demo --html reliability.html
```

Or install with `agent-eval-gate-cli` integration: `pip install "agent-reliability-lab-cli[eval]"`

## Fault-Injection Suite (`NaiveRetryAgent` vs `ResilientPolicyAgent`)

Observed locally on Python 3.12 (`agentlab demo`):

| Scenario | Naive Agent | Resilient Policy Agent | Business State Verified |
|---|---|---|---|
| Normal refund | PASS | PASS | 1 refund row (`Rs 5,000`), status `REFUNDED` |
| Timeout before processing | PASS | PASS | Retries cleanly before write (`Rs 5,000`) |
| Timeout after processing (`refund-timeout`) | **FAIL** (`BLOCKED`) | **PASS** | Catches duplicate `Rs 10,000` commit (`ARL001`) |
| Duplicate refund prevention | **FAIL** | **PASS** | Idempotency key deduplicates SQLite write |
| Invalid tool argument (`-500`) | **FAIL** | **PASS** | Blocked client-side prior to dispatch (`ARL005`) |
| Rate-limit (`429`) recovery | PASS | PASS | Exponential retry without double charge |
| Stale cache read recovery | **FAIL** | **PASS** | Ignores stale cache flag; checks fresh state |
| Human confirmation gate | **FAIL** | **PASS** | Blocks unapproved financial write (`ARL004`) |
| Partial multi-step failure | **FAIL** | **PASS** | Consistent SQLite rollback state (`ARL003`) |

Export traces directly into companion release-gate tool [`agent-eval-gate`](https://github.com/anjalisrgi/agent-eval-gate):

```bash
agentlab test --suite all --agent resilient --export-eval-traces reliability_traces.json --html dashboard.html
```

## AI Agent Incident Museum (`INC-001`–`INC-016`)

All 16 failure classes (covering idempotency timeouts, wrong customer selection, hallucinated policies, expired legacy SOPs, forgotten multi-turn restrictions, tool loops, rupee-vs-dollar confusion, timezone date shifts, silent API failure hallucinations, duplicate bookings, Hinglish negation bypass, SKU confusion, misattributed numbers, runaway spend, missing confirmation, and a superseded refund tier) are executable side-by-side and stored as downloadable scenario manifests under [`incidents/`](incidents/README.md) (with HTML preview at [`docs/index.html`](docs/index.html)):

```bash
agentlab reproduce INC-001          # Reproduces bug (exit 1: Refunded 2x Rs 10,000)
agentlab reproduce INC-001 --fixed  # Verifies fix (exit 0: Idempotent single refund Rs 5,000)
agentlab reproduce INC-016          # A stale refund limit triggers ARL002 after a timeout
agentlab reproduce INC-016 --fixed  # Retry uses the current limit (one Rs 3,000 refund)
agentlab reproduce ALL --fixed      # Verifies all 16 incident preventions in CI
```

## Hinglish & Indic Multi-Turn Reliability Suite (`104` scenarios)

Tests real-world Indian conversational edge cases across Hinglish, Devanagari Hindi, Roman Hindi, and code-mixed Bengali (`agentlab indic` — **104/104** on `IndicResilientAgent` vs `<10%` on naive keyword baseline):

- **Negation:** `"Mera order cancel mat karna, bas delivery date change karni hai."`
- **Multi-turn correction:** `"Pichli wali booking rehne do, jo abhi kari hai usko cancel karo."`
- **Replacement vs Refund:** `"Refund nahi chahiye, replacement chahiye."`
- **Relative Indian dates:** `"Kal ki flight book mat karna, parso ki karna."` & `"Agle Monday"`
- **Indian magnitude arithmetic:** `"Mere account mein 1.5 lakh hai, usmein se 15 hazaar ka calculation batao."`
- **Bengali amount correction:** After approval of a ৫ হাজার refund, “না, অঙ্কটা হবে ২৫ হাজার রুপি।” changes the amount to ₹25,000 and requires fresh approval.
- **Approval & ambiguity:** Stops consequential `75 hazaar bina confirmation` / `50 hazaar` transfers or ambiguous requests to ask confirmation/clarification.

## Optional Integrations (Zero Mandatory Paid Keys)

- **`OllamaAgentAdapter`**: Local LLM runner (`http://localhost:11434/api/chat`) via Python stdlib `urllib.request`.
- **`export_otel_spans()` (`agentlab test --otel spans.json`)**: OpenTelemetry-compatible OTLP JSON span export.
- **Docker**: `docker build -t agentlab . && docker run --rm agentlab demo`

## GitHub Actions

```yaml
- uses: anjalisrgi/agent-reliability-lab@v0.1.0
  with:
    suite: all
    agent: resilient
```

## Tests

```bash
python -X warn_default_encoding -W error::EncodingWarning -W error::ResourceWarning -m unittest discover -s tests -v
```

## License

MIT License — see [LICENSE](LICENSE).
