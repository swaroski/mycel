# Mycel

Mycel is an adaptive infrastructure platform for AI agents, built in Rust.
It makes existing agents — in any framework, on any model — able to
**discover** capabilities, **connect** across organizations, **collaborate**
in dynamic swarms, stay **protected** by cryptographic authorization, **heal**
from failures, and **learn** from experience, without being rewritten.

Mycel is infrastructure, not another agent framework. It does not replace
your orchestration graph, your tools, or your model provider — it sits
alongside them.

## Why

Single agents and fixed orchestrator/worker pipelines break down once tasks
require unfamiliar capabilities, cross-organization collaboration, or
recovery from unexpected failures. Mycel adds that adaptive layer without
asking every team to standardize on one framework.

## What it does

- **Discover** — agents, tools, skills and knowledge, at runtime, across a
  capability registry with semantic and structured search.
- **Connect** — agents across organizations, networks, frameworks, models
  and infrastructure, via A2A, MCP, HTTP, and native adapters.
- **Collaborate** — dynamic swarms that form, delegate, exchange evidence,
  and coordinate without a mandatory fixed workflow or a single god agent.
- **Protect** — every agent has a verifiable identity; every delegated task
  has a bounded, attenuating authorization chain enforced at the resource
  boundary, not in a prompt.
- **Heal** — detect failures, recover the interrupted task through an
  alternative capability, and separately diagnose and propose a permanent
  repair, all audited.
- **Learn** — accumulate reusable procedures and evaluated improvements from
  completed tasks, promoted only after passing regression and security
  checks, never self-approved by the agent that proposed them.

## Non-negotiable principles

- Framework-, model-, vendor- and infrastructure-neutral.
- Secure by default: cognition (the agent), authorization (the policy
  engine), execution (the runtime) and validation (the evaluator) are
  separate authorities. No component can expand its own permissions.
- Multi-tenant and auditable from the start.
- Adopted incrementally — a team can use only the authorization core, only
  evaluation, or the full adaptive runtime.

## Status

Early stage. The authorization core (identity, delegation, trust, policy,
audit) is seeded from [AgentRelay](https://github.com/swaroski/agentrelay),
AgentRelay's production-grade sibling project, and already has signed
delegation chains, attenuation, and policy enforcement working and tested.
Swarm orchestration, federation, self-healing, and continual learning are
being built on top of it — see [ARCHITECTURE.md](ARCHITECTURE.md) and
[ROADMAP.md](ROADMAP.md).

## Workspace

```
crates/
  mycel-core    identity, capability/resource model
  mycel-grant   delegation grants, attenuation, chain verification, trust
  mycel-policy  policy engine (ALLOW / DENY / REQUIRE_APPROVAL)
  mycel-audit   hash-chained audit log
```

More crates (swarm runtime, discovery registry, federation, healing,
learning, memory) are added as each phase lands — see ROADMAP.md.

## License

Apache-2.0
