# Solver platform progress

Last updated 2026-12-30.

## Done

- [x] Contracts, manifest and lifecycle, with a third-party solver loaded from a
  folder in the tests
- [x] One model layer over HiGHS, CP-SAT, SCIP and Z3. When the first engine finds a
  problem impossible, a second one that is installed is asked as well.
- [x] Shared skills: typed tables, forecasting, bootstrap intervals, invoice text
- [x] `document-audit`, `inventory-optimizer`, `workforce-scheduler`,
  `vehicle-router`, `project-planner`, `timetable-planner`, `data-quality`,
  `energy-saver`, `site-planner`, `incident-finder`, `experiment-analyst`,
  `spending-review`, `cloud-costs` and `code-repair`, each with an example, an
  independent checker and a benchmark
- [x] `literature-finder` and `mycel literature`, which search Europe PMC and read
  effects out of abstracts. It has an example and a checker, and no benchmark.
- [x] From an incident to a fix: `incident-finder` names the line of code in the stack
  traces, and `code-repair` finds or tests a change. A person decides whether to use it.
- [x] Text recognition for scanned invoices, with Tesseract
- [x] `traffic-planner`, which finds the roads that cost drivers the most time and
  chooses works within a budget, with an example, a checker and a benchmark
- [x] `distribution-planner`, `architecture-review` and `agent-review`, each with an example,
  an independent checker and a benchmark
- [x] `mycel sensitivity`, `mycel lessons` and `mycel trial`
- [x] Hours of each person and the share of possible hours used in `workforce-scheduler`
- [x] Solvers that require other solvers. `mycel install` fetches them, asks about each, and
  takes them away again when the solver itself is not kept.
- [x] An agent that makes the same call three times with the same outcome is told so, and
  its task ends when it tries once more
- [x] Engines that a solver of your own can name: discrete-event simulation (SimPy),
  traffic (SUMO), maps (GeoPandas, OSMnx, Rasterio), large tables (DuckDB, Polars),
  machine learning (scikit-learn, PyTorch), forecasting (StatsForecast), graphs
  (NetworkX), symbolic mathematics (SymPy) and Pyomo. No included solver uses them. Each
  has answered a small question with a known answer on Linux, in
  `python/tests/test_engines.py`.
- [x] `theorem-prover`, which proves statements in Lean 4 or checks proofs, with an example,
  a separate check and a benchmark
- [x] Models on Azure and Amazon Bedrock, tested against a stand-in for each service. No
  call was made to the real ones, since there was no account to make it with.
- [x] Buttons on the Solve page that move each limit of a solve, show what past solves
  teach, and review the agents' own tool calls
- [x] `hypothesis-finder`, which proposes relationships in a table and tests them on rows it
  held back, with an example, a checker and a benchmark
- [x] Twenty-eight shared skills with a test for each, found by name, and skills that come with
  a published solver
- [x] Forecasts of energy use, a simulation of traffic vehicle by vehicle, the cost of project
  delays, the slowest steps in traces, and topics that no paper covers
- [x] A box on the Solve page that finds the solver for a problem in plain words, and a report
  of each answer as one page
- [x] First drafts of new solvers, written by a model for a person to read
- [x] Programs in Rust and other languages, called from a solver
- [x] Tasks that wait for the results of others, and a new plan for a task that failed
- [x] Going on with an objective after a restart, tried in a browser with a real model
- [x] Limits in dollars, and a second model that judges the work of the first
- [x] Credits and licences of all libraries, written by `scripts/credits.py`
- [x] Agents and tools as packages, installed, signed and reviewed like solvers, and tried in a
  browser with a real model and an invented service
- [x] Limits on memory and time that each solver declares and the server enforces
- [x] A time limit for an objective, beside those on tokens and dollars
- [x] Benchmark results that come with a solver, shown before you use it
- [x] `mycel solve auto` joins two solvers when the right one lacks a file the other makes
- [x] The ways each solver tries, and what it tries for and may give up, in its manifest,
  in `mycel inspect` and on the Solve page
- [x] `mycel new`, which starts a solver from a small one that works
- [x] A monthly budget in `inventory-optimizer`
- [x] Processors that move from a finished solve to one that is still running
- [x] An example notebook, `python/examples/first-solve.ipynb`, which a test runs
- [x] A second model to fall back on, a cheaper model for simple steps, prompt caching,
  and hiding of email addresses, phone, card and social security numbers before text
  goes to a model provider
- [x] Signed webhooks when a solve or an objective ends, or when a person is needed
- [x] A Docker setup for running the server at home. Started on Docker 28 in WSL 2: 20 solvers
  solved their examples, an agent used its terminal and browser with a real model, and the
  data was still there after the container was replaced. It showed three faults, now fixed. A
  newer HiGHS printed into answers, `traffic-planner` stopped a little early, and the web app
  had no page to sign in on.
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
- [x] Three jobs with a real model for the newest solvers: a rise in a bill, a search of
  the literature, and a fault in a small service. The agents passed on what
  `cloud-costs` and `literature-finder` found, with their doubts. The fault was given
  twice. Both times the agent wrote the right fix itself. In one it turned down
  the edit that `code-repair` proposed, which passed the tests and hid the fault, and in
  the other it did not use the solver.
- [x] `mycel check` holds an answer from another AI to the checks of six solvers. Claude
  Haiku 5.5 was asked for each example once or more. Its project plan, choice of sites and invoice review
  passed, its roster and timetable did not, and it declined to plan the routes.
- [x] A CI workflow for Rust, Python and the web app
- [x] Solvers for prices, cash, purchasing, demand, processes and machine failures: `pricing-optimizer`,
  `business-simulator`, `procurement-optimizer`, `demand-forecaster`, `process-miner` and
  `failure-predictor`
- [x] Solvers for engineering and research: `design-optimizer`, `material-selector`,
  `thermal-optimizer`, `physics-simulator`, `digital-twin`, `experiment-designer`,
  `effect-finder` and `research-reproducer`
- [x] Solvers for the environment: `water-optimizer`, `waste-reduction`, `renewable-planner`,
  `carbon-optimizer`, `urban-heat-analyzer` and `flood-simulator`
- [x] Solvers for software and AI: `llm-optimizer`, `gpu-planner`, `database-optimizer`,
  `migration-planner`, `architecture-simulator` and `agent-debugger`
- [x] Solvers for public services: `food-rescue`, `disaster-logistics`, `accessibility-auditor`,
  `public-transit`, `housing-planner`, `education-planner` and `poverty-intervention`
- [x] Discover, where a model writes a solver for a question none of the others answers, with
  a checker, tests and an example. It is kept only when it passes and a person has read it.
- [x] Dropping your files on the Solve page shows which solvers can read them
- [x] What if: sliders and hundreds of variations of a solved problem, the best trade-offs
  between two goals, and which figure in your files matters most
- [x] Methods that a model invents and improves, scored on problems it has not seen
- [x] `mycel prove`, which spoils a solver's answers and files and counts what its checker notices
- [x] Watches, which solve a plan again on a schedule, a webhook or an event, or when an agent
  asks, and wait for a person before anything outside changes
- [x] Challenges, where solvers compete on problems drawn after they were handed in, with names
  replaced if you want to publish the data
- [x] A solve as a Jupyter notebook

## Known weaknesses

- On small cases a language model alone does as well as most of the solvers. What
  they add there is speed, no cost per run, and an answer that was checked.
- Stock levels are set from one year of sales. In 2 of 30 invented cases
  the levels met only 92% and 94% of later demand, where 95% was asked for.
- The inventory solver met 82.5% of demand in the Christmas quarter of 2011 while
  it gave every product the same season. Since the forecast also looks at each
  product's own weeks of a year before, it meets 94.7% there, just below the target
  of 95%. That quarter showed the mistake, so it is no longer a blind test.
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
- `cloud-costs` was measured on invented bills only. On the one public sample bill it ran on,
  nobody knows which rises were real problems.
- The search in `code-repair` makes one small edit at a time and fixed 20 of 30 faults
  in small programs written for the test. Claude Haiku 5.5 fixed 28 of them. The solver
  is of most use for testing a change that somebody else wrote. Neither was tried on a
  large project. It reads Python only.
- `incident-finder` names the faulty service first in 11 of 60 faults in the code,
  fewer than looking for the highest peak does. Traces with a status for each call
  help, but no public failures were left to measure that on fairly.
- `literature-finder` reads abstracts, mostly in medicine and the life sciences. About a
  fifth of the intervals in them could not be read for certain, and are listed. A gap it
  shows is a combination of words that no abstract in the file has.
- `hypothesis-finder` looks at two columns at a time. A relationship that needs three, or
  that two others explain, is missed or misread.
- `spending-review` finds what its rules describe. How many of its questions a
  reviewer would find useful has not been measured.
- `site-planner` gives every site room for everybody.
- `traffic-planner` assumes one hour in which every driver knows the fastest way. Its
  simulation has queues, but no traffic lights, queues that spill back, or drivers who stay
  at home. It was measured
  against published solutions of the same model, and never against counted traffic.
- `theorem-prover` has only Lean's own library. Statements that need Mathlib cannot be
  written for it, and it was not measured on a public collection of problems.
- Solvers that a model wrote were tried on four questions, with Claude Haiku 5.5: crops for five
  years, surplus food, language models for tasks, and GPU servers. All four passed their tests in
  the end. The crops one needed three attempts, after faults in Mycel were mended. For the language
  models, trying all 65,536 choices gave the same answer. The example of two others was so easy
  that the simple way did as well.
- `carbon-optimizer`, `urban-heat-analyzer`, `poverty-intervention`, `education-planner` and
  `housing-planner` were measured on published puzzles with the same mathematics. How well a measure cools a
  real city, or a programme works in a real place, comes from the figures in your files.
- `food-rescue` can end up to 2.4% below the best round when a van makes many stops.
- `poverty-intervention` takes up to 2,000 combinations of programme and place, because its
  checker draws figures for every one of them.
- A model's checker can still misread the question in the same way as the solver.
- `mycel prove` finds that most included checkers let some spoiled numbers pass, mostly in
  figures shown beside the answer, such as map positions and forecasts.
- A new plan for a failed task costs more than getting it right at first. In the one real run
  where it was needed, the objective cost 13 cents, and 7 cents without it.
- `carbon-optimizer`, `urban-heat-analyzer`, `water-optimizer`, `food-rescue`, `disaster-logistics`,
  `housing-planner`, `education-planner` and `poverty-intervention` have no benchmark. Their answers
  pass their checks on invented examples, and nobody has compared them with a real case.
- `pricing-optimizer`, `procurement-optimizer`, `business-simulator`, `llm-optimizer`, `gpu-planner`,
  `migration-planner`, `architecture-simulator` and `agent-debugger` were measured on invented cases only.
- `pricing-optimizer` is misled where past prices were raised because demand was high.
- `effect-finder` cannot see a cause that nobody recorded. In invented cases with one left out,
  its range was right 7 times in 100.
- `flood-simulator` is for comparing measures. It was not compared with a measured flood.
- The list of reviewed solvers is empty, because nobody has published a solver on GitHub yet.
- The routing solver cannot prove that a plan is the best one, or that a stop it
  left out could not be served. Without a distances file it estimates roads from
  straight lines.

## Not built

- [ ] A first reviewed solver. It needs one that somebody has published, and a person to
  read it.
