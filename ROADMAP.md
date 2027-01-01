# Roadmap

Phased so each step is a working, tested slice, not scaffolding.

## Phase 0 — done

Authorization core seeded from AgentRelay: identity, delegation/attenuation,
chain verification, trust store, policy engine, hash-chained audit.

## Phase 1 — adaptive runtime (done)

- [x] Agent lifecycle state machine (Created/Ready/Running/Sleeping/Suspended/
      Completed/Failed/Terminated) in `mycel-swarm`.
- [x] Durable task state (`TaskState`/`Checkpoint`), independent of any LLM
      context window — survives serde round-trip for crash recovery.
- [x] Dynamic, budget- and depth-bounded agent spawning (`SpawnLedger`).
- [x] Capability registry (`mycel-registry`) with discovery separate from
      authorization — an agent can find a `CapabilityEntry` it is still
      denied by `mycel-policy`.
- [x] Acceptance tests: dynamic discovery, on-demand spawning, budget
      protection, crash recovery from checkpoint (wired end-to-end through a
      runtime, not just unit-level) — `crates/mycel-swarm/tests/vertical_slice.rs`.

Phase 1 complete.

## Phase 2 — collaborative swarms (done)

- [x] Peer-to-peer mailboxes (`mycel-messaging::MailboxRouter`).
- [x] Broadcast topics / pub-sub with per-subscriber cursors (`TopicBoard`).
- [x] Task claiming without a mandatory central orchestrator (`TaskBoard`):
      atomic claim, claimant-only complete/release, stale claims recoverable.
- [x] Independent verification between agents (not majority voting):
      `TaskBoard::verify` — exactly one verifier's judgment decides, it can
      never be the claimant, and a failed check reopens the task for a
      different peer rather than being outvoted.
- [x] Acceptance test: decentralized collaboration completes a task without a
      single orchestrator — `crates/mycel-messaging/tests/decentralized_collaboration.rs`.

Phase 2 complete.

## Phase 3 — federation (done)

- [x] Outbound data-sharing policy (`OutboundPolicy`): a capability crosses
      the organization boundary only if a rule explicitly permits it for
      that external domain; unlisted capabilities are withheld by default.
- [x] External discovery strips internal infrastructure: `export_discoverable`
      returns only `{capability, description}`, never the internal
      provider's `AgentId`.
- [x] A2A/MCP-style external delegation (`delegate_to_external`): attenuates
      a grant to a domain-local federation bridge, audience pinned to
      exactly the external domain so it can't be replayed internally.
- [x] External results marked untrusted (`Untrusted<T>`) — no implicit
      unwrap, forcing a deliberate re-validation decision at the call site.
- [x] Acceptance test: internal agent delegates to an authorized external
      agent without exposing internal infrastructure —
      `crates/mycel-federation/tests/external_delegation.rs`.

Phase 3 complete.

## Phase 4 — self-healing (done)

- [x] Failure classification (`classify`): transient, provider-unavailable
      or likely-permanent, deciding whether automatic recovery even applies.
- [x] Bounded recovery via alternate provider (`BoundedRecovery::reroute`):
      a hard attempt budget, never the same failed provider twice, fails
      closed rather than looping forever when no alternate exists.
- [x] Separate permanent-repair pipeline (`RepairPipeline`): propose ->
      sandboxed regression test -> approval (by an identity independent of
      whoever diagnosed the defect) -> promote, each stage a one-way gate.
- [x] Acceptance test: a failed tool is routed around automatically; a
      candidate patch requires passing regression tests and independent
      approval before promotion —
      `crates/mycel-healing/tests/self_healing.rs`.

Phase 4 complete.

## Phase 5 — continual learning (done)

- [x] Episodic and procedural memory (`mycel-memory`): append-only episode
      log, versioned named procedural skills.
- [x] Versioned candidate skills with an evaluator-gated promotion pipeline
      independent from the proposing agent (`mycel-learning::PromotionPipeline`).
- [x] Rollback on regression: restores whichever version was promoted
      before, or removes the slot if there was none.
- [x] Acceptance test: a learned recovery procedure is reused in a later
      task; a regressing candidate is rejected before promotion —
      `crates/mycel-learning/tests/continual_learning.rs`.

Phase 5 complete.

## Phase 6 — reference application (done)

Proves the platform is generic, not single-purpose: one runnable example
wires every crate built so far into one coherent swarm, as documentation
and as a regression check. Genesis/trading-style specs are a future
*consumer* of this same platform, not a separate build.

- [x] A single reference scenario (`mycel-examples`) exercising, in one
      flow: discovery -> policy -> delegation -> budget-bounded spawn ->
      peer task claiming and independent verification -> outbound
      federation to a partner domain -> simulated provider failure and
      bounded reroute -> a learned recovery procedure promoted and reused.
- [x] Acceptance test: the reference scenario runs end to end against the
      real crates (no mocks) and asserts the outcome at each stage —
      `crates/mycel-examples/tests/reference_swarm.rs`.

Phase 6 complete.

## Phase 7 — enterprise multi-tenancy hardening (done)

- [x] Per-tenant isolation boundary in `mycel-registry` (`discover_within`)
      and `mycel-audit` (`AuditLog::read_for`): a tenant's discovery/audit
      queries cannot surface another tenant's entries, even with an
      otherwise-unrestricted query.
- [x] Tenant-scoped trust stores in `mycel-grant`: `Verifier::verify_chain`
      already looks up signing keys strictly by the root grant's declared
      `org` domain, so a grant signed under tenant A's key claiming to be
      tenant B's is rejected (`UnknownKey`) rather than accepted.
- [x] Acceptance test: two tenants sharing one deployment cannot discover
      each other's agents (`crates/mycel-registry/src/lib.rs`), read each
      other's audit events (`crates/mycel-audit/src/lib.rs`), or forge a
      grant under the other's trust domain
      (`crates/mycel-grant/tests/multi_tenant_trust.rs`).

Phase 7 complete.

## Server and workspace (done)

- [x] `mycel-server` runs the crates above as one process with an HTTP API,
  an MCP endpoint and the web workspace in `web/`.
- [x] Agents keep a name, a sandboxed terminal, a browser and a mailbox from
  one objective to the next, on the server or on a runner machine of their
  own. Grants are renewed while an objective runs.
- [x] Agents call the MCP servers and OpenAPI services the operator
  connects, and partner organizations hand each other objectives under
  signed grants.
- [x] The operator approves, steers, pauses and stops work, retires agents
  and reviews learned fixes.
- [x] Acceptance tests: `crates/mycel-server/tests/vertical_slice.rs`.

## Trading example (done)

- [x] `mycel-trading`, a trading swarm on the same crates, which shows that the
  platform is not tied to one domain. Project Genesis is a separate, much larger
  effort with a scope of its own.

## Solvers (done)

- [x] Fifty-four solvers in `python/`, each with a checker written apart from it, an
  example and a benchmark with its results in
  [python/benchmarks](python/benchmarks/README.md).
- [x] The Solve page, the flow builder, watches, challenges and `mycel prove`, and
  solvers that a model writes and a person approves.

[docs/solver-progress.md](docs/solver-progress.md) has the details and the known
weaknesses.

## Open

- Models trained on how agents work together. This needs a design first.
- Azure and Bedrock as model providers have not been tried with a real account.
- No one outside the project has reviewed a solver yet.

## Not planned

A full model-training stack implemented in Rust, an authorization bypass
for generated code ("Code Mode"), or self-modifying security policy.
