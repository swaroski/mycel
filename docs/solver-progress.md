# Solver platform progress

Last updated 2026-12-29.

## Done

- [x] Contracts, manifest and lifecycle, with a third-party solver loaded from a
  folder in the tests
- [x] One model layer over HiGHS and CP-SAT
- [x] Shared skills: typed tables, forecasting, bootstrap intervals, invoice text
- [x] `document-audit`, `inventory-optimizer`, `workforce-scheduler` and
  `vehicle-router`, each with an example, an independent checker and a benchmark
- [x] Saved runs, `verify` and `replay`
- [x] The `mycel` command: list, search, inspect, skills, solve, verify, replay,
  benchmark
- [x] Server access: the agents' `solve` tool, `/api/solves` and MCP tools
- [x] The Solve page: choose a solver, load its example or your own files, follow
  the run, read the answer, compare two runs, check or solve again, save, delete
- [x] Installing solvers from GitHub, pinned to a commit and a hash
- [x] A trial with a real model, Claude Haiku 5.5. Seven agent jobs on the four
  examples each picked the right solver. Six finished, and passed on the
  solver's own doubts. In the seventh the agent listed 5 of 10 products, and
  the reviewing agent rejected it.
- [x] A CI workflow for Rust, Python and the web app. It has not run on GitHub
  yet.

## Known weaknesses

- The inventory solver missed its 95% target in the Christmas quarter of 2011,
  reaching 82.5%. The textbook method reached 83.8% at a slightly lower cost.
- Inventory costs, stock and lead times in the example are invented, so its cost
  comparison shows how the method behaves on made-up prices.
- On the larger roster instances the solver ends up to 17% above the best
  published value within 50 seconds, and the figure changes from run to run.
- On ledgers of 80 invoices Claude Haiku 5.5 alone did as well as `document-audit`,
  so the solver adds speed and quoted evidence there. At 400 the model gave no
  answer within 64,000 tokens. The
  [benchmark results](../python/benchmarks/README.md) have both.
- The audit ledgers are generated. Precision on real bookkeeping is unknown.
- When a payment names no invoice, or its payee is hidden behind a payment
  processor, the audit matches it by its sum and asks a person to confirm.
- The routing solver cannot prove that a plan is the best one, or that a stop it
  left out could not be served. Without a distances file it estimates roads from
  straight lines.

## Not built

- [ ] Signed solvers, and a reviewed list of them
- [ ] A visual editor for building solvers
- [ ] The other six solvers from the original plan
- [ ] School timetables and equipment in the scheduler
- [ ] Text recognition for scanned documents
- [ ] Solving on an agent's own runner machine
- [ ] An experiment comparing one agent with several
- [ ] A comparison with a language model alone for the other three solvers
- [ ] Engines beyond HiGHS, CP-SAT and PyVRP
