# Solver platform

Mycel started as a runtime for agent swarms: signed grants, a policy engine, an
audit log and sandboxed tools. This page covers what was missing for solving
measurable problems, how the solvers fill that in, and why they are built the
way they are. [solver-progress.md](solver-progress.md) says what is done.

## What the repository lacked

| needed | before | now |
|---|---|---|
| a definition of a problem, a solution and a check | objectives were text, and results were text | `Problem`, `Candidate`, `Check`, `Finding` and `Result` in `python/src/mycel/core.py` |
| solvers | none | twelve, as folders with a manifest, and flows that join them |
| optimization engines | none | one linear model that runs on HiGHS or CP-SAT (`compute.py`), CP-SAT directly for projects and timetables, annealing in plain Python for large timetables, and PyVRP for routes |
| verification without a language model | a model reviewed another model's work | a separate `check` step that reads only the input files and the solution |
| reproducible runs | event history of an objective | saved runs with input hashes, versions and seed, plus `verify` and `replay` |
| benchmarks | tests only | `mycel benchmark`, against published values or a held-out period |
| access for agents | terminal, web, browser, mail, connected services | a `solve` tool, `/api/solves` and three MCP tools |
| a way to use it without code | none | the Solve page in the web app |
| solvers by other people | none | `mycel install github:owner/repo`, and a list of reviewed ones |

The swarm runtime already had what running solvers safely needs (identity,
policy, approval, audit, sandbox, stop switch), and none of that was rebuilt.

## How the parts fit

```mermaid
flowchart LR
    A[Agent] -->|"solve name | problem"| G[Grant, policy, approval, audit]
    H["HTTP and MCP"] --> S
    G --> S[mycel-server]
    C[mycel command] --> L
    S -->|sandbox, no network| L[Solver lifecycle]
    L --> P[prepare and propose]
    P --> E[HiGHS, CP-SAT or PyVRP]
    P --> K[check]
    K -->|failed| P
    K -->|passed| R[Result and saved run]
```

The server starts one Python process per solve. It sees its working directory
and the Python installation, the latter read-only. Limits are 3 minutes, 8 GB of
address space, 100 MB per file, and two solves at a time. An agent with its own
machine solves there, in the same sandbox, under the grant its runner checks.

## The HTTP and MCP interface

| request | what it does |
|---|---|
| `GET /api/solvers` | the installed solvers with their manifests |
| `POST /api/solves` | starts a solve from `solver`, `problem` and `files` (base64), up to 50 files and 24 MB; returns an id |
| `GET /api/solves` | the latest 100 |
| `GET /api/solves/{id}` | one, with its steps so far and its full result |
| `DELETE /api/solves/{id}` | removes it and its files |
| `POST /api/solves/{id}/cancel` | stops it |
| `POST /api/solves/{id}/verify` | checks the saved answer again |
| `POST /api/solves/{id}/replay` | solves it again and compares |
| `GET /api/solves/{id}/request` | the problem and files it was started with |
| `GET /api/solves/{id}/bundle` | everything saved, as a .tar.gz |
| `GET /api/solvers/{name}/example` | a solver's example problem and files |
| `PUT /api/flows/{name}` | saves a solver made of other solvers, or changes it |
| `DELETE /api/flows/{name}` | removes it |
| `PUT /api/solvers/{name}` | saves a solver with its code, or changes it |
| `GET /api/solvers/{name}/source` | gives that code back |
| `DELETE /api/solvers/{name}` | removes it |

Over MCP the same things are `mycel_list_solvers`, `mycel_solve` and
`mycel_solve_result`. Partner organizations do not get them.

## Decisions

Python for solvers, Rust for authority. The optimization libraries are
Python packages. Rust keeps every decision about who may do what, and the two
meet at a process boundary with JSON on each side.

The checker shares no code with the solver. Two implementations of the same
rules cost more to write, but a misread rule then shows up as a disagreement. The
inventory solver has two simulators for this reason.

A solution passes through JSON before it is checked. The checker sees
exactly what the user receives.

HiGHS by default, CP-SAT as an option. HiGHS gives the same roster on each
run. CP-SAT is faster on large rosters, and serves as a second opinion when a
roster is called impossible or optimal.

PyVRP for routes. OR-Tools' routing engine was tried first and ended 5% to
15% above the best known cost on three public instances after 25 seconds. PyVRP
came within 0.6% on the same three, and gives the same plan on each run.

Unknown constraints stop the run. Leaving one out would return an answer to
a different problem.

A plan that fails its backtest is returned as `unverified`. The Christmas
quarter in the inventory benchmark does this. No setting was chosen by
how it did on that quarter.

A flow is data. It names solvers and says which table goes where, and holds no
code of its own. A person or an agent can therefore write one without anyone
having to trust new code. A flow cannot contain a flow, so none can contain itself.

A review is tied to the content of the files. A new version of a reviewed solver
counts as unreviewed until somebody reads it.

A solver written in the web app is code, so only the operator can save one, and
agents cannot. The server loads and lists all solvers inside the sandbox. A solver
that does not load, or that keeps the others from being listed, never takes
the place of the one it was meant to replace.

No plugin framework. A solver is a folder, and `MYCEL_SOLVERS` points to more
of them.

## Open questions

- How should solvers written by others be trusted? Loading one runs its code.
  `mycel install` pins a commit and a hash, and the list of reviewed solvers says
  who read which version. It is as good as its reviewers, and nobody is on it yet.
  A signature says who published the files. Whether their code is safe is left open.
  The server runs solvers in
  its sandbox, and the command line does not.
- How long should solves be kept? A person can delete one, and nothing removes
  old ones by itself.
- Would several agents do better than one on these problems? That has not been
  measured, so nothing here claims it.
