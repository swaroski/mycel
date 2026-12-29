# Writing a solver

A solver is a folder with a `solver.yaml` and a Python class. This one is
complete. It picks the smallest number at or above a limit, and it is the one
`python/tests/test_core.py` runs.

`tiny/solver.yaml`:

```yaml
name: tiny
version: 0.1.0
mycel: ">=0.1.0"
summary: Picks a number.
entry: solver:Tiny
problem_types: [toy]
objective: The smallest number at or above the limit
datasets: {}
constraints: { at_least: The limit. }
verification: [The number is at or above the limit]
metrics: [number]
agent_brief: Only for tests.
limitations: [Nothing useful]
```

`tiny/solver.py`:

```python
from mycel import Candidate, Check, Solver

class Tiny(Solver):
    def prepare(self, problem, params):
        return problem.limit("at_least").value
    def baseline(self, data):
        return Candidate(name="hundred", solution={"number": 100}, metrics={"number": 100})
    def propose(self, data, attempt, failed, seconds):
        # Starts too low and corrects itself from the check that failed.
        number = failed[0].solution["number"] + 1 if failed else data - 2
        return [Candidate(name=f"try {attempt}", solution={"number": number}, metrics={"number": number}, score=number)]
    def check(self, problem, params, solution):
        ok = solution["number"] >= problem.limit("at_least").value
        return [Check(name="limit", kind="constraint", passed=ok, detail=str(solution["number"]))]
    def describe(self, data, best, baseline):
        return f"{best.solution['number']}", []
```

Run it by path, or put its parent folder in `MYCEL_SOLVERS` so that
`mycel list` finds it by name:

```
$ mycel solve ./tiny --constraint 'at_least >= 7'
$ MYCEL_SOLVERS=$PWD mycel list
```

Loading a solver runs its code with your permissions. Only load ones you trust.

## What happens in a run

1. Mycel compares the problem with the manifest. An unknown constraint, an
   unknown dataset or a missing file ends the run as `needs_input`.
2. `prepare` reads and validates the files. Raise `NeedsInput` with questions
   that name the file and line, or `TooLarge` if the search could not finish.
3. `baseline` solves the problem the ordinary way, for comparison.
4. `propose` returns one or more candidates. Raise `Infeasible` with the
   reasons when no solution exists.
5. `check` judges each candidate. If none passes, `propose` is called again
   with the failed ones and their checks, up to `--max-iterations` times.
6. The passing candidate with the lowest `score` is returned, and `describe`
   writes the summary and the findings.

## Rules for `check`

`check` gets the problem, the parameters and the solution after a round trip
through JSON. Read the input files again in it and recompute every figure the
solution claims. Do not import the model or call its helpers: a mistake shared
by both would pass. The included solvers keep this code in `check.py`.

A check that could not run has `passed=None`, which never counts as a pass. Set
`required=False` for one that informs but should not decide.

## Files and folders

Set `folder: true` on a dataset that takes a folder of files. Put an example in
`example/problem.yaml`, and the Solve page offers to load it.

Name the tables in the solution that another solver could use under `outputs`,
with a description and their columns. A flow can then take them.

## Before you share one

- Add a `bench.py` with `ABOUT`, `cases(quick)`, `run(case)` and
  `summary(rows)`, and compare with a method people already use. Report the
  cases it loses.
- Test the checker by breaking a correct solution in each way it should catch.
- Fill in `limitations` with what the solver ignores. Agents read them.
- Pass `problem.seed` to anything random.

## In the web app

`Write a solver` on the Solve page opens the same solver as a form: its tables and
limits as fields, `solver.py` and `check.py` as code, and an example to run it on.
It starts from one that works. Saving loads the solver once in the server's
sandbox, and shows the line of a mistake. What you save is an ordinary solver
folder, in the folder next to the server's database whose name ends in
`-solves-flows`.

## Publishing

Push the solver to a public GitHub repository, with `solver.yaml` at the top or
in a folder of its own, and add the topic `mycel-solver`. Others can then find it
with `mycel search <words> --online` and add it with the command below. To get it on
the list of reviewed solvers, ask somebody to run `mycel review` on it.

```
$ mycel install github:owner/repo/folder@v1.0.0
```

Sign it before you publish, with an SSH key that your GitHub account lists:

```
$ mycel sign ./tiny --as your-github-name        # --key if it is not ~/.ssh/id_ed25519
```

This writes `solver.sig`, which covers the name, the version and every file. Sign
again after a change, because `install` refuses files that no longer match.

The install needs plain files of at most 50 MB in total, a name no built-in solver uses,
and a `mycel` version that the person already has.
