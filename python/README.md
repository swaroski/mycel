# mycel solvers

Solvers for problems that have a checkable answer. Each one computes a
solution with an ordinary algorithm, then a separate piece of code reads your
input files again and decides whether the solution holds. No language model is
involved, so a run costs no tokens.

Four are included:

| solver | what it does | method |
|---|---|---|
| `document-audit` | matches invoices to payments, contracts, receipts and the documents behind them, and quotes the file, line and value behind every finding | rule-based matching in exact decimal arithmetic |
| `inventory-optimizer` | sets a reorder point and an order-up-to level per product for a target service level | forecasting, simulation and integer programming |
| `workforce-scheduler` | builds rosters within working-time rules, or says which rule makes them impossible | integer programming (HiGHS, and OR-Tools CP-SAT if installed) |
| `vehicle-router` | plans which vehicle visits which stop, within capacities, delivery windows and shifts | genetic search (PyVRP) |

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
```

`pip install -e .` alone is enough for `document-audit`. The `optimize` extra
adds NumPy and SciPy for `inventory-optimizer` and `workforce-scheduler`,
`cpsat` adds OR-Tools, `routing` adds PyVRP for `vehicle-router`, and `pdf`
reads invoices that are PDF files with text in them.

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
versions, the seed and the checks.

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
```

[benchmarks/README.md](benchmarks/README.md) has the results, including the
quarter in which the inventory solver missed its target.

## From Python

```python
from mycel import Problem, Solver

result = Solver.load("document-audit").solve(Problem.from_file("problem.yaml"))
print(result.status, result.summary)
```

## Solvers from GitHub

```
$ mycel search routing --online                # public repositories with the topic mycel-solver
$ mycel install github:owner/repo              # or github:owner/repo/folder@tag
$ mycel uninstall <name>
```

A solver runs with your permissions when you use it from the command line, so
read it first. `install` shows the exact commit and asks before it adds
anything. If a file changes afterwards, the solver no longer loads. Nobody
reviews what is published under the topic.

To add a solver of your own, see [writing a solver](../docs/writing-a-solver.md).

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
invented. The roster benchmark downloads its instances from
[schedulingbenchmarks.org](https://schedulingbenchmarks.org) and does not
redistribute them. The routing benchmark downloads its instances from the PyVRP
project on GitHub. The other examples are invented.
