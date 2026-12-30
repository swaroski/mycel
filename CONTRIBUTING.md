# Contributing

Bug reports, solvers, skills and corrections to the documents are welcome. For a
security problem, please report it privately through the Security tab of the
repository. If it has no button for that, open an issue that asks for a private
contact and leaves the details out.

## Setting up

You need Rust 1.89, Node 22, Python 3.10 or later and, on Linux, `bubblewrap`.

```
$ cargo test --workspace
$ cd python && python3 -m venv .venv && . .venv/bin/activate && pip install -e '.[dev]' && pytest
$ cd web && npm install && npm run check && npm run lint && npm run build
```

The tests of the server with the solvers need a Python that has them:

```
$ MYCEL_TEST_PYTHON=$PWD/python/.venv/bin/python cargo test -p mycel-server --test solvers -- --ignored
```

None of the tests needs a language model or an API key.

## Where things are

`crates/` holds everything that decides who may do what, and the server.
`python/` holds the solvers. `web/` is the workspace. [ARCHITECTURE.md](ARCHITECTURE.md)
and [docs/solver-platform.md](docs/solver-platform.md) explain why.

## Adding a solver

A solver does not have to be in this repository. You can
[write one](docs/writing-a-solver.md) and publish it from your own, and
`mycel install` will find it.

One that comes with mycel needs more:

- a checker that reads the input files again and shares no code with the solver
- tests that change a correct answer in each way the checker should catch
- an example that runs in a few seconds, with data that may be published
- a benchmark against a method people already use, with the cases it loses
- its limits, written down under `limitations`

## Reviewing a solver

`mycel review github:owner/repo --to folder` downloads a solver without running it and
prints the entry for `python/src/mycel/reviewed.json`. Read the code, fill in what you
looked at, and propose the entry as a pull request.

## Changing the server

- Every call to a connected system goes through grant, policy, approval and audit.
- No model can create, change or approve a rule.
- What a person approves is exactly what runs.
- A write that times out is unknown, and is never tried again by itself.
- Secrets stay out of model input, logs, errors and the API.

## Dependencies

Say in the pull request why a new one is needed, then run
`python3 scripts/credits.py`, which brings the list of licences up to date. By
contributing you agree that your work is published under the
[Apache License 2.0](LICENSE).
