// Trace of the reference swarm scenario (crates/mycel-examples/tests/reference_swarm.rs),
// hand-transcribed from its event sequence. Not a live feed — same pattern as data.js.
// `peer` marks which other agent this event is a direct interaction with —
// that's what the agent-graph view below draws as an edge.
const ACTIVITY = [
  { t: "00:00.0", agent: "orchestrator", kind: "discover", label: "query research.* -> summarizer-a, summarizer-b" },
  { t: "00:00.1", agent: "orchestrator", kind: "policy", label: "evaluate research.summarize -> ALLOW (value 10 <= 100)" },
  { t: "00:00.2", agent: "orchestrator", kind: "grant", label: "sign_grant child_claims(summarizer-a, narrower scope)", peer: "summarizer-a" },
  { t: "00:00.3", agent: "orchestrator", kind: "spawn", label: "SpawnLedger::try_reserve depth 1 -> reserved", peer: "summarizer-a" },
  { t: "00:00.4", agent: "summarizer-a", kind: "lifecycle", label: "Created -> Ready -> Running" },
  { t: "00:00.6", agent: "summarizer-a", kind: "tool", label: "invoke research.summarize(research://web/*)" },
  { t: "00:01.1", agent: "summarizer-a", kind: "board", label: "TaskBoard::claim task-7" },
  { t: "00:01.4", agent: "summarizer-b", kind: "board", label: "TaskBoard::verify task-7 -> pass (independent peer)", peer: "summarizer-a" },
  { t: "00:01.6", agent: "orchestrator", kind: "federation", label: "delegate_to_external(partner.com, inventory.read)", peer: "partner-bridge" },
  { t: "00:02.0", agent: "partner-bridge", kind: "federation", label: "export_discoverable -> {capability, description} only", peer: "orchestrator" },
  { t: "00:02.3", agent: "summarizer-a", kind: "failure", label: "provider timeout classified: transient" },
  { t: "00:02.4", agent: "orchestrator", kind: "healing", label: "BoundedRecovery::reroute -> alternate provider (attempt 1/3)", peer: "summarizer-b" },
  { t: "00:02.9", agent: "summarizer-b", kind: "tool", label: "invoke research.summarize (rerouted)" },
  { t: "00:03.2", agent: "orchestrator", kind: "learning", label: "candidate skill proposed: reroute-on-timeout-v2", peer: "evaluator" },
  { t: "00:03.4", agent: "evaluator", kind: "learning", label: "EvaluationReport pass -> promote v2 (gate: independent evaluator)", peer: "orchestrator" },
  { t: "00:03.6", agent: "orchestrator", kind: "memory", label: "episodic record appended; skill v2 reused next task" },
  { t: "00:03.7", agent: "audit", kind: "audit", label: "append(decision, reason, chain hash) x9 — hash-chained" },
];

const KIND_COLOR = {
  discover: "#6b7280", policy: "#5eead4", grant: "#5eead4", spawn: "#f5a623",
  lifecycle: "#f5a623", tool: "#d8dbe0", board: "#5eead4", federation: "#a78bfa",
  failure: "#ef4444", healing: "#f5a623", learning: "#5eead4", memory: "#6b7280",
  audit: "#5eead4",
};
