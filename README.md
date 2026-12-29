<div align="center">

# mycel

**infrastructure and a runtime for ai agent swarms**

[![status](https://img.shields.io/badge/status-early--stage-f5a623)]()
[![license](https://img.shields.io/badge/license-Apache--2.0-5eead4)]()
[![rust](https://img.shields.io/badge/rust-1.89-5eead4)]()

[dashboard](apps/dashboard/index.html) · [architecture](ARCHITECTURE.md) · [roadmap](ROADMAP.md)

</div>

---

### `$` what is this

Mycel is a set of Rust crates for running groups of AI agents under signed
grants that can only get narrower, and a server built from those crates.
Agents discover capabilities, share tasks in a swarm, work with other
organizations, recover from a failed tool and keep the fix. Every tool call
is checked against the agent's grant and a policy, then written to an audit
log.

You can use the crates beside the agent framework, tools and model provider
you already have. Or run `mycel-server` (§08), which gives each agent a
terminal, a browser and a mailbox, and gives you a web workspace where you
approve what agents do.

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

### §01 separation of authorities

No single component, an LLM included, can expand its own permissions.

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

### §02 a request end to end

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
lifetime or context. `mycel-grant` enforces that when a grant is issued and
again each time its chain is verified.

### §03 crates

| crate | ● | tests | what it does |
|---|---|---|---|
| `mycel-core` | live | 10 | SPIFFE-style identity, capability/resource pattern matching |
| `mycel-grant` | live | 29 | signed delegation grants (EdDSA), attenuation, chain verification, trust store |
| `mycel-policy` | live | 5 | resolves identity + capability + resource + chain → ALLOW / DENY / REQUIRE_APPROVAL |
| `mycel-audit` | live | 6 | hash-chained, tamper-evident audit log, per-tenant read scoping |
| `mycel-swarm` | live | 15 | agent lifecycle state machine, durable task state, budget-bounded spawning |
| `mycel-registry` | live | 7 | capability discovery, separate from authorization, per-tenant scoping |
| `mycel-messaging` | live | 18 | mailboxes, broadcast, pub/sub, task claiming, independent peer verification |
| `mycel-federation` | live | 8 | A2A/MCP external discovery and delegation, outbound policy, untrusted results |
| `mycel-healing` | live | 10 | failure classification, bounded recovery, gated repair pipeline |
| `mycel-memory` | live | 3 | episodic record log, versioned named procedural skills |
| `mycel-learning` | live | 6 | evaluator-gated promotion pipeline, rollback on regression |
| `mycel-examples` | live | 1 | reference swarm scenario wiring every crate into one flow |
| `mycel-trading` | live | 1 | trading swarm scenario, a second consumer of the platform |
| `mycel-server` | live | 76 | the crates above as one process: swarm runs, per-call grant checks, sandboxed tools, connected services, partner organizations, web workspace |

`cargo test --workspace` runs 186 tests. Two more need the internet and seven need a Python with the solvers, named in `MYCEL_TEST_PYTHON`. Both kinds run with `cargo test --workspace -- --include-ignored`.

### §04 roadmap

- [x] Phase 0, authorization core: identity, delegation/attenuation, chain verification, trust store, policy engine, hash-chained audit.
- [x] Phase 1, adaptive runtime: lifecycle state machine, durable task state, budget-bounded spawning (`mycel-swarm`), capability discovery (`mycel-registry`), and end-to-end acceptance tests that go from discovery through policy, budget-bounded spawn and crash recovery to audit.
- [x] Phase 2, collaborative swarms: peer-to-peer messaging, shared boards, task claiming and independent peer verification (`mycel-messaging`).
- [x] Phase 3, federation: A2A/MCP external agent discovery and delegation, outbound data-sharing policy, untrusted-by-default external results (`mycel-federation`).
- [x] Phase 4, self-healing: failure classification, bounded recovery via alternate provider, and a separate approval-gated permanent-repair pipeline (`mycel-healing`).
- [x] Phase 5, continual learning: episodic/procedural memory (`mycel-memory`), versioned candidate skills promoted only via an independent evaluator, with rollback on regression (`mycel-learning`).
- [x] Phase 6, reference application: one scenario (`mycel-examples`) wires every crate above into a single swarm, and a second (`mycel-trading`) reuses them for a different job.
- [x] Phase 7, enterprise multi-tenancy hardening: per-tenant isolation in discovery, audit and trust. One tenant cannot discover another's agents, read its audit records or forge its grants.
- [x] Server and workspace: `mycel-server` runs the crates as one process. Agents get sandboxed terminals, browsers and mailboxes, on the server or on machines of their own, and call the MCP and OpenAPI services you connect. Partner organizations hand each other work under signed grants, and you approve, steer and review it all in the web workspace (§08).

Full detail and acceptance criteria: [ROADMAP.md](ROADMAP.md).

### §05 using it

1. Write a policy (`policy.yaml`). It is declarative, and no LLM takes part in evaluating it:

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

2. Evaluate a request (`mycel-policy`):

```rust
use mycel_policy::PolicySet;

let policy = PolicySet::from_yaml(&std::fs::read_to_string("policy.yaml")?)?;
let result = policy.evaluate(&request); // ALLOW / DENY / REQUIRE_APPROVAL + reason code
```

3. Delegate narrower authority to a child agent (`mycel-grant`). A child can
only shrink what it was given:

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
    aud: None,                                         // None = inherit parent's audience
    max_value: None,
};
let child = child_claims(&parent_claims, &parent_token, spec, now)?; // rejects any escalation
let token = sign_grant(&child, &signing_key)?;
```

4. Spawn under an enforced budget (`mycel-swarm`):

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

5. Discover a capability before deciding whether to use it (`mycel-registry`).
Discovery authorizes nothing:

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

### §06 non-negotiable principles

- Framework-, model-, vendor- and infrastructure-neutral.
- Secure by default: cognition, authorization, execution and validation are separate authorities.
- Multi-tenant and auditable from the start.
- Adopted incrementally: use only the authorization core, only evaluation, or the full adaptive runtime.

### §07 workspace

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
  mycel-server  the runtime as one process, with an HTTP API, MCP endpoints and the web workspace
python/         solvers for optimization, reconciliation and scheduling, with a command line
apps/
  dashboard     static status snapshot (open apps/dashboard/index.html)
web/            the workspace and site that mycel-server serves
```

### §08 running the server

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
| `MYCEL_MAX_TOKENS` | The most model tokens one objective may use, 500,000 by default. An objective that reaches it fails instead of spending more. |
| `MYCEL_MODELS` | Other model names the same provider serves, separated by commas. An objective can then ask for one of them. |
| `MYCEL_ORG` | This organization's domain, `mycel.workspace` by default. It names every agent and is written into every grant. Give each server a domain of its own before two of them work together. A runner and a policy file have to name the same domain as their server. |
| `MYCEL_DB` | SQLite file, `mycel.db` by default. Agents, mail, the audit chain, spawn limits, learned skills and the stop switch are stored there and survive a restart. Agent directories sit next to it in `<file>-agents/`, and the key that signs grants in `<file>-key`, which only the server's user may read. |
| `MYCEL_ADDR`, `MYCEL_TOKEN` | Listen address, `127.0.0.1:4000` by default. Any address other than loopback needs a token. |
| `MYCEL_SANDBOX` | Agent shell commands run under bubblewrap with no network and no host files, each capped at 10 seconds, 256 processes, 100 MB per file and 4 GB of memory. An agent whose directory passes 500 MB can delete files but not write, and a command that takes it past that while running is stopped. If bubblewrap is missing, the terminal tool refuses to run. `none` runs commands as your own user, without those limits, and asks you to approve each one. |
| `MYCEL_SECRET_<NAME>` | A password or key agents can fill into a page without seeing it, written `<site>:<value>`, for example `MYCEL_SECRET_GITHUB=github.com:...`. It is only typed into pages on that site, never stored in the database, and removed from everything the agent reads back. |
| `MYCEL_RUNNERS`, `MYCEL_RUNNER_TOKEN` | Puts an agent's terminal and browser on a machine of its own: `worker-1=https://host:4100,worker-2=...`. On each of those machines run `MYCEL_TOKEN=<the runner token> MYCEL_TRUST_KEY='<the server's public key>' mycel-server runner`. The server prints that key when it starts. The address must be https unless the runner is on this machine. |
| `MYCEL_POLICY` | Path to a policy file that replaces the built-in one, for example to let agents click without asking. |
| `MYCEL_BROWSER` | Path to a Chromium binary for the browser tool. Unset, the server looks on `PATH` and in Playwright's download folder. With no Chromium, agents have no browser. |
| `MYCEL_INTEGRATION_<NAME>_TOKEN` | The token for the connected service named `<name>`, sent as a bearer token. It is never stored in the database. |
| `MYCEL_REVIEW_FIXES` | Set to `1`, a fix learned from a recovery is kept only after you approve it in the inbox. Unset, it is kept as soon as the recovered result has been verified. |
| `MYCEL_PYTHON` | A Python that has the solver package from `python/`, for example `python/.venv/bin/python`. Unset, the server tries `python3` and runs without solvers if the package is not there. |
| `MYCEL_MAIL_DOMAIN` | Gives each agent the address `<name>@<domain>` and an inbox. Agents can then mail each other. |
| `RESEND_API_KEY` | Lets agents mail addresses outside that domain through Resend. `MYCEL_MAIL_API` points at a compatible API instead. |
| `MYCEL_MAIL_WEBHOOK_SECRET` | The signing secret of a Resend webhook for the `email.received` event, sent to `/hooks/resend` on this server. Mail from outside then reaches agents' inboxes. It also needs `RESEND_API_KEY`, which the server uses to fetch each message. |

#### What an agent has

An agent keeps its name, identity, directory, browser profile and mailbox
from one objective to the next. It has up to six kinds of tool:

- a terminal in its own sandboxed directory
- a web page reader, and a downloader that saves one public file of up to
  20 MB into its directory under `downloads/`. Its terminal has no network,
  so this is how it gets a data file or a repository archive.
- a browser with one page that stays open while it works, where it can
  click, type and submit forms
- a mailbox
- the tools of any service you connect
- the solvers (§09), when the package is installed

Mail from outside reaches an agent in one of two ways. With Resend, point
a webhook for `email.received` at `/hooks/resend` and set
`MYCEL_MAIL_WEBHOOK_SECRET`. The server checks each webhook's signature,
refuses one more than five minutes old, and fetches the message from Resend.
With anything else that receives mail for the domain, have it post the
message to `/api/mail/inbound` as JSON with `from`, `to`, `subject` and
`text`, using the server's access token.

#### What waits for your approval

The built-in policy makes four things wait for your approval every time:
sending an email, where the request shows the whole message, clicking or
typing in a page, filling in a stored secret, where the request shows its
name, and calling a connected service, where the request shows the tool and
its arguments. A web request or download to an address the task did not
name also waits, under any policy, once the agent has read a page or its
mail, because that text can carry instructions.

A request waits up to a day for your answer. A grant lasts 30 minutes, and
each agent's grant is replaced before it runs out, so an objective can run
or wait for longer than that.

#### Outside services

You can connect outside services on the Connections screen: an MCP server,
or an HTTP API that publishes an OpenAPI document in JSON or YAML. The
server asks an MCP server which tools it has, whether that server answers
with JSON or with an event stream, and reads an API's operations
from its document. Agents call either kind with
`use <service>.<tool> | {arguments}`. The built-in policy makes every such
call wait for your approval; a policy file can allow chosen ones, for
example everything under `service://github/*`. A service address must be
https unless the service runs on the same machine.

A service's first 40 tools are kept. For an API with more, name the ones
you want when you connect it, by name or by the start of a name followed by
`*`, such as `issues*`. An OpenAPI document may only send requests to the
host it was read from. When the API runs somewhere else, give the API's
address yourself when you connect it.

#### Partner organizations

Two organizations can work together without sharing a token. Each gives
the other its domain, its address and its public key, shown on the External
agents screen, and adds the other as a partner there. A partner's agents
can then call `/federation/mcp` on your server to start an objective and
follow it. Every call has to carry a grant the partner signed for your
organization, with a proof for that exact request. The same grant is
refused by any other organization, and a second use of it is refused by
yours. What a partner starts always waits for your approval, it is filed
under a project of its own, and the partner sees no other objectives. To
have your agents call a partner, give its address when you add it and
connect that address on the Connections screen. Calls to it then carry a
grant of yours made out to that partner.

#### Other agents on your own side

An agent you already use, such as Claude Code, Codex or Cursor, can hand
Mycel an objective over MCP at `POST /mcp`, with the access token. It gets
four tools: start an objective, read one's status, list the latest 20, and
stop everything. With the solvers installed it gets three more, to list them,
solve a problem and read the result. What it starts waits for your approval unless it asks
otherwise.

#### Files, limits and projects

You can attach up to five files of 1 MB each to an objective. Each of its
agents finds them in its directory under `attachments/`. The files an agent
leaves in its directory can be downloaded from the Fleet screen, whichever
machine that directory is on. An objective can also be given a token limit
of its own, below the server's, a model from `MYCEL_MODELS`, and only some
of the tools. Its agents' grants then cover those tools and no others.

Notes saved under Memory are handed to every agent with its task, up to
6,000 characters. When there are more, the notes that share most words with
the objective are the ones handed over. An
objective can be filed under a project, and a note saved for a project goes
only to that project's agents. An automation runs an objective again on a
schedule, every ten seconds at the shortest.

#### Steering, pausing and stopping

You can steer, pause or stop one objective from its page without touching
the others, and the Swarms screen has pause and stop for each one that is
running. A paused objective finishes the step it is on and waits until you
resume it. A stopped one ends as failed at its next step.

You can retire an agent from the Fleet screen. Its grants stop verifying at
once, the objective it is working on fails, and it is never used again.

#### Agents on their own machines

A runner gives an agent's terminal, files and browser their own machine. Its
mailbox stays on the server. The runner checks every call itself: the call
has to carry the agent's grant chain, signed under the server's key, and the
agent's proof for that exact command, which works once. Someone who steals
the runner token can run nothing with it. When you retire an agent, the
server tells its runner, which refuses that agent's grants from then on,
across its own restarts too. An agent solves problems on that machine as well,
when the runner has the solver package. Name its Python there in `MYCEL_PYTHON`.

### §09 solvers

Some problems have an answer a program can check. `python/` holds solvers for
twelve of them, and each run ends in a verdict from separate code that reads
the input files again. They use no language model.

| solver | measured on | result |
|---|---|---|
| `document-audit` | 20 invented ledgers of 400 invoices with planted errors | finds 99.7% of the errors, and 96% of what it reports is a planted error |
| `inventory-optimizer` | real weekly sales of 60 products, four quarters in turn | meets the 95% target in 3 quarters, as the textbook method does, at 6% lower cost overall and slightly lower service. It refuses to sign off the one that missed. |
| `workforce-scheduler` | 7 public nurse rostering instances | keeps every rule in all 7 and equals the best published value in 3. The other 4 ended 0.2% to 17% above it after 50 seconds each. |
| `vehicle-router` | 7 public vehicle routing instances | passes every check in all 7. Costs average 0.24% above the best published ones, equal the best in 1, and are 0.56% above it at worst. |
| `project-planner` | 16 public project scheduling instances of 90 tasks | passes every check in all 16, and finishes as early as the best known plan in 13. The other 3 are 1% to 6% later. |
| `timetable-planner` | 7 public university timetables | keeps every rule in all 7 and reaches the best known penalty in 3. The penalties add up to 258 after 45 seconds each, against 184 for the best known. |
| `data-quality` | 6 public tables with known corrections | 85% to 100% of its repairs are right in 5 tables. In the sixth none matches the corrected version, which is damaged itself. |
| `energy-saver` | a year of readings from 20 real buildings | predicts an hour with a median error of 15.5%, against 21.1% for the average of that hour, and finds 178 of 200 faults added to the readings |
| `site-planner` | 20 public location problems of 100 to 900 places | reaches the proven best total in all 20, at up to 30 seconds each |
| `incident-finder` | 310 failures caused on purpose in two public microservice systems | names the faulty service first in 229 of 250 cases of starved or slowed services, against 131 for the signal with the highest peak. For faults in the code it manages 11 of 60, against 18. |
| `experiment-analyst` | 5 NIST datasets, 13 published vaccine trials, 2,000 invented experiments | agrees with NIST to 10 digits or more in 4 datasets and refuses to sign off the fifth. It claims a false difference in 4.7% of the experiments, against 28% without its correction. |
| `spending-review` | 22,640 contracts of the City of Chicago | finds all 200 split purchases and all 200 repeats that were added |

```
$ cd python && python3 -m venv .venv && .venv/bin/pip install -e '.[all]'
$ .venv/bin/mycel solve workforce-scheduler --config src/mycel/solvers/workforce/example/problem.yaml
$ cd .. && MYCEL_PYTHON=$PWD/python/.venv/bin/python cargo run -p mycel-server
```

With `MYCEL_PYTHON` set, the Solve page in the web app runs any of them on your
files, or on its example. It shows the answer with its checks, and can check it
again, solve it again or save it with its inputs. The flow builder on the same page joins solvers, so
that one takes the table another made, and an editor lets you write a new one. Agents can solve the files in their own directory, on their
own machine if they have one. Each solve runs in the same sandbox as their terminal, without a network, and
goes through the same grant, policy and audit steps.

Start with [python/README.md](python/README.md). The
[benchmark results](python/benchmarks/README.md) include the cases the solvers
lose, [solver platform](docs/solver-platform.md) explains the design, and
[progress](docs/solver-progress.md) lists what is not built.

---

<div align="center">

license apache-2.0 · seeded from <a href="https://github.com/swaroski/agentrelay">agentrelay</a>

</div>
