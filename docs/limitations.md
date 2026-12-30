# Scope & Limitations

1. **Zero-API Offline Execution:** Built-in reference policies (`NaiveRetryAgent`, `ResilientPolicyAgent`, `IndicResilientAgent`) run deterministically without live LLM calls so CI stays free and repeatable. Teams testing live OpenAI/Anthropic/LangGraph models wrap them via `AgentCallback` (`run_suite(agent_fn=...)`).
2. **YAML Loader Subset:** `load_scenarios()` handles both full JSON and flat list-of-mapping YAML manifests with Python stdlib alone (`dependencies = []`); deeply nested custom YAML constructs should use `.json`.
3. **Incident Provenance:** Scenarios in `INC-001`–`INC-016` label whether each case is a `synthetic_reproduction` or `documented_failure_pattern`.
