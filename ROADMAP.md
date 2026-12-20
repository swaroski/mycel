# Roadmap

Phased so each step is a working, tested slice, not scaffolding.

## Phase 0 — done

Authorization core seeded from AgentRelay: identity, delegation/attenuation,
chain verification, trust store, policy engine, hash-chained audit.

## Phase 1 — adaptive runtime (next)

- Agent lifecycle state machine (Created/Ready/Running/Sleeping/Suspended/
  Completed/Failed/Terminated) in `mycel-swarm`.
- Durable task state, independent of any LLM context window.
- Capability registry (`mycel-registry`) with discovery separate from
  authorization.
- Dynamic, budget- and depth-bounded agent spawning.
- Acceptance tests: dynamic discovery, on-demand spawning, budget
  protection, crash recovery from checkpoint.

## Phase 2 — collaborative swarms

- Peer-to-peer messaging, shared mailboxes/boards, pub/sub.
- Task claiming without a mandatory central orchestrator.
- Independent verification between agents (not majority voting).
- Acceptance test: decentralized collaboration completes a task without a
  single orchestrator.

## Phase 3 — federation

- A2A/MCP-based external agent discovery and delegation (`mycel-federation`).
- Outbound data-sharing policy; external results treated as untrusted.
- Acceptance test: internal agent delegates to an authorized external agent
  without exposing internal infrastructure.

## Phase 4 — self-healing

- Failure detection/classification, bounded recovery via alternate
  capability or checkpoint restore (`mycel-healing`).
- Separate permanent-repair pipeline: diagnostic agent, sandboxed patch,
  regression tests, required approval before promotion.
- Acceptance test: a failed tool is routed around automatically; a
  candidate patch requires passing regression tests before promotion.

## Phase 5 — continual learning

- Episodic and procedural memory (`mycel-memory`), versioned candidate
  skills (`mycel-learning`).
- Promotion pipeline with an evaluator independent from the proposing
  agent; rollback on regression.
- Acceptance test: a learned recovery procedure is reused in a later task;
  a regressing candidate is rejected.

## Later

Collaboration-trained model integration, enterprise multi-tenancy
hardening, reference applications (enterprise assistant, coding swarm,
trading research, federated research) — see the original design notes for
full detail; these are scoped once Phases 1-5 are solid.

## Not planned

A full model-training stack implemented in Rust, an authorization bypass
for generated code ("Code Mode"), or self-modifying security policy.
