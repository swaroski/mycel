# mycel solvers

Solvers for problems that have a checkable answer. Each one computes a
solution with an ordinary algorithm, then a separate piece of code reads your
input files again and decides whether the solution holds. No language model is
involved, so a run costs no tokens.

Twenty-one are included:

| solver | what it does | method |
|---|---|---|
| `document-audit` | matches invoices to payments, contracts, receipts and the documents behind them, and quotes the file, line and value behind every finding | rule-based matching in exact decimal arithmetic |
| `inventory-optimizer` | sets a reorder point and an order-up-to level per product for a target service level | forecasting, simulation and integer programming |
| `workforce-scheduler` | builds rosters within working-time rules, or says which rule makes them impossible | integer programming (HiGHS, and OR-Tools CP-SAT if installed) |
| `vehicle-router` | plans which vehicle visits which stop, within capacities, delivery windows and shifts | genetic search (PyVRP) |
| `project-planner` | schedules tasks around shared crews, a deadline and a budget, chooses between quotes, and simulates delays and what they cost | constraint programming (OR-Tools CP-SAT) |
| `timetable-planner` | builds a school's week for classes, teachers and rooms | constraint programming (OR-Tools CP-SAT) and simulated annealing |
| `data-quality` | finds spoiled cells, gaps, duplicates and drift in a CSV file, and proposes repairs that can be undone | rules learned from the table |
| `energy-saver` | finds hours of unusual use in meter readings, forecasts the days ahead, compares tariffs and picks savings measures within a budget | least squares, and trying every combination |
| `site-planner` | chooses which sites to open so that people have the shortest way, within a budget or a number of sites | local search, a bound from Lagrangian relaxation, and integer programming (HiGHS) |
| `incident-finder` | ranks the services of a software system by how much their measurements, logs and traces changed when an incident began, and names the slowest steps | robust statistics, and the list of who calls whom |
| `experiment-analyst` | compares the groups of an experiment, corrects for the number of comparisons and pools the result with earlier studies | Welch intervals, permutation tests, Holm's correction and random-effects pooling |
| `spending-review` | goes through contracts and projects for overruns, delays, split purchases, repeats and single bids, and words each as a question | rules in exact decimal arithmetic |
| `cloud-costs` | finds which services in a cloud bill began to cost more, since when, and in which resource | each day against the same weekdays before it |
| `code-repair` | finds a small edit that makes a Python project's failing tests pass, or tests a change you wrote | lines ranked by which tests use them, and a run of the tests for every edit |
| `traffic-planner` | finds the roads that cost drivers the most time, and chooses which works to pay for | user equilibrium (conjugate Frank-Wolfe), solved again for every set of works tried, and a simulation of every vehicle if you ask for it |
| `distribution-planner` | decides which warehouses to run and what each ships to whom, and shows what happens when one fails | mixed-integer optimization (HiGHS), with prices that prove the shipping is the cheapest |
| `architecture-review` | finds circular dependencies in a program and the fewest places to change to break them | mixed-integer optimization (HiGHS), with circles that prove the number |
| `agent-review` | finds where runs of AI agents went wrong, from their tool calls | rules, and Fisher's exact test |
| `theorem-prover` | proves statements written in Lean 4, or checks a proof you wrote | Lean's automatic methods and induction, and its kernel for the check |
| `literature-finder` | lists the effects that published abstracts report, each with its interval, sentence and DOI, and which of your topics no paper covers | text patterns, and a check that every number is in its sentence |
| `hypothesis-finder` | proposes relationships between the columns of a table, and tests each on rows it held back | rank correlation and differences between groups, permutation tests and Holm's correction |

## Try it

You need Python 3.10 or later.

```
$ cd python
$ python3 -m venv .venv && . .venv/bin/activate
$ pip install -e '.[all]'
$ mycel solve document-audit --config src/mycel/solvers/audit/example/problem.yaml
$ mycel solve inventory-optimizer --config src/mycel/solvers/inventory/example/problem.yaml
$ mycel solve workforce-scheduler --config src/mycel/solvers/workforce/example/problem.yaml
$ mycel solve vehicle-router --config src/mycel/solvers/routing/example/problem.yaml
$ mycel solve project-planner --config src/mycel/solvers/project/example/problem.yaml
$ mycel solve timetable-planner --config src/mycel/solvers/timetable/example/problem.yaml
$ mycel solve data-quality --config src/mycel/solvers/quality/example/problem.yaml
$ mycel solve energy-saver --config src/mycel/solvers/energy/example/problem.yaml
$ mycel solve site-planner --config src/mycel/solvers/siting/example/problem.yaml
$ mycel solve incident-finder --config src/mycel/solvers/incident/example/problem.yaml
$ mycel solve experiment-analyst --config src/mycel/solvers/experiment/example/problem.yaml
$ mycel solve spending-review --config src/mycel/solvers/spending/example/problem.yaml
$ mycel solve cloud-costs --config src/mycel/solvers/billing/example/problem.yaml
$ mycel solve code-repair --config src/mycel/solvers/repair/example/problem.yaml
$ mycel solve traffic-planner --config src/mycel/solvers/traffic/example/problem.yaml
$ mycel solve distribution-planner --config src/mycel/solvers/distribution/example/problem.yaml
$ mycel solve architecture-review --config src/mycel/solvers/architecture/example/problem.yaml
$ mycel solve agent-review --config src/mycel/solvers/agents/example/problem.yaml
$ mycel solve theorem-prover --config src/mycel/solvers/theorem/example/problem.yaml
$ mycel solve literature-finder --config src/mycel/solvers/literature/example/problem.yaml
$ mycel solve hypothesis-finder --config src/mycel/solvers/hypothesis/example/problem.yaml
```

`pip install -e .` alone is enough for `document-audit`, `data-quality`,
`energy-saver`, `incident-finder`, `spending-review`, `cloud-costs` and
`literature-finder`. The `optimize` extra adds
NumPy and SciPy for `inventory-optimizer`, `workforce-scheduler`, `site-planner`,
`traffic-planner`, `experiment-analyst` and `hypothesis-finder`, `cpsat` adds OR-Tools for
`project-planner` and `timetable-planner`, `routing` adds PyVRP for
`vehicle-router`, `code` adds pytest for `code-repair`, and `pdf` reads invoices that are PDF files or pictures. Scans
also need the `tesseract` program, which is `tesseract-ocr` on Debian and Ubuntu.

`theorem-prover` needs [Lean 4](https://lean-lang.org/install), about 3 GB on disk. It
is found by its `lean` command or by the folder in `MYCEL_LEAN`.

`scip` and `z3` add two more engines. When one engine finds that a roster, a project,
a timetable, a stock plan or a choice of sites is impossible, another that is
installed gets the same question, and the answer says whether they agree. Z3
calculates in fractions, so rounding cannot mislead it. The roster solver can also use
SCIP as its first engine, with `engine: scip`.

## Finding a solver

```
$ mycel suggest "choose which clinics to open within a budget"
```

`mycel install` with the name of one you have says so, and with any other name tells you
what does the same or how to look on GitHub.

This compares your words with what each solver says about itself. No model is used.
`mycel solve auto` goes one step further and solves the problem with the best match. If that
solver needs a table that another one can make from your files, it runs both.

## What a problem looks like

```yaml
solver: inventory-optimizer
objective: Keep 95% of demand in stock at the lowest holding and ordering cost
datasets:
  sales: sales.csv
  inventory: inventory.csv
constraints:
  - service_level >= 95%
seed: 1
```

`mycel inspect inventory-optimizer` lists the files, columns, constraints and
parameters a solver takes, and what it cannot do. A constraint or dataset the
solver does not know comes back as a question.

## What the answer means

| status | meaning |
|---|---|
| `solved` | every required check passed |
| `unverified` | there is a solution, but a required check failed or could not run |
| `infeasible` | no solution keeps every hard constraint, with the reasons |
| `needs_input` | something is missing or wrong, with questions |
| `too_large` | more than the solver can finish in reasonable time |

`mycel solve` exits with 0 only for `solved`, with 2 for the other statuses and
with 1 for an error. Each statement in a result is marked verified, estimate,
assumption, uncertain or unverified.

"Solved" covers what the checks cover. For a roster that is every rule in your
files. For stock levels it includes a test on 13 weeks the planner did not see,
which tells you how the method did then, and next quarter can still differ.

## Checking a run again

Every run is saved with copies of its inputs, their hashes, the library
versions, the seed and the checks. `report.html` in the same folder is the answer as
one page to read or print.

```
$ mycel verify mycel-runs/<run>    # check the saved solution again
$ mycel replay mycel-runs/<run>    # solve again and compare
```

A search that ends on its time limit can give a different roster the next
time. The result then says `time_limited: true`.

## Benchmarks

```
$ mycel benchmark document-audit
$ mycel benchmark inventory-optimizer
$ mycel benchmark workforce-scheduler    # about 4 minutes, downloads 7 public instances
$ mycel benchmark vehicle-router         # under a minute, downloads 7 public instances
$ mycel benchmark project-planner        # about a minute, downloads 16 public instances
$ mycel benchmark timetable-planner      # about 5 minutes, downloads 7 public instances
$ mycel benchmark data-quality           # about a minute, downloads 40 MB of public tables
$ mycel benchmark energy-saver           # about a minute, downloads 90 MB of meter readings
$ mycel benchmark site-planner           # about 2 minutes, downloads 20 public instances
$ mycel benchmark incident-finder        # about 12 minutes and 4 GB of memory, downloads 270 MB
$ mycel benchmark experiment-analyst     # about a minute, downloads 5 public datasets
$ mycel benchmark spending-review        # under a minute, downloads 5 years of city contracts
$ mycel benchmark cloud-costs            # under a minute
$ mycel benchmark code-repair            # about 2 minutes
$ mycel benchmark traffic-planner        # under a minute, downloads 4 public road networks
$ mycel benchmark hypothesis-finder      # about 3 minutes
```

`incident-finder` needs `pip install -e '.[bench]'` for its benchmark, to read the
downloaded files.

[benchmarks/README.md](benchmarks/README.md) has the results, including the
quarter in which the inventory solver missed its target.

## From Python

```python
from mycel import Problem, Solver

result = Solver.load("document-audit").solve(Problem.from_file("problem.yaml"))
print(result.status, result.summary)
```

[examples/first-solve.ipynb](examples/first-solve.ipynb) does the same step by step in a
notebook, from two small files to a checked answer.

## Fixing code

```
$ python3 -m zipfile -c shop.zip shop tests
$ mycel solve code-repair --dataset code=shop.zip
```

At least one test has to fail because of the fault. The answer is a diff, and your
files stay as they are. To test a change of your own, write it as JSON and add
`--dataset change=change.json`:

```json
[{"file": "shop/basket.py", "old": "amount > 100", "new": "amount >= 100"}]
```

This runs the project's code. On the command line it runs with your permissions, and
on the server in the sandbox.

## Searching the literature

```
$ mycel literature '"grip strength" AND "vitamin D" AND trial' --to papers.json
$ mycel solve literature-finder --dataset papers=papers.json
```

The words go to [Europe PMC](https://europepmc.org). The answer has a table of mean
differences that `experiment-analyst` takes as `earlier`. Its column `checked` is
empty, and `experiment-analyst` refuses the table until somebody has compared each
row with its paper and put their name there.

## What the answer depends on, and learning from past runs

```
$ mycel sensitivity site-planner --config problem.yaml --by 10
$ mycel lessons                                   # reads mycel-runs
$ mycel trial site-planner --set near=5           # or a folder with a changed version of the solver
```

`sensitivity` solves the problem again with each limit a little tighter and looser.
`lessons` shows how often each solver succeeded in your saved runs, and what went wrong
more than once. `trial` solves saved problems again with other settings and compares.
None of them changes a solver or a saved run. `mycel solve auto` prefers solvers that did
well before when two suit a problem about equally.

## Joining solvers

A flow is a solver made of other solvers. Each step takes files you give, or a
table that an earlier step made.

```yaml
name: clean-and-place
summary: Cleans a list of villages, then chooses where to open clinics.
steps:
  - name: clean
    solver: data-quality
    datasets: { table: villages }
  - name: place
    solver: site-planner
    datasets: { places: clean.cleaned, sites: sites }
    constraints: ["budget <= 1200000"]
```

```
$ mycel flow clean-and-place.yaml --to flows
$ export MYCEL_SOLVERS=$PWD/flows
$ mycel solve clean-and-place --dataset villages=villages.csv --dataset sites=sites.csv
```

`mycel flow` refuses steps that could not work together. A run stops at the first
step whose answer does not pass, and every step is checked by its own checker. A
limit for one run is written with the name of its step, as in
`--constraint 'place_budget <= 900000'`. `mycel inspect` lists the tables a
solver makes. If the columns have other names there, match them with
`columns: { places: { place: town } }`. The Solve page builds the same files
without typing them.

## Solvers from GitHub

```
$ mycel search routing --online                # public repositories with the topic mycel-solver
$ mycel install github:owner/repo              # or github:owner/repo/folder@tag
$ mycel uninstall <name>
```

A solver runs with your permissions when you use it from the command line, so
read it first. `install` shows the exact commit and asks before it adds
anything. If a file changes afterwards, the solver no longer loads. Anyone can
publish under the topic.

`install` also says who signed the solver, or that nobody did. It checks
the signature against the SSH keys that GitHub lists for that person, and
refuses one that does not hold. A signed solver is only replaced by one from the
same signer. To take another, uninstall yours first. Somebody who has taken over a
GitHub account can add a key to it, and a signature does not protect against that.

`src/mycel/reviewed.json` lists the solvers that somebody has read, with the hash
of what they read. `mycel install <name>` finds a listed solver without its
address, and `install` says whether the files in front of you are the reviewed
ones. The list is empty, because no solver has been published yet. To review a solver:

```
$ mycel review github:owner/repo --to somewhere-new
```

This downloads it without running it, points out code that could reach the
network, start programs or delete files, and prints the entry to fill in and
propose as a pull request.

Agents and tools are installed the same way. An agent is a brief that you can give an
objective to on the server, and a tool is the address of a service that you connect there.
Neither holds code. `mycel install` shows the whole brief, or the address, before it asks.

To add a solver of your own, see [writing a solver](../docs/writing-a-solver.md). It can
name other engines under `compute`, such as `simpy`, `duckdb` or `networkx`. Each is an
extra of this package, listed in `pyproject.toml`.

## From the Mycel server

`mycel-server` gives its agents a `solve` tool when it finds this package, and
offers the solvers over HTTP and MCP. See
[solver platform](../docs/solver-platform.md).

## Tests

```
$ pip install -e '.[dev]'
$ pytest
```

## Data

The inventory example uses weekly sales of 60 products from
[Online Retail II](https://archive.ics.uci.edu/dataset/502) by Daqing Chen
(UCI Machine Learning Repository, CC BY 4.0), summed by week with
`tools/prepare_online_retail.py`. Its stock levels, costs and lead times are
invented. The example of `hypothesis-finder` is the
[Palmer penguins](https://github.com/allisonhorst/palmerpenguins) data (CC0). The roster benchmark downloads its instances from
[schedulingbenchmarks.org](https://schedulingbenchmarks.org) and does not
redistribute them. The routing benchmark downloads its instances from the PyVRP
project on GitHub. The project instances are from PSPLIB, by way of
[ScheduleOpt](https://github.com/ScheduleOpt/benchmarks) (CC BY-SA 4.0), the
timetables from [cb-ctt](https://github.com/iolab-uniud/cb-ctt) by Ceschia, Da
Ros, Di Gaspero and Schaerf (CC BY 4.0), the spoiled tables from
[Raha](https://github.com/BigDaMa/raha) (Apache 2.0) and the meter readings from
the [Building Data Genome Project](https://github.com/buds-lab/the-building-data-genome-project)
(MIT). The software failures are from [RCAEval](https://github.com/phamquiluan/RCAEval)
(MIT), the location problems from OR-Library (MIT), the datasets with certified
results from the NIST Statistical Reference Datasets, and the contracts from the
[City of Chicago data portal](https://data.cityofchicago.org). The vaccine trials
are those of Colditz et al., JAMA 1994. The road networks are from
[Transportation Networks for Research](https://github.com/bstabler/TransportationNetworks),
which allows academic research only. All of them are downloaded when a benchmark runs. The other examples are
invented.
