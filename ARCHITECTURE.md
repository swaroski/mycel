# Architecture

## Separation of authorities

Mycel keeps four authorities independent so no single component — including
an LLM — can expand its own permissions:

- **The agent** decides what expertise is needed and what to attempt.
- **The policy engine** (`mycel-policy`) decides what is permitted.
- **The runtime** (swarm engine, scheduler) enforces execution boundaries:
  spawning, suspension, termination, budgets.
- **The evaluator** decides whether an outcome, or a proposed learned
  improvement, is actually valid before it is promoted.

Agents propose. The policy engine and evaluator are deterministic and never
delegate their decision back to an LLM for security-relevant choices.

## Current crates

- `mycel-core` — SPIFFE-style agent identity, capability and resource
  pattern matching (the vocabulary every other crate authorizes against).
- `mycel-grant` — signed delegation grants (EdDSA JWS), attenuation (a
  child grant can only narrow a parent's capabilities, resources, lifetime
  or context, never widen them), chain verification, trust store, signed
  trust/policy bundles.
- `mycel-policy` — the policy engine: resolves an identity + capability +
  resource + delegation chain to `ALLOW` / `DENY` / `REQUIRE_APPROVAL`.
- `mycel-audit` — hash-chained audit log; every decision is attributable and
  tamper-evident.

These are carried over from [AgentRelay](https://github.com/swaroski/agentrelay)
largely unchanged: that authorization core is the thing every other module
here (swarm, federation, healing, learning) must route through rather than
duplicate or bypass.

## Planned modules

Each is additive and independently adoptable — see ROADMAP.md for
sequencing and acceptance tests.

- `mycel-registry` — capability/agent/tool discovery registry, separate
  from authorization: an agent may discover a capability without being
  granted it.
- `mycel-swarm` — agent lifecycle (create/sleep/suspend/resume/terminate),
  dynamic spawning under budget and depth limits, task state machine,
  checkpoint/resume.
- `mycel-messaging` — durable mailboxes, broadcast, pub/sub, all messages
  treated as untrusted input, never privileged instructions.
- `mycel-federation` — external agent discovery and delegation over A2A/MCP,
  with federated trust and outbound data-sharing policy, distinct from
  internal spawning.
- `mycel-healing` — failure detection and classification, bounded recovery
  (retry, alternate capability, checkpoint restore), separate from a
  permanent-repair pipeline that always requires evaluation and approval
  before a patch is promoted.
- `mycel-learning` — episodic and procedural learning, versioned candidate
  skills and harness changes, promoted only through an evaluator that is
  never the same agent that proposed the change.
- `mycel-memory` — working/episodic/semantic/procedural/collective memory
  with provenance, tenant isolation, and candidate/quarantined/validated/
  rejected knowledge states.

## What Mycel deliberately does not do

It does not replace an existing orchestration framework (LangGraph, CrewAI,
etc.), does not run model training itself (external training infra is
integrated, not reimplemented), and does not let generated code, a repair
agent, or a learning pipeline bypass `mycel-policy` — authorization is
enforced at the resource boundary for every path, including Code Mode and
self-repair.
