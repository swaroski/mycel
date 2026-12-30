# Solver platform

Mycel started as a runtime for agent swarms: signed grants, a policy engine, an
audit log and sandboxed tools. This page covers what was missing for solving
measurable problems, how the solvers fill that in, and why they are built the
way they are. [solver-progress.md](solver-progress.md) says what is done.

## What the repository lacked

| needed | before | now |
|---|---|---|
| a definition of a problem, a solution and a check | objectives were text, and results were text | `Problem`, `Candidate`, `Check`, `Finding` and `Result` in `python/src/mycel/core.py` |
| solvers | none | twenty-one, as folders with a manifest, and flows that join them |
| optimization engines | none | one linear model that runs on HiGHS, CP-SAT, SCIP or Z3 (`compute.py`), CP-SAT directly for projects and timetables, annealing in plain Python for large timetables, and PyVRP for routes |
| verification without a language model | a model reviewed another model's work | a separate `check` step that reads only the input files and the solution |
| reproducible runs | event history of an objective | saved runs with input hashes, versions and seed, plus `verify` and `replay` |
| benchmarks | tests only | `mycel benchmark`, against published values or a held-out period |
| access for agents | terminal, web, browser, mail, connected services | a `solve` tool, `/api/solves` and three MCP tools |
| a way to use it without code | none | the Solve page in the web app |
| solvers, agents and tools by other people | none | `mycel install github:owner/repo`, and a list of reviewed ones |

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
    P --> E[HiGHS, CP-SAT, SCIP, Z3 or PyVRP]
    P --> K[check]
    K -->|failed| P
    K -->|passed| R[Result and saved run]
```

The server starts one Python process per solve. It sees its working directory
and the Python installation, the latter read-only. A solver gets the memory
and seconds its manifest names under `resources`, and never more than 3 minutes, 8 GB of
memory and address space, and 100 MB per file. Two solves run at a time. Lean and Rust toolchains are
added read-only when they are installed. On Linux the processors are divided between the
solves by what each can use, which `resources.processors` in the manifest says, and again
when one ends. A long search then gets the ones a finished solve leaves. An agent with its own
machine solves there, in the same sandbox, under the grant its runner checks.

## The HTTP and MCP interface

| request | what it does |
|---|---|
| `GET /api/solvers` | the installed solvers with their manifests |
| `GET /api/packages` | the agents and tools that were installed; `agent` in `POST /api/objectives` names the one to use |
| `POST /api/solves` | starts a solve from `solver`, `problem` and `files` (base64), up to 50 files and 24 MB; returns an id |
| `GET /api/solves` | the latest 100 |
| `GET /api/solves/{id}` | one, with its steps so far and its full result |
| `DELETE /api/solves/{id}` | removes it and its files |
| `POST /api/solves/draft` | names the solver and the limits for a problem in plain words; a model reads them if there is one, and otherwise the words are matched |
| `POST /api/solves/sketch` | has the model write the first draft of a new solver, without saving or running it |
| `POST /api/solves/{id}/cancel` | stops it |
| `POST /api/solves/{id}/verify` | checks the saved answer again |
| `POST /api/solves/{id}/replay` | solves it again and compares |
| `POST /api/solves/{id}/sensitivity` | solves it again with each limit a tenth tighter and looser |
| `GET /api/lessons` | how each solver did in the solves kept here, and what to change |
| `POST /api/agents/review` | gives the calls of the latest 200 objectives to `agent-review`; returns the id of the solve |
| `GET /api/solves/{id}/request` | the problem and files it was started with |
| `GET /api/solves/{id}/bundle` | everything saved, as a .tar.gz |
| `GET /api/solves/{id}/report` | the answer as one HTML page |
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

`mycel solve auto` joins two solvers by itself when the one that suits the question lacks
a table that another can make from the files given. The table has to have every column
needed, at least two of them, and no limit may get lost. Otherwise nothing is joined.

A flow is data. It names solvers and says which table goes where, and holds no
code of its own. A person or an agent can therefore write one without anyone
having to trust new code. A flow cannot contain a flow, so none can contain itself.

A review is tied to the content of the files. A new version of a reviewed solver
counts as unreviewed until somebody reads it.

A solver written in the web app is code, so only the operator can save one, and
agents cannot. A model can write the first draft in the editor. It has not run when
the person sees it, and saving it takes the same step as for code they wrote. The server loads and lists all solvers inside the sandbox. A solver
that does not load, or that keeps the others from being listed, never takes
the place of the one it was meant to replace.

A task may wait for the results of others, and one that failed twice is planned
again, once. The model that makes the new plan sees which calls were made and which
failed. It does not see what they returned, because a web page could otherwise
write itself into the plan. An address that comes from an earlier task counts as
read from the web when that task read the web.

An objective that was cut off goes on only when a person says so. The call that was
running may have taken effect, and nobody can tell from the outside.

Skills of other people come with their solvers. A published solver can bring a
`skills.py`, and others load what is in it by name. The commit, the hash, the signature
and the review of the solver then cover its skills as well.

A published agent is a brief and a list of tools, and a published tool is an address.
Neither holds code. The list can only take tools away, and the person's objective comes
before the brief. The brief is shown in full before it is installed and again before it is
used, and text that cannot be seen is refused. Once a page has been read, an address in the
brief is not trusted the way one in the objective is.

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
- Do several agents do better than one on long jobs? On jobs of under half a minute
  one agent was as good, cheaper and faster
  ([results](../python/benchmarks/README.md#one-agent-and-several)). Jobs that take an
  agent many minutes have not been tried.
