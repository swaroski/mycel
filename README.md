<div align="center">

# mycel

**Solve practical problems with algorithms, and get answers that have been checked**

[![status](https://img.shields.io/badge/status-early--stage-f5a623)]()
[![license](https://img.shields.io/badge/license-Apache--2.0-5eead4)](LICENSE)

[Website](https://mycel-theta-five.vercel.app/) · [Problems it solves](#problems-it-solves) · [Install](#install) · [Use your own files](#use-your-own-files) · [AI agents](#ai-agents) · [Known limits](#known-limits)

</div>

Which invoices were paid twice? How much stock should we hold? Who works which shift?
Mycel answers questions like these from your own files. An ordinary algorithm works out
the answer, and separate code then reads the same files again and checks it. If the check
fails, Mycel says so.

It is free, runs on your own computer, and needs no AI model or account. If you want AI
agents, it also has a server where they can use these solvers, and where nothing sensitive
happens until you approve it.

![An answer in the web app: ten problems found in a set of invoices, each with the file and line it came from, and five checks that passed](docs/images/solved.png)

## Problems it solves

There are 63 solvers.

| area | question | solver |
|---|---|---|
| Money | Which invoices are unpaid, paid twice or wrong? | `document-audit` |
| | Why did the cloud bill go up? | `cloud-costs` |
| | Which ads lose money, and where should the budget go? | `campaign-budget` |
| | What is missing from our tax records? | `tax-records` |
| | Which contracts renew soon, and until when can we stop them? | `contract-calendar` |
| | Which customers are leaving? | `customer-watch` |
| | What do we sell at a loss, and why? | `profit-finder` |
| | Which public contracts and projects deserve a question? | `spending-review` |
| | Which tariff and which energy savings are worth it? | `energy-saver` |
| | Which price earns the most, for everybody or for each group of customers? | `pricing-optimizer` |
| | Will our business run out of cash? | `business-simulator` |
| Operations | How much stock should we hold, and when do we reorder? | `inventory-optimizer` |
| | Who works which shift? | `workforce-scheduler` |
| | Who works more than agreed, and where was rest too short? | `hours-review` |
| | Which skills are missing, and who could learn them? | `skills-planner` |
| | How many posts do we open, and by when? | `hiring-planner` |
| | Which lesson goes in which period and room? | `timetable-planner` |
| | When does each task of a project start, and which quote do we take? | `project-planner` |
| | How much will we sell in the next months? | `demand-forecaster` |
| | Which supplier gets which order? | `procurement-optimizer` |
| | Where does our process wait, and which steps are skipped? | `process-miner` |
| | When will a machine fail, and when should we replace it? | `failure-predictor` |
| | Which of our daily figures went wrong, and when? | `metric-watch` |
| Transport and places | Which vehicle visits which stop? | `vehicle-router` |
| | Which warehouses do we run, and what does each ship? | `distribution-planner` |
| | Where should a clinic, school or depot open? | `site-planner` |
| | Which road works save drivers the most time? | `traffic-planner` |
| | How often should each bus line run? | `public-transit` |
| Software and AI | Which service caused the incident? | `incident-finder` |
| | Which small edit makes the failing tests pass? | `code-repair` |
| | Which imports go round in a circle? | `architecture-review` |
| | How many replicas does each service need to keep the latency low? | `architecture-simulator` |
| | Which indexes make my SQL queries faster? | `database-optimizer` |
| | In what order should we move our systems to the new platform? | `migration-planner` |
| | Where did our AI agents go wrong? | `agent-review` |
| | Why did this agent run fail when the others worked? | `agent-debugger` |
| | Which language model should answer which questions, at the lowest cost? | `llm-optimizer` |
| | Which GPU should each training job run on, and when? | `gpu-planner` |
| Data and research | What is wrong in this table, and how do we repair it? | `data-quality` |
| | Is the difference between these groups real? | `experiment-analyst` |
| | Which patterns in this data hold up? | `hypothesis-finder` |
| | Did the training, the advert or the new rule cause the change? | `effect-finder` |
| | Do the numbers in this paper follow from its data? | `research-reproducer` |
| | What did earlier studies measure? | `literature-finder` |
| | Is this Lean 4 statement true? | `theorem-prover` |
| Science and engineering | Which dimensions give the best design? | `design-optimizer` |
| | Which material suits this part? | `material-selector` |
| | Which part gets too hot, and what is the cheapest cure? | `thermal-optimizer` |
| | How does this physical system develop over time? | `physics-simulator` |
| | Does the machine still behave like its model, and what comes next? | `digital-twin` |
| | Which test runs show the effect of each factor? | `experiment-designer` |
| Environment | Who gets how much water when there is not enough for all? | `water-optimizer` |
| | How much do we order so that less food is thrown away? | `waste-reduction` |
| | How much solar, wind and battery should we buy? | `renewable-planner` |
| | Which measures reach our emissions target at the lowest cost? | `carbon-optimizer` |
| | Where do trees and shade spare the most people from heat? | `urban-heat-analyzer` |
| | Where do our streams overflow in a storm, and what prevents it? | `flood-simulator` |
| Public services | Which food bank gets which surplus food, and who drives it? | `food-rescue` |
| | Which relief goods go to which place first? | `disaster-logistics` |
| | What on this website shuts out people with a disability? | `accessibility-auditor` |
| | Which household gets which home? | `housing-planner` |
| | What should I study on which day before the exam? | `education-planner` |
| | Which aid programmes help the poorest most within the budget? | `poverty-intervention` |

Most were [measured](#09-solvers), on public data where there was some. You can also
[write your own](docs/writing-a-solver.md).

## Install

### The solvers

You need Python 3.10 or later and git. This was tested on Linux and on Windows with WSL 2.

```bash
python3 -m venv mycel-env && . mycel-env/bin/activate
pip install "mycel[all] @ git+https://github.com/swaroski/mycel#subdirectory=python"
mycel solve document-audit --example
```

The last line solves the example that comes with a solver. `mycel list` shows all of them.
`pip install mycel` without the address gets you a different project with the same name.

### The web app and AI agents

You need Docker and a key for a model, here one from Anthropic.

```bash
git clone https://github.com/swaroski/mycel && cd mycel
umask 077
echo "MYCEL_MODEL=claude-opus-5-6
ANTHROPIC_API_KEY=your key
MYCEL_TOKEN=$(openssl rand -hex 32)" > .env
docker compose up --build
```

Open http://localhost:4000 and sign in with the `MYCEL_TOKEN` in the file `.env`. The first
build takes a few minutes, and the image is 1.6 GB. To use only the solvers, leave out the
first two lines of `.env`. The image has every solver except `theorem-prover`, which needs
Lean.

Other models work too, such as those of OpenAI, Google and DeepSeek, or local ones with
Ollama. The [settings](#08-running-the-server) list them all, and how to run the server
without Docker.

## Use your own files

In the web app, drop your tables on the Solve page. It compares their columns with what each
solver reads and lists the ones that fit, and what is missing for those that nearly fit.

Ask which solver fits, see which files and columns it takes, and run it:

```bash
mycel suggest "which invoices were paid twice"
mycel inspect document-audit
mycel solve document-audit --dataset invoices=invoices.csv --dataset payments=bank.csv
```

Add limits with `--constraint`, as in `--constraint "service_level >= 95%"`. Each run is
saved with its files in `mycel-runs/`, together with a report you can open in a browser.
`mycel verify` checks a saved run again. `mycel notebook` turns one into a Jupyter notebook that
holds its own files, to share it or go on from there.

### Check an answer from ChatGPT or another AI

If an AI already gave you a roster or a plan, save its reply in a file and check it against
your own files:

```bash
mycel check workforce-scheduler reply.md --dataset staff=staff.csv --dataset shifts=shifts.csv --dataset demand=demand.csv
```

```
The answer is wrong. It fails 4 of 11 checks.

  [   FAIL] skills (constraint): Ines Costa fills a senior place on 2026-02-03 without that skill
  [   FAIL] coverage (constraint): 18 of 94 places filled, 100% asked for
```

This is part of the result for a roster that Claude Haiku 5.5 wrote for the example. It works for
rosters, timetables, delivery routes, project plans, the choice of sites and invoice reviews.
In the web app, paste the reply under "Check an answer you already have".

### Ask what if

`mycel whatif` solves the problem again with some facts changed, and says whether the plan you
have would still work:

```bash
mycel whatif workforce-scheduler --config problem.yaml --change "staff.hourly_cost * 1.1" --change "staff without name = Hugo Berg"
mycel whatif site-planner --config problem.yaml --change "sites.cost ~ 20%" --runs 40
```

The second one moves every cost at random by up to 20%, 40 times, and shows how often the plan
stays within its limits. In the web app this is a panel with sliders on every finished solve. It
also draws what more of a limit buys, such as a shorter way to the clinic for more budget.

### Get a solver for a question none of these answers

In the web app, open Solve and describe your question. A language model asks for the facts it
needs, writes a solver and repairs it until its tests pass. The part that checks the answers is
written separately, by a model that never sees the solver's code. You get the code, the tests and
an example, and nothing is saved until you have read it. This needs a language model, and took
between 1.5 and 5 minutes and 11 to 42 cents for four questions with Claude Haiku 5.5.

`mycel prove` runs the same tests on any solver. It changes the example in ways whose effect is
known, and spoils answers to see whether the checker notices.

### Watch a plan

Press "Watch this plan" on a finished solve to get an address for it. When another system sends
new facts there, such as a sick employee, Mycel checks whether the plan still works. If it does
not, a new one is waiting for you. A new roster changes as few people's days as the rules allow.
Mycel puts nothing in force by itself.

An agent can send the news too. Give it the id of the watch and a schedule, for example "every
morning, read yesterday's deliveries from our shop system and pass late ones to this watch".
Other AIs can use `mycel_tell_watch` over MCP. Under Automations, the history of a watch shows
how its numbers moved with each piece of news, and lets you try what if on the facts of today.

### Follow problems until they are gone

Under Checkup, drop the Excel or CSV files you have. Mycel shows which questions they can answer, runs those
checks and keeps what it finds under Problems. Each problem has the rows behind it, the money at
stake, causes, plans and an owner. You approve a plan and carry it out, or have an agent do it. The problem closes when a later check of
newer files no longer finds it.

When you approve a plan you can say how much money agents may move for it. The server counts the
amounts in their calls and refuses the one that would pass the limit. Every change they made outside
is listed, and an agent can put it back where that is possible. Under Rules you set for each
department how far agents may go, from nothing to carrying out approved plans.

Your other system gets a `problem.due` message when a date is three days away and when it has passed.
`mycel install ./pack.yaml` adds the questions of another department to the checkup.

The business map shows which supplier, product or machine is behind several problems. Impact keeps
what you measured apart from what was only at stake.

Other programs can use `/api/problems`, `/api/impact` and `/api/map`, and other AIs have
`mycel_list_problems`, `mycel_problem`, `mycel_add_to_problem` and `mycel_track_problems` over MCP.
[What works and what is missing](docs/business-platform.md) has the details.

### Invite other people

On a server that was started with `MYCEL_TOKEN`, the page People makes a link for each person you want
to let in. A link works once and for seven days. The person stays signed in until they have been away for a month.

| role | may |
|---|---|
| Reader | see everything and change nothing |
| Member | run checks and agents, and work on problems |
| Manager | also approve plans and calls, and say that a problem is gone |
| Admin | also set rules, connections, keys and people |

The history of a problem names who did each step, and the audit log names who made each change. A new
role counts from the next click, and removing somebody signs them out at once.

Everybody can read everything, including files about hours and pay. There is no way yet to hide a
department from a role. The server keeps only hashes of links and sign-ins.

### Let solvers compete

"Set the challenge" on a finished solve draws changed versions of the problem and hides them. Any
solver you enter is run on them, and the solver you started from judges every answer, so an entry
cannot pass by its own word. You can also have the language model invent a method. It writes one,
sees how it scored on practice problems and tries again, up to eight times. Only its best version
meets the hidden problems. Nothing is saved until you have read the code.

```bash
mycel challenge new clinics --judge site-planner --goal average_distance --config problem.yaml
mycel challenge enter clinics --solver ./my-solver
```

To let others work on a problem, add `--anonymous`, or tick the box in the web app. It puts
made-up names in the tables wherever the solver reads no meaning in them, and lists the text that
stays. Numbers and dates are not changed. Hand out the `public` folder, or the download on the
board, and keep the rest.

An entry runs with your permissions. Only enter solvers you trust.

### From Python

```python
from mycel import Problem, Solver

problem = Problem(
    objective="Minimize warehouse inventory costs",
    datasets=["inventory.csv", "sales.csv"],
    constraints=["service_level >= 0.98", "monthly_budget <= 100000"],
)
result = Solver.load("inventory-optimizer").solve(problem)
print(result.summary)
```

[python/README.md](python/README.md) goes further.

## AI agents

`mycel-server` gives each agent a terminal in a sandbox, a browser, a mailbox and the
solvers. You describe an objective, and the agents split the work and check each other's
results. Every call is held against what the agent was allowed to do, and written to a log
that shows if anyone changes it. Sending an email, clicking in a page or calling a service
you connected waits for your approval.

[Running the server](#08-running-the-server) explains all of this. If you build agents of
your own, you can use the Rust crates underneath with the framework you have.

## Known limits

- This is early software. Parts of it will change between versions.
- An answer is only as good as the files and prices you give it.
- On small cases a language model alone does as well as most of the solvers. What the
  solvers add there is speed, no cost per run and a checked answer.
- [Progress](docs/solver-progress.md) lists the weaknesses of each solver.

To help, see [CONTRIBUTING.md](CONTRIBUTING.md).

---

# How it works inside

The rest of this page is for developers.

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
| `mycel-connector` | live | 1 | runs beside an old bookkeeping program and carries out approved calls. The server's tests cover the rest of it |
| `mycel-server` | live | 130 | the crates above as one process: swarm runs, per-call grant checks, sandboxed tools, connected services, partner organizations, web workspace |

`cargo test --workspace` runs 236 tests. Two more need the internet and twelve need a Python with the solvers, named in `MYCEL_TEST_PYTHON`. Both kinds run with `cargo test --workspace -- --include-ignored`.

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
  mycel-connector runs beside an old bookkeeping program on a customer's computer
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

You need Rust 1.89, Node 22 and, on Linux, `bubblewrap`. [Install](#install) has the commands
for Docker, which keeps the server's data in a volume.

An objective goes to a coordinator agent, which decides whether to split it. Parts
that do not need each other are worked on at the same time, and a part that needs
the results of others waits for them. Each worker holds a signed grant narrowed to its own
resources and works its task one tool call at a time. Every call is checked
against the grant chain and the policy before it runs, then written to the
audit log. The coordinator reviews each result, and a rejected task goes to a
different worker. When nobody is left to redo it, the coordinator plans that task
another way, once.

After a restart, an objective that was cut off is marked as failed and can be
continued from its page, or with `POST /api/objectives/{id}/continue`. Tasks that
were finished stay finished. The agents are told about the call that was running
when the server stopped, since nobody knows whether it took effect.

| variable | what it does |
|---|---|
| `MYCEL_MODEL` | `openai:`, `openrouter:`, `deepseek:`, `gemini:`, `azure:`, `bedrock:`, `ollama:` or `compatible:` followed by a model name. Anything else is read as an Anthropic model id. Each hosted provider needs its API key variable, such as `DEEPSEEK_API_KEY`, and `compatible` needs `MYCEL_MODEL_URL`, for example that of a llama.cpp server. For `azure:` the name is that of your deployment, with `AZURE_OPENAI_ENDPOINT` and `AZURE_OPENAI_API_KEY`. For `bedrock:` it is the model id, with `AWS_REGION` and a Bedrock API key in `AWS_BEARER_TOKEN_BEDROCK`. Claude models read repeated instructions from a prompt cache. Unset, the server uses a stand-in that makes no model calls. |
| `MYCEL_MODEL_SMALL` | A cheaper model, written like `MYCEL_MODEL`, that splits objectives and writes summaries. |
| `MYCEL_MODEL_CHECK` | A model, written like `MYCEL_MODEL`, that judges the results of the agents. Unset, the model that did the work also judges it. |
| `MYCEL_MODEL_FALLBACK` | A model that is asked once when the first one fails. |
| `MYCEL_HIDE_DETAILS` | Set to `1`, email addresses, phone, card and US social security numbers are replaced by marks before text goes to a model provider, and put back in its reply. Names and postal addresses are not recognized. |
| `MYCEL_MAX_TOKENS` | The most model tokens one objective may use, 500,000 by default. An objective that reaches it fails instead of spending more. |
| `MYCEL_PRICES` | What models cost, in dollars for a million tokens read and written, written `<model>=<read>/<written>`, for example `my-model=1/5`. Two more numbers price the tokens read from and written to a prompt cache: `my-model=1/5/0.1/1.25`. Separate several models with commas. The cost of each objective is then shown. |
| `MYCEL_MAX_COST` | The most dollars one objective may cost. It needs `MYCEL_PRICES`, and a model without a price is then not used. |
| `MYCEL_MAX_SECONDS` | The most seconds one objective may take, with the time it waits for you. One can also be given a limit of its own when it starts. An objective that reaches it fails, and continuing it starts the clock again. |
| `MYCEL_MODELS` | Other model names the same provider serves, separated by commas. An objective can then ask for one of them. |
| `MYCEL_ORG` | This organization's domain, `mycel.workspace` by default. It names every agent and is written into every grant. Give each server a domain of its own before two of them work together. A runner and a policy file have to name the same domain as their server. |
| `MYCEL_DB` | SQLite file, `mycel.db` by default. Agents, mail, the audit chain, spawn limits, learned skills and the stop switch are stored there and survive a restart. Agent directories sit next to it in `<file>-agents/`, and the key that signs grants in `<file>-key`, which only the server's user may read. |
| `MYCEL_ADDR`, `MYCEL_TOKEN` | Listen address, `127.0.0.1:4000` by default. Any address other than loopback needs a token. Whoever signs in with it is the owner, and can [invite others](#invite-other-people). |
| `MYCEL_SANDBOX` | Agent shell commands run under bubblewrap with no network and no host files, each capped at 10 seconds, 256 processes, 100 MB per file and 4 GB of memory. An agent whose directory passes 500 MB can delete files but not write, and a command that takes it past that while running is stopped. If bubblewrap is missing, the terminal tool refuses to run. `none` runs commands as your own user, without those limits, and asks you to approve each one. |
| `MYCEL_SECRET_<NAME>` | A password or key agents can fill into a page without seeing it, written `<site>:<value>`, for example `MYCEL_SECRET_GITHUB=github.com:...`. It is only typed into pages on that site, never stored in the database, and removed from everything the agent reads back. |
| `MYCEL_RUNNERS`, `MYCEL_RUNNER_TOKEN` | Puts an agent's terminal and browser on a machine of its own: `worker-1=https://host:4100,worker-2=...`. On each of those machines run `MYCEL_TOKEN=<the runner token> MYCEL_TRUST_KEY='<the server's public key>' mycel-server runner`. The server prints that key when it starts. The address must be https unless the runner is on this machine. |
| `MYCEL_POLICY` | Path to a policy file that replaces the built-in one, for example to let agents click without asking. |
| `MYCEL_BROWSER` | Path to a Chromium binary for the browser tool. Unset, the server looks on `PATH` and in Playwright's download folder. With no Chromium, agents have no browser. |
| `MYCEL_INTEGRATION_<NAME>_TOKEN` | The token for the connected service named `<name>`, sent as a bearer token. It is never stored in the database. |
| `MYCEL_TOKEN_KEY` | 64 hexadecimal digits that encrypt the tokens of services a person signs in to. Make them with `openssl rand -hex 32` and keep a copy elsewhere: without this key the server does not start once such tokens are stored. |
| `MYCEL_PUBLIC_URL` | The https address people open this server at. Services send people back to `/oauth/callback` there. Unset, the server uses its own address if that is on this machine. |
| `MYCEL_INTEGRATION_<NAME>_CLIENT_SECRET` | The client secret for signing in to the service named `<name>`, if it gave you one. |
| `MYCEL_WEBHOOK_URL`, `MYCEL_WEBHOOK_SECRET` | Where to send a message when an objective or a solve ends, or when something waits for a person. It is signed as [Standard Webhooks](https://www.standardwebhooks.com) describes, with a secret that starts with `whsec_`. It names what happened and holds no content. |
| `MYCEL_STAFF`, `MYCEL_INSURERS`, `MYCEL_PRACTICE` | For policy changes, described below: who may ask for one, the file with the insurers' forms, and `1` to add a made-up insurer to try it on. |
| `MYCEL_REVIEW_FIXES` | Set to `1`, a fix learned from a recovery is kept only after you approve it in the inbox. Unset, it is kept as soon as the recovered result has been verified. |
| `MYCEL_PYTHON` | A Python that has the solver package from `python/`, for example `python/.venv/bin/python`. Unset, the server tries `python3` and runs without solvers if the package is not there. |
| `MYCEL_LEAN` | The folder of a Lean 4 toolchain, for `theorem-prover`. Unset, the server looks for `lean` on the path and in `~/.elan/bin`. |
| `MYCEL_RUST` | The folder of a Rust toolchain, for solvers that compile a program. Unset, the server asks the `rustc` on the path or in `~/.cargo/bin`. |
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
call wait for your approval. A rule can let chosen ones run, and so can a policy
file, for example everything under `service://github/*`. A service address must be
https unless the service runs on the same machine.

A service's first 40 tools are kept. For an API with more, name the ones
you want when you connect it, by name or by the start of a name followed by
`*`, such as `issues*`. An OpenAPI document may only send requests to the
host it was read from. When the API runs somewhere else, give the API's
address yourself when you connect it.

A service that people sign in to is set up on the same screen, with the
addresses, client ID and scopes from its developer page. The server uses OAuth 2 with
PKCE, stores the tokens encrypted, and renews them before they end. When a service
refuses to renew one, nothing is sent to it until somebody signs in again. Signing out
deletes the tokens and asks the service to end them.

When a write gets no clear answer, it is reported as unknown and is not tried again,
because it may have been carried out.

#### Rules

After you approve a call to a connected service, the inbox offers to always allow
calls like it. You choose for each argument whether it has to be the same, at most
some number, or anything. A rule can also ask every time or refuse. When
rules disagree, refusing wins, then asking. Only a signed-in person can make or
change a rule, and none gives an agent more than its grant covers. If a service
changes a tool, the rules for that tool rest until you say that they still fit. The
Rules screen shows how often each one was used and turns them on and off.

#### Other AIs that use your services

Any AI that speaks MCP can call your connected services without starting an
objective. Make a key for it on the External agents screen and choose which services
it opens. For Claude Code:

```
$ claude mcp add --transport http mycel https://your-server/mcp --header "Authorization: Bearer <the key>"
```

Its calls take the same steps as an agent's. One that a rule allows runs at once.
Any other returns the status `waiting` and an id, and appears in your inbox. The AI
asks `mycel_result` for the outcome. An approved call runs once, exactly as you saw it,
even if the server restarts in between. The server stores only a hash of each key, the
log names the key behind every call, and a revoked key stops working at its next one.

The hosted Claude apps can use such a key if the server has a public https address.
ChatGPT accepts no fixed key, so it cannot connect yet.

#### Old programs on a customer's computer

`mycel-connector` is a small program for the computer that an old bookkeeping program
runs on. Make a pairing code on the Connections screen, then on that computer:

```
$ mycel-connector pair https://your-server ABCD-EFGH-JKLM
$ mycel-connector run
```

It only connects outward, so no port has to be opened. It offers seven actions: find
customers, vendors, items and invoices, read an invoice, create a customer and create an
invoice. It takes no commands, queries or file names, and it checks the grant and the
proof of each call itself. When the computer is off, calls fail and say so, and none is
kept to run later.

So far it comes with one program, a company that does not exist. No real one is
supported yet, and it has been compiled for Windows but not run there.

#### Policy changes for an insurance agency

Staff listed in `MYCEL_STAFF` (`Dana Lee <dana@agency.example>, ...`) forward a client's
email to `requests@<your mail domain>`, or paste it on the Policy changes screen. A model
says which words of the email mean what. Code then looks every value up in the email,
finds the policy in the agency's own list, and fills in the insurer's form. Somebody
reads the sentence that says what will change, and approves it. The server submits the
form once and drafts the reply.

`MYCEL_INSURERS` names a file with a recipe for each insurer: the page to
sign in on, the links to follow, the label of each field, the one button that submits,
and the words in front of the confirmation number. Anything else that would need a
click stops the job. With `MYCEL_PRACTICE=1` there is a made-up insurer to try it on.
Check that an insurer's terms and your contract allow this before you write a recipe for
it. No real insurer has been tried.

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
sixty-three of them, and each run ends in a verdict from separate code that reads
the input files again. They use no language model.

| solver | measured on | result |
|---|---|---|
| `document-audit` | 20 invented ledgers of 400 invoices with planted errors | finds 99.7% of the errors, and 96% of what it reports is a planted error |
| `inventory-optimizer` | real weekly sales of 60 products, four quarters in turn | meets the 95% target in 3 quarters and reaches 94.7% in the fourth, where the textbook method reaches 83.8%, at 2.5% lower cost overall |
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
| `cloud-costs` | 100 invented bills with 400 planted rises | finds 381, with 7 false ones. Comparing each week with the last finds 330, with 300 false ones. |
| `metric-watch` | 100 invented sets of 12 daily figures, with 400 planted changes | finds 397, with 14 false ones. Comparing each week with the last finds 375, with 901 false ones. |
| `tax-records` | 60 invented books with 2,625 lost receipts | calls exactly those 2,625 payments undocumented. Taking the first receipt that fits calls 2,841. It finds all 528 wrong taxes and all 37 wrong returns. |
| `contract-calendar` | 300 invented lists of 60 contracts | names all 4,170 contracts whose notice is due within 60 days, with the right day. A reminder 30 days before the written end comes in time for 677. |
| `customer-watch` | 60 invented shops, where 2,277 of 12,000 customers left | finds 2,068 of them and wrongly names 114. The rule of nothing for 90 days finds 1,973 and wrongly names 210. |
| `hours-review` | 80 invented timesheets with 2,000 planted faults | finds all 2,000 and reports no other |
| `skills-planner` | 150 invented teams | the best training plan in all 150, confirmed by a second method. With a small budget it closes 687 gaps, and granting wishes in the order of the list closes 458. |
| `hiring-planner` | 60 invented companies | the cheapest plan in all 60, confirmed by a second method. Where work grows it costs 14% less than hiring once hours are missing, and 22% less than not hiring. |
| `profit-finder` | 60 invented shops with 360 products that lose money | finds all 360 with the right cause. None of them shows in the price list. |
| `campaign-budget` | 80 invented shops whose true answer to ads is known | its plans reach 80% of the best possible gain, and the usual rule 72%. The real gain lay in the range it gave in 71 of 80 cases. |
| `code-repair` | 30 faults written into 10 small programs | fixes 20, judged by tests it did not see. Claude Haiku 5.5 alone fixes 28. |
| `traffic-planner` | 4 public road networks with published solutions | passes every check in all 4, and is within 0.0005% of the best published objective in each |
| `distribution-planner` | 19 public warehouse problems from OR-Library | the best published cost in all 19 |
| `architecture-review` | the imports of 8 public Python packages | proves the smallest number of imports to change in all 8: 384 places, where removing every import that leads back takes 818 |
| `agent-review` | 5 generated logs of 200 agent runs each, with faults put in | finds all 171 faulty runs and blames no sound one. Real logs have not been tried. |
| `theorem-prover` | 142 statements in Lean 4, 60 of them false | proves 81 of the 82 true ones and none of the false ones |
| `literature-finder` | 250 abstracts from two searches of Europe PMC | reads 261 of 331 intervals and lists the other 70. The 50 that were compared with their sentences were right. |
| `hypothesis-finder` | 900 invented tables, half of them without any real relationship | makes a false claim in 2.8% of the tables, against 72% for believing every pattern, and finds 91% to 93% of the real ones |
| `demand-forecaster` | 1,428 public monthly series, 18 months ahead | an average error (sMAPE) of 13.9%, against 17.2% for the same month a year before and 14.0% for one good method for all. Ranges meant to hold 80% of the time held 76%. |
| `effect-finder` | a job training trial from the 1970s, with its control group swapped for people from two public surveys | $2,256 and $1,402, where the trial says $1,794. The plain difference says -$15,205 and -$8,498. With a cause left out of the data, its range is right 7 times in 100. |
| `digital-twin` | 5 curve-fitting problems certified by NIST, 36 invented machines | the certified constants in all 5. It notices all 12 machines that changed and raises no false alarm on the other 12. |
| `experiment-designer` | 28 two-level designs published by NIST | as few effects mixed up as in the published design in all 28 |
| `research-reproducer` | 60 claims from Student's 1908 paper, NIST and others | the right verdict on 59 |
| `design-optimizer` | 7 published engineering problems | the best published design in all 7, to within 0.002% |
| `renewable-planner` | a year of hourly use at 2 homes and 2 factories | proven cheapest in all 8 cases, 0.25% below the best of 961 sizes tried one by one |
| `waste-reduction` | weekly sales of 345 real products | keeps the limit on running short in all 6 cases, with 27% less waste than ordering for the busiest week |
| `failure-predictor` | valve seats of 41 real engines, and invented machines | foretells 13 failures where 19 happened. On invented machines that wear out, its plan costs 38.2% less than waiting for failures, and the best possible plan 38.6% less. |
| `process-miner` | a public log of 23,906 repairs | a map of 20 connections follows 35% of the cases from start to end. The 20 most used connections follow 24%. |
| `database-optimizer` | 336,776 real flights in SQLite, 14 queries | with 25 MB for indexes the queries take 92% fewer steps. An index for each filter saves 76%. |
| `accessibility-auditor` | 269 pages published with the right verdict by the W3C's ACT Rules group | decides 259 right. The first run had 247, before the rules were corrected with these pages in view. |
| `flood-simulator` | 36 worked values from textbooks and manuals | within 0.6% of all of them. It was not compared with a measured flood. |
| `water-optimizer` | 30 years of flow of the Rio Grande, with an invented reservoir and users | in all 6 cases worth as much as the best plan found by a network flow algorithm |
| `housing-planner` | 10 public matching problems of up to 1,270 households | houses as many as is possible in all 10. Going down the list without moving anyone does in 2. |
| `food-rescue` | 12 public orienteering problems for one van | the best published score in 8, and at most 2.4% below it in the other 4 |

The [benchmark results](python/benchmarks/README.md) have the other solvers, most of them tried on
invented cases, and say what was not measured.

```
$ cd python && python3 -m venv .venv && .venv/bin/pip install -e '.[all]'
$ .venv/bin/mycel solve workforce-scheduler --config src/mycel/solvers/workforce/example/problem.yaml
$ cd .. && MYCEL_PYTHON=$PWD/python/.venv/bin/python cargo run -p mycel-server
```

With `MYCEL_PYTHON` set, the Solve page in the web app runs any of them on your
files, or on its example. Describe your problem in plain words, and it finds the solver
that fits. It shows the answer with its checks, and can check it
again, solve it again, or save it with its inputs or as a report. The flow builder on the same page joins solvers, so
that one takes the table another made, and an editor lets you write a new one. Agents can solve the files in their own directory, on their
own machine if they have one. Each solve runs in the same sandbox as their terminal, without a network, and
goes through the same grant, policy and audit steps.

Start with [python/README.md](python/README.md). The
[benchmark results](python/benchmarks/README.md) include the cases the solvers
lose, [solver platform](docs/solver-platform.md) explains the design, and
[progress](docs/solver-progress.md) lists what is not built. To help, see
[CONTRIBUTING.md](CONTRIBUTING.md). [THIRD-PARTY.md](THIRD-PARTY.md) names the work of
others that mycel uses.

---

<div align="center">

license apache-2.0 · seeded from <a href="https://github.com/swaroski/agentrelay">agentrelay</a>

</div>
