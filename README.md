<div align="center">

# mycel

**infrastructure for ai agent swarms — not another agent framework**

[![status](https://img.shields.io/badge/status-early--stage-f5a623)]()
[![license](https://img.shields.io/badge/license-Apache--2.0-5eead4)]()
[![rust](https://img.shields.io/badge/rust-1.89-5eead4)]()

[dashboard](apps/dashboard/index.html) · [architecture](ARCHITECTURE.md) · [roadmap](ROADMAP.md)

</div>

---

### `$` what is this

Mycel makes agents — in any framework, on any model — able to **discover**
capabilities, **connect** across organizations, **collaborate** in dynamic
swarms, stay **protected** by cryptographic authorization, **heal** from
failures, and **learn** from experience, without being rewritten.

It sits alongside your orchestration graph, tools and model provider. It
does not replace them.

```
$ git clone https://github.com/swaroski/mycel
$ cargo test --workspace
```

### `$` why

Single agents and fixed orchestrator/worker pipelines break down once a task
needs an unfamiliar capability, cross-organization collaboration, or
recovery from an unexpected failure. Mycel adds that adaptive layer without
asking every team to standardize on one framework.

---

### §01 — separation of authorities

No single component — including an LLM — can expand its own permissions.

```mermaid
flowchart TD
    A["Agent<br/>decides what expertise is needed, what to attempt"] --> P
    P["Policy engine<br/>ALLOW / DENY / REQUIRE_APPROVAL<br/>(mycel-policy)"] --> R
    R["Runtime<br/>enforces spawn / suspend / terminate / budget<br/>(mycel-swarm)"] --> E
    E["Evaluator<br/>validates an outcome, or a proposed learned<br/>improvement, before promotion"]
    E -.rejected.-> R
    style P fill:#111318,stroke:#5eead4,color:#d8dbe0
    style R fill:#111318,stroke:#5eead4,color:#d8dbe0
    style E fill:#111318,stroke:#5eead4,color:#d8dbe0
    style A fill:#111318,stroke:#6b7280,color:#d8dbe0
```

Agents propose. The policy engine and evaluator are deterministic and never
delegate a security-relevant decision back to an LLM.

### §02 — a request end to end

```mermaid
sequenceDiagram
    participant Agent as Child agent
    participant Grant as mycel-grant
    participant Policy as mycel-policy
    participant Runtime as mycel-swarm
    participant Audit as mycel-audit

    Agent->>Grant: sign_grant(child_claims(parent, narrower scope))
    Grant-->>Agent: attenuated delegation token
    Agent->>Policy: evaluate(identity, capability, resource, chain)
    Policy-->>Agent: Allow / Deny / RequireApproval
    alt Allow
        Agent->>Runtime: SpawnLedger::try_reserve(request)
        Runtime-->>Agent: reserved (within budget + depth limit)
        Agent->>Runtime: AgentLifecycle::transition(Running)
    end
    Agent->>Audit: append(decision, reason, chain hash)
```

A child delegation can only narrow a parent's capabilities, resources,
lifetime or context — never widen them. That is enforced in `mycel-grant`,
not trusted to the agent that requests it.

### §03 — crates

| crate | ● | tests | what it does |
|---|---|---|---|
| `mycel-core` | live | 10 | SPIFFE-style identity, capability/resource pattern matching |
| `mycel-grant` | live | 29 | signed delegation grants (EdDSA), attenuation, chain verification, trust store |
| `mycel-policy` | live | 5 | resolves identity + capability + resource + chain → ALLOW / DENY / REQUIRE_APPROVAL |
| `mycel-audit` | live | 5 | hash-chained, tamper-evident audit log, per-tenant read scoping |
| `mycel-swarm` | live | 15 | agent lifecycle state machine, durable task state, budget-bounded spawning |
| `mycel-registry` | live | 7 | capability discovery, separate from authorization, per-tenant scoping |
| `mycel-messaging` | live | 18 | mailboxes, broadcast, pub/sub, task claiming, independent peer verification |
| `mycel-federation` | live | 8 | A2A/MCP external discovery and delegation, outbound policy, untrusted results |
| `mycel-healing` | live | 10 | failure classification, bounded recovery, gated repair pipeline |
| `mycel-memory` | live | 3 | episodic record log, versioned named procedural skills |
| `mycel-learning` | live | 6 | evaluator-gated promotion pipeline, rollback on regression |
| `mycel-examples` | live | 1 | reference swarm scenario wiring every crate into one flow |
| `mycel-server` | live | 34 | the crates above as one process: swarm runs, per-call grant checks, sandboxed tools, web workspace |

`cargo test --workspace` — **117 tests, 0 failed** as of the last local run.

### §04 — roadmap

- [x] **Phase 0** — authorization core: identity, delegation/attenuation, chain verification, trust store, policy engine, hash-chained audit.
- [x] **Phase 1** — adaptive runtime: lifecycle state machine, durable task state, budget-bounded spawning (`mycel-swarm`), capability discovery (`mycel-registry`), and end-to-end acceptance tests (discovery → policy → budget-bounded spawn → crash recovery → audit).
- [x] **Phase 2** — collaborative swarms: peer-to-peer messaging, shared boards, task claiming and independent peer verification (`mycel-messaging`).
- [x] **Phase 3** — federation: A2A/MCP external agent discovery and delegation, outbound data-sharing policy, untrusted-by-default external results (`mycel-federation`).
- [x] **Phase 4** — self-healing: failure classification, bounded recovery via alternate provider, and a separate approval-gated permanent-repair pipeline (`mycel-healing`).
- [x] **Phase 5** — continual learning: episodic/procedural memory (`mycel-memory`), versioned candidate skills promoted only via an independent evaluator, with rollback on regression (`mycel-learning`).
- [x] **Phase 6** — reference application: one scenario (`mycel-examples`) wires every crate above into a single swarm, proving the platform is generic rather than single-purpose.
- [x] **Phase 7** — enterprise multi-tenancy hardening: per-tenant isolation in discovery, audit and trust — one tenant can't discover, audit-read, or forge grants for another.

Full detail and acceptance criteria: [ROADMAP.md](ROADMAP.md).

### §05 — using it

**1. Write a policy** (`policy.yaml`) — declarative, no LLM in this path:

```yaml
apiVersion: mycel.dev/v1alpha1
kind: Policy
id: abc-supplier-v1
subjects:
  - organization: xyz.com
rules:
  - { id: read-inventory, action: inventory.read, resource: "supplier://abc/*", effect: allow }
  - { action: quote.create, effect: allow, conditions: { max_value: 100000 } }
  - { action: quote.create, effect: approval, conditions: { value_above: 100000 } }
  - { action: payment.execute, effect: deny }
delegation:
  allowed: [inventory.read, pricing.read]
  forbidden: [payment.execute]
  max_depth: 2
```

**2. Evaluate a request** (`mycel-policy`):

```rust
use mycel_policy::PolicySet;

let policy = PolicySet::from_yaml(&std::fs::read_to_string("policy.yaml")?)?;
let result = policy.evaluate(&request); // ALLOW / DENY / REQUIRE_APPROVAL + reason code
```

**3. Delegate narrower authority to a child agent** (`mycel-grant`) — a child
can only shrink what it was given, never grow it:

```rust
use mycel_grant::{child_claims, sign_grant, DelegationSpec};

let spec = DelegationSpec {
    sub: child_agent_id,
    holder: child_public_key,
    cap: vec![Capability::parse("inventory.read")?], // must be a subset of parent.cap
    res: None,                                        // None = inherit parent's resources
    dcap: vec![],                                      // what this child may re-delegate
    mdd: parent_claims.mdd.saturating_sub(1),          // max delegation depth, decremented
    ttl_seconds: 900,
};
let child = child_claims(&parent_claims, &parent_token, spec, now)?; // rejects any escalation
let token = sign_grant(&child, &signing_key)?;
```

**4. Spawn under an enforced budget** (`mycel-swarm`):

```rust
use mycel_swarm::{AgentLifecycle, SpawnLedger, SpawnRequest, SwarmBudget};

let mut ledger = SpawnLedger::new(SwarmBudget {
    max_concurrent_agents: 10,
    max_depth: 3,
    max_total_cost: 10_000,
});
ledger.try_reserve(&SpawnRequest { parent: Some(parent_id), depth: 1, estimated_cost: 50 })?;

let mut lifecycle = AgentLifecycle::new();
lifecycle.transition(mycel_swarm::AgentState::Ready)?;
lifecycle.transition(mycel_swarm::AgentState::Running)?;
```

**5. Discover a capability before deciding whether to use it** (`mycel-registry`)
— discovery never implies authorization:

```rust
use mycel_registry::{DiscoveryQuery, Registry};

let found = registry.discover(&DiscoveryQuery {
    capability: Some(Capability::parse("inventory.*")?),
    ..Default::default()
});
// `found` may include entries this agent's own grant does not cover —
// mycel-policy still has the final say before any invocation.
```

Every decision above is appended to the hash-chained log in `mycel-audit` so
it's attributable and tamper-evident after the fact.

### §06 — non-negotiable principles

- Framework-, model-, vendor- and infrastructure-neutral.
- Secure by default: cognition, authorization, execution and validation are separate authorities.
- Multi-tenant and auditable from the start.
- Adopted incrementally — use only the authorization core, only evaluation, or the full adaptive runtime.

### §07 — workspace

```
crates/
  mycel-core    identity, capability/resource model
  mycel-grant   delegation grants, attenuation, chain verification, trust
  mycel-policy  policy engine (ALLOW / DENY / REQUIRE_APPROVAL)
  mycel-audit   hash-chained audit log
  mycel-swarm   agent lifecycle, durable task state, spawn budgets
  mycel-registry capability discovery, separate from authorization
  mycel-messaging mailboxes, broadcast topics, shared task board
  mycel-federation A2A/MCP external discovery, outbound policy, delegation
  mycel-healing failure classification, bounded recovery, repair pipeline
  mycel-memory  episodic record log, versioned procedural skills
  mycel-learning evaluator-gated promotion pipeline, rollback on regression
  mycel-examples reference swarm scenario wiring every crate into one flow
  mycel-trading trading swarm scenario — second platform consumer
  mycel-server  the runtime as one process, with an HTTP API and an MCP endpoint
apps/
  dashboard     static status snapshot (open apps/dashboard/index.html)
web/            the workspace and site that mycel-server serves
```

More crates land as each roadmap phase ships.

### §08 — running the server

`mycel-server` runs the crates above as one process and serves the web workspace.

```
$ cd web && npm install && npm run build && cd ..
$ MYCEL_MODEL=openrouter:anthropic/claude-haiku-5.5 cargo run -p mycel-server
$ open http://127.0.0.1:4000
```

An objective goes to a coordinator agent, which splits it only when the parts
are independent. Each worker holds a signed grant narrowed to its own
resources and works its task one tool call at a time. Every call is checked
against the grant chain and the policy before it runs, then written to the
audit log. The coordinator reviews each result, and a rejected task goes to a
different worker.

| variable | what it does |
|---|---|
| `MYCEL_MODEL` | `openai:`, `openrouter:`, `ollama:` or `compatible:` followed by a model name. Anything else is read as an Anthropic model id. `openai`, `openrouter` and Anthropic need their API key variable, and `compatible` needs `MYCEL_MODEL_URL`. Unset, the server uses a stand-in that makes no model calls. |
| `MYCEL_DB` | SQLite file, `mycel.db` by default. Agents, mail, the audit chain, spawn limits, learned skills and the stop switch are stored there and survive a restart. Agent directories sit next to it in `<file>-agents/`. |
| `MYCEL_ADDR`, `MYCEL_TOKEN` | Listen address, `127.0.0.1:4000` by default. Any address other than loopback needs a token. |
| `MYCEL_SANDBOX` | Agent shell commands run under bubblewrap with no network and no host files, each capped at 10 seconds, 100 MB per file and 4 GB of memory. If bubblewrap is missing, the terminal tool refuses to run. `none` runs commands as your own user and asks you to approve each one. |
| `MYCEL_BROWSER` | Path to a Chromium binary for the browser tool. Unset, the server looks on `PATH` and in Playwright's download folder. With no Chromium, agents have no browser. |
| `MYCEL_MAIL_DOMAIN` | Gives each agent the address `<name>@<domain>` and an inbox. Agents can then mail each other. |
| `RESEND_API_KEY` | Lets agents mail addresses outside that domain through Resend. `MYCEL_MAIL_API` points at a compatible API instead. |

An agent keeps its name, identity, directory, browser profile and mailbox
from one objective to the next. It has four tools:

- a terminal in its own sandboxed directory
- a web page reader
- a browser that reads a page after its scripts have run
- a mailbox

Sending an email always waits for your approval, and the request shows the
whole message. A web request to an address the task did not name also waits,
once the agent has read a page or its mail, because that text can carry
instructions. Mail from outside reaches an agent when whatever receives mail
for the domain posts it to `/api/mail/inbound` as JSON with `from`, `to`,
`subject` and `text`.

You can retire an agent from the Fleet screen. Its grants stop verifying at
once, the objective it is working on fails, and it is never used again.

Not built yet: clicking and signing in from the browser, a separate machine
per agent, and total disk or process limits for an agent's directory.

---

<div align="center">

license apache-2.0 · seeded from <a href="https://github.com/swaroski/agentrelay">agentrelay</a>

</div>
