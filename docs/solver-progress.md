# Solver platform progress

Last updated 2026-12-28.

## Done

- [x] Contracts, manifest and lifecycle, with a third-party solver loaded from a
  folder in the tests
- [x] One model layer over HiGHS and CP-SAT
- [x] Shared skills: typed tables, forecasting, bootstrap intervals, invoice text
- [x] `document-audit`, `inventory-optimizer` and `workforce-scheduler`, each
  with an example, an independent checker and a benchmark
- [x] Saved runs, `verify` and `replay`
- [x] The `mycel` command: list, search, inspect, skills, solve, verify, replay,
  benchmark
- [x] Server access: the agents' `solve` tool, `/api/solves` and MCP tools
- [x] A CI workflow for Rust, Python and the web app. It has not run on GitHub
  yet.

## Known weaknesses

- The inventory solver missed its 95% target in the Christmas quarter of 2011,
  reaching 82.5%. The textbook method reached 83.8% at a slightly lower cost.
- Inventory costs, stock and lead times in the example are invented, so its cost
  comparison shows how the method behaves on made-up prices.
- On the larger roster instances the solver ends up to 17% above the best
  published value within 50 seconds, and the figure changes from run to run.
- The audit ledgers are generated. Precision on real bookkeeping is unknown.
- When a payment could settle two invoices together, and a later payment names
  one of them, the audit follows the reference and reports the first payment as
  having no invoice. It does not suggest that the second one is the duplicate.

## Not built

- [ ] A page for solvers in the web workspace. Results are available over HTTP.
- [ ] Installing solvers from a registry, and signing them
- [ ] The other seven solvers from the original plan
- [ ] School timetables and equipment in the scheduler
- [ ] Text recognition for scanned documents
- [ ] Solving on an agent's own runner machine
- [ ] An experiment comparing one agent with several, and solvers with a language
  model working alone
- [ ] Engines beyond HiGHS and CP-SAT
