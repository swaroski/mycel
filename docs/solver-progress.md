# Solver platform progress

Last updated 2026-12-29.

## Done

- [x] Contracts, manifest and lifecycle, with a third-party solver loaded from a
  folder in the tests
- [x] One model layer over HiGHS and CP-SAT
- [x] Shared skills: typed tables, forecasting, bootstrap intervals, invoice text
- [x] `document-audit`, `inventory-optimizer`, `workforce-scheduler`,
  `vehicle-router`, `project-planner`, `timetable-planner`, `data-quality`,
  `energy-saver`, `site-planner`, `incident-finder`, `experiment-analyst` and
  `spending-review`, each with an example, an independent checker and a benchmark
- [x] Text recognition for scanned invoices, with Tesseract
- [x] Saved runs, `verify` and `replay`
- [x] The `mycel` command: list, search, inspect, skills, solve, verify, replay,
  benchmark
- [x] Server access: the agents' `solve` tool, `/api/solves` and MCP tools
- [x] The Solve page: choose a solver, load its example or your own files, follow
  the run, read the answer, compare two runs, check or solve again, save, delete
- [x] Flows that join solvers, with a visual builder on the Solve page
- [x] Writing a new solver in the web app: its tables and limits as fields, its code,
  and an example to try it on. The code only ever runs in the sandbox.
- [x] Installing solvers from GitHub, pinned to a commit and a hash, with a list of
  reviewed ones and `mycel review` to add to it
- [x] Signatures on published solvers, checked against the SSH keys GitHub lists
- [x] Solving on an agent's own runner machine
- [x] A trial with a real model, Claude Haiku 5.5. Seven agent jobs on the first
  four examples each picked the right solver. Six finished, and passed on the
  solver's own doubts. In the seventh the agent listed 5 of 10 products, and
  the reviewing agent rejected it.
- [x] The same trial with the other eight solvers. In the first round agents left
  out optional columns and turned limits around, because they were not told about
  either. With that fixed, seven of eight jobs finished with an answer that agrees
  with the solver's. The reviewing agent rejected the eighth, a correct one, and
  accepted it on a second try. One agent worked its incident out by hand and named
  the right service.
- [x] Three small cases of every other solver given to Claude Haiku 5.5 alone. It did as
  well as eight of the eleven solvers, and was never ahead where both kept the rules.
- [x] The same jobs given to one agent and to several. One agent was cheaper and faster
  on jobs of under half a minute, and splitting did not make the answers better.
- [x] A CI workflow for Rust, Python and the web app. It has not run on GitHub
  yet.

## Known weaknesses

- On small cases a language model alone does as well as most of the solvers. What
  they add there is speed, no cost per run, and an answer that was checked.
- Stock levels are set from one year of sales. In 2 of 30 invented cases
  the levels met only 92% and 94% of later demand, where 95% was asked for.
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
- Poor scans at 120 dpi are misread often: the invoice number was right on 17 of
  40 pages, and the total on 34. Findings that rest on a scan are never certain.
- The timetable solver ends above the best known penalty on 4 of 7 university
  instances after 45 seconds, at 258 in all against 184.
- `data-quality` was adjusted on the tables it is measured on. It takes the
  majority to be right, which failed for one in six repairs where websites
  disagree about flight times.
- `energy-saver` takes the savings of a measure as given, and waste that lasts
  for weeks starts to look normal to it.
- `incident-finder` names the faulty service first in 11 of 60 faults in the code,
  fewer than looking for the highest peak does. Traces with a status for each call
  help, but no public failures were left to measure that on fairly. It reads no
  cloud bills and changes no code.
- `experiment-analyst` covers the statistics. Searching the literature and
  proposing hypotheses are left to agents, and it checks neither.
- `spending-review` finds what its rules describe. How many of its questions a
  reviewer would find useful has not been measured.
- `site-planner` gives every site room for everybody.
- The list of reviewed solvers is empty.
- The routing solver cannot prove that a plan is the best one, or that a stop it
  left out could not be served. Without a distances file it estimates roads from
  straight lines.

## Not built

- [ ] Engines beyond HiGHS, CP-SAT and PyVRP
