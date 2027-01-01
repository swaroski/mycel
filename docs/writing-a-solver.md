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

`mycel new my-solver` writes a slightly larger one that works, with a table to read, a
separate checker and an example, for you to change.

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

## Say which results are problems

A solver that finds things wrong can list them under `detects`, by the name of an output table. Each
row becomes a problem that Mycel follows until it is gone:

```yaml
detects:
  missing:
    department: Finance
    kind: receipt_missing
    subject: "{payee}"
    text: "{payee}: no receipt for the payment of {amount} on {date}"
    certain: true
    amount: amount
    severity: { high: [amount >= 1000], low: [amount < 50] }
    entities: { payment: transaction, supplier: payee }
    fix: { any: "Ask {payee} for a copy of the invoice." }
```

- `kind` and `subject` say what the problem is. A later run that finds the same two has found the
  same problem, so leave out amounts and dates. Rows that share them are one problem.
- `only` picks the rows that count, `certain` the ones the files prove. The others are suspected.
- `opportunity: true` is for what could be better where nothing is wrong.
- `past: true` is for what happened once and stays in the files. A person closes those.
- `entities` names the supplier, product or machine, each with the column that holds it. Problems
  are grouped by these.

`relations` says what the input files tell about what belongs together. It fills the business map:

```yaml
relations:
  - { table: transactions, from: { payment: transaction_id }, is: PAID_TO, to: { supplier: payee } }
```

## Packs

A pack is what one department looks at. It is a YAML file with the solvers to ask, steps for looking
into each kind of problem, and the solver that compares ways out. The ones that come with Mycel are
in `python/src/mycel/packs`. It holds no code. To add one:

```bash
mycel install ./pack.yaml
mycel uninstall my-pack
```

The command refuses a pack that names a solver you do not have, or one that reports no problems, and
one whose name is taken. You can also put the file in a folder called `packs` inside a folder named
in `MYCEL_SOLVERS`.

## Files and folders

Set `folder: true` on a dataset that takes a folder of files. Put an example in
`example/problem.yaml`, and the Solve page offers to load it.

Name the tables in the solution that another solver could use under `outputs`,
with a description and their columns. A flow can then take them.

To let your solver check an answer from elsewhere, describe its table under `answer` in
`solver.yaml`. In the solver, set `answer` to the same columns with a function that reads
each, and write `outside`, which turns the rows into a candidate. `solvers/siting` is the
shortest example.

## Solvers and engines it needs

Name the engines you import under `compute`. The Solve page then says what is missing
when one is not installed. `mycel.compute.ENGINES` lists the ones Mycel knows.

`compute.execute` runs any other program, with a time limit and without your
environment. `compute.build` compiles one file of Rust. Name `rust` under `compute`
for that:

```python
program = compute.build(source, folder)
code, printed = compute.execute([program], folder, seconds, "1 2 3")
```

`code` is None when the program had to be stopped.

If your solver calls another one, say which versions suit and where to get it:

```yaml
requires:
  route-cleaner: { version: ">=1.2.0, <2.0.0", source: "github:owner/repo/route-cleaner@v1.2.0" }
```

`mycel install` then fetches that solver too, after it has asked, and `mycel uninstall`
keeps it for as long as yours is there.

## Preferences and strategies

`constraints` are limits that no answer may break. Name what your solver tries for and may
give up under `preferences`, and say what decides between them. `strategies` lists the ways
it tries, by the names your candidates have, with the baseline first. `mycel inspect` and
the Solve page show both.

`area` in the manifest is the heading under which `mycel list` and the Solve page show your
solver, such as `Money` or `Environment`. Without one it is listed under `Other`.

## Limits and a benchmark

`resources` in the manifest is the most your solver gets on a server: `memory_mb`,
`seconds` and `processors`. A run that needs more memory or time is stopped. Leave out
`processors` if it can use them all.

With a `bench.py`, `mycel benchmark <name> --out benchmark.json` measures it. Publish that
file in the solver's folder, and `mycel inspect` and the Solve page show what it came to.

## Skills

`mycel skills` lists the functions that solvers share, such as `tables.read`,
`forecasting.hourly` and `graphs.shortest`. Import them from `mycel.skills`, or load one
by name, and list the ones you use under `skills`:

```python
from mycel.skills import load

rank = load("retrieval.rank")
```

`formulas.read(text, names)` turns a formula from a user's file into something you can
calculate with, and refuses anything that is not arithmetic. Never use `eval` for that.

To offer skills of your own, put them in `skills.py` in the solver's folder and name
them after it:

```python
from mycel.skills import skill

@skill("route-cleaner.distance", "1.0.0")
def distance(a, b):
    """What it does, in one sentence."""
```

A solver that requires yours can then use `load("route-cleaner.distance")`.

## Publishing an agent or a tool

Both are a folder with a `package.yaml` and no code. `mycel install`, `sign` and
`review` treat them like solvers.

An agent is a brief that people can give an objective to:

```yaml
kind: agent
name: stock-keeper
version: 1.0.0
mycel: ">=0.1.0"
summary: Looks after stock levels.
brief: |
  Read the stock list first, and say which products have no sales history.
tools: [tool.shell_exec, solver.run]
requires:
  route-cleaner: {version: ">=1.0.0", source: "github:you/route-cleaner"}
```

`tools` is the most it gets. The person can leave out more of them, and every call still
goes through the grant, the policy and approval. Left out, it gets the tools the
server has. `requires` installs the solvers it needs.

A tool is the address of a service, either an MCP server or an API with an OpenAPI
document:

```yaml
kind: tool
name: tide-tables
version: 1.0.0
mycel: ">=0.1.0"
summary: The tides of a harbour.
service: mcp
url: https://tides.example.com/mcp
tools: [tides_today]
```

Installing it calls nothing. It appears under Connections, where a person connects it.
`tools` names the ones to keep. The server reads new packages when it starts.

## Starting from the plan in force

Give a solver an optional table called `current` when a new plan should change little of the old
one. Its columns are those of `answer`. A watched plan is then handed to it when news arrives.
`workforce-scheduler` first finds the fewest changes that make a valid roster, and then the best
roster with that many.

## Testing it

```bash
mycel prove path/to/your-solver
```

This solves the example twice, compares it with the simple way, changes the files and the limits,
and spoils up to 60 answers. It fails when a changed file makes the solver crash, when a looser
limit makes the answer worse, or when the checker notices fewer than four in five spoiled answers.

## Before you share one

- Add a `bench.py` with `ABOUT`, `cases(quick)`, `run(case)` and
  `summary(rows)`, and compare with a method people already use. Report the
  cases it loses. `mycel.bench` has `fetched` for public files and `solve_rows` for rows of your own.
- Test the checker by breaking a correct solution in each way it should catch.
- Fill in `limitations` with what the solver ignores. Agents read them.
- Pass `problem.seed` to anything random.

## In the web app

`Write a solver` on the Solve page opens the same solver as a form: its tables and
limits as fields, `solver.py` and `check.py` as code, and an example to run it on.
It starts from one that works, or from a draft that the server's language model
writes from your description. Saving loads the solver once in the server's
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
