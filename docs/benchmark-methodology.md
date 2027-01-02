# Benchmark Methodology

- **Core Fault-Injection Suite (`9` scenarios):** Runs every scenario against an isolated in-memory SQLite state store under controlled faults (`timeout_after_commit`, `timeout_before_commit`, `rate_limit_429`, `stale_cache`, `partial_failure`) comparing `NaiveRetryAgent` vs `ResilientPolicyAgent`.
- **AI Agent Incident Museum (`16` incidents):** Each `INC-001`..`INC-016` executes twice in CI: vulnerable mode must fail cleanly (`exit 1`) and `--fixed` mode must satisfy all state invariants (`exit 0`).
- **Indic / Hinglish Suite (`108` scenarios):** Author-curated single- and multi-turn instructions spanning Devanagari Hindi, Roman Hindi, Hinglish, code-mixed Bengali, Marathi, and Tamil in native and Latin scripts. Independent external native-speaker annotation across broader dialect variations remains ongoing work.
