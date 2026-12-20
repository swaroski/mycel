// Hand-updated snapshot of real repo state — not a live feed. Regenerate by
// re-running `cargo test --workspace` and updating the numbers below.
const SNAPSHOT_DATE = "2026-12-20";

const CRATES = [
  { name: "mycel-core", desc: "Canonical identity, delegation and authorization model", tests: 10 },
  { name: "mycel-grant", desc: "Signed delegation grants, invocation proofs, chain verification, tenant-scoped trust", tests: 29 },
  { name: "mycel-policy", desc: "Built-in declarative policy decision point", tests: 5 },
  { name: "mycel-audit", desc: "Tamper-evident, hash-chained audit sinks, per-tenant read scoping", tests: 5 },
  { name: "mycel-swarm", desc: "Agent lifecycle state machine, durable task state, spawn budgets", tests: 15 },
  { name: "mycel-registry", desc: "Capability discovery, separate from authorization, per-tenant scoping", tests: 7 },
  { name: "mycel-messaging", desc: "Mailboxes, broadcast topics, shared task board, independent peer verification", tests: 18 },
  { name: "mycel-federation", desc: "A2A/MCP external discovery, outbound policy, untrusted-by-default results, delegation", tests: 8 },
  { name: "mycel-healing", desc: "Failure classification, bounded recovery via alternate provider, gated repair pipeline", tests: 10 },
  { name: "mycel-memory", desc: "Episodic record log, versioned named procedural skills", tests: 3 },
  { name: "mycel-learning", desc: "Evaluator-gated promotion pipeline for candidate skills, rollback on regression", tests: 6 },
  { name: "mycel-examples", desc: "Reference swarm scenario wiring every crate into one coherent flow", tests: 1 },
];

const PHASES = [
  { tag: "done", label: "Phase 0 — authorization core (identity, delegation, policy, audit)" },
  { tag: "done", label: "Phase 1 — adaptive runtime: lifecycle, task state, spawn budget, capability registry, end-to-end acceptance tests" },
  { tag: "done", label: "Phase 2 — collaborative swarms: mailboxes, pub/sub, task claiming, independent peer verification" },
  { tag: "done", label: "Phase 3 — federation: outbound policy, infra-hiding discovery, external delegation, untrusted results" },
  { tag: "done", label: "Phase 4 — self-healing: failure classification, bounded recovery, gated repair pipeline" },
  { tag: "done", label: "Phase 5 — continual learning: episodic/procedural memory, evaluator-gated promotion, rollback on regression" },
  { tag: "done", label: "Phase 6 — reference application: one scenario wiring every crate into a single swarm" },
  { tag: "done", label: "Phase 7 — enterprise multi-tenancy hardening: per-tenant isolation in discovery, audit and trust" },
];
