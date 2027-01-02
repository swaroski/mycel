# mycel solvers

Solvers for problems that have a checkable answer. Each one computes a
solution with an ordinary algorithm, then a separate piece of code reads your
input files again and decides whether the solution holds. No language model is
involved, so a run costs no tokens.

Sixty-three are included:

| solver | what it does | method |
|---|---|---|
| `document-audit` | matches invoices to payments, contracts, receipts and the documents behind them, and quotes the file, line and value behind every finding | rule-based matching in exact decimal arithmetic |
| `cloud-costs` | finds which services in a cloud bill began to cost more, since when, and in which resource | each day against the same weekdays before it |
| `metric-watch` | finds which daily figures changed suddenly, since when, and which limits are broken or will be | means of several days against four weeks, with weekdays, trend and noise taken into account |
| `tax-records` | finds payments without a receipt, wrong sales tax, and returns that differ from the books | the pairing of receipts and payments that leaves the fewest without one |
| `contract-calendar` | works out the last day to give notice, and finds contracts that end, are paid after their end or cover the same thing twice | the running term of each contract, counted in months from the end of the first |
| `customer-watch` | finds customers who went quiet or buy much less, and shows how the same method did a few months ago | each silence against the rhythm of that customer and all pauses of customers who came back |
| `hours-review` | finds short rest, long days and weeks, clashes and steady overtime in timesheets | every shift against the ones around it, in minutes |
| `skills-planner` | finds missing skills, skills that hang on one person and certificates that run out, and picks the training that closes the most gaps for the least money | chains of swaps between people, cheapest training first, confirmed by integer programming |
| `hiring-planner` | works out how many posts to open for each role and by when, next to having the work covered by others | dynamic programming month by month, confirmed by integer programming |
| `profit-finder` | works out what each product and customer leaves, and finds what is sold at a loss and why | exact sums of every line with discounts, returns and handling, and the binomial tail for return rates |
| `campaign-budget` | finds ads that lose money and divides the budget anew, with a range for the gain | curves of falling returns, and the same return on the last unit everywhere |
| `spending-review` | goes through contracts and projects for overruns, delays, split purchases, repeats and single bids, and words each as a question | rules in exact decimal arithmetic |
| `energy-saver` | finds hours of unusual use in meter readings, forecasts the days ahead, compares tariffs and picks savings measures within a budget | least squares, and trying every combination |
| `pricing-optimizer` | learns from past prices and sales how buyers react to the price of each item, then picks the prices within your limits that earn the most, and leaves an item alone when its history shows no clear effect | regression on past prices, and every price step within those seen |
| `business-simulator` | simulates the cash of a business month by month from its income, costs, late payments and how unsure they are, gives the chance of running out, and finds the changes that lower it the most | 10,000 simulated runs of the months ahead for every set of changes |
| `inventory-optimizer` | sets a reorder point and an order-up-to level per product for a target service level | forecasting, simulation and integer programming |
| `workforce-scheduler` | builds rosters within working-time rules, or says which rule makes them impossible | integer programming (HiGHS, and OR-Tools CP-SAT if installed) |
| `timetable-planner` | builds a school's week for classes, teachers and rooms | constraint programming (OR-Tools CP-SAT) and simulated annealing |
| `project-planner` | schedules tasks around shared crews, a deadline and a budget, chooses between quotes, and simulates delays and what they cost | constraint programming (OR-Tools CP-SAT) |
| `demand-forecaster` | forecasts the sales of every item for the coming days, weeks or months with a range around each figure, using the method that did best on that item's past sales | seven forecasting methods, chosen per item by tests on its past |
| `procurement-optimizer` | splits a shopping list over suppliers at the least total cost, with quantity discounts, least orders, capacity, lead times, order costs and limits on how much may depend on one supplier | mixed-integer optimization (HiGHS) |
| `process-miner` | finds out from an event log how a process really runs, on which paths, where it loses time, which steps are done again and which cases break your rules | exact counts and times, rules, and an integer program for the map |
| `failure-predictor` | learns from the failures and replacements of machines how long their parts last, says at which age replacing them costs least, and ranks the machines by their chance of failing soon | Weibull fits that count the machines still running, and renewal costs |
| `vehicle-router` | plans which vehicle visits which stop, within capacities, delivery windows and shifts | genetic search (PyVRP) |
| `distribution-planner` | decides which warehouses to run and what each ships to whom, and shows what happens when one fails | mixed-integer optimization (HiGHS), with prices that prove the shipping is the cheapest |
| `site-planner` | chooses which sites to open so that people have the shortest way, within a budget or a number of sites | local search, a bound from Lagrangian relaxation, and integer programming (HiGHS) |
| `traffic-planner` | finds the roads that cost drivers the most time, and chooses which works to pay for | user equilibrium (conjugate Frank-Wolfe), solved again for every set of works tried, and a simulation of every vehicle if you ask for it |
| `public-transit` | decides how often each bus line runs with the buses there are, so that passengers spend least time riding, waiting and changing, and shows how full the buses get | frequencies changed one or two lines at a time, and an integer program for the bound |
| `incident-finder` | ranks the services of a software system by how much their measurements, logs and traces changed when an incident began, and names the slowest steps | robust statistics, and the list of who calls whom |
| `code-repair` | finds a small edit that makes a Python project's failing tests pass, or tests a change you wrote | lines ranked by which tests use them, and a run of the tests for every edit |
| `architecture-review` | finds circular dependencies in a program and the fewest places to change to break them | mixed-integer optimization (HiGHS), with circles that prove the number |
| `architecture-simulator` | predicts how fast an architecture of services answers under load, which service gives out first when traffic grows, and how few replicas keep the answer time within a limit | queueing formulas, an integer program or search, and a simulation of single requests |
| `database-optimizer` | chooses which database indexes to create so that your queries read least, within a limit on their size and with the cost of keeping them up to date counted in | a cost model for the indexes and an integer program, tried out in SQLite |
| `migration-planner` | plans in which waves to move systems to a new platform, so that old and new have to run side by side for the least time, and says how to go back after each wave | integer programming (HiGHS) and simulated annealing |
| `agent-review` | finds where runs of AI agents went wrong, from their tool calls | rules, and Fisher's exact test |
| `agent-debugger` | compares a failed run of an AI agent with good runs of the same task, finds the step where it left their path, and ranks the likely causes with the evidence for each | least-cost matching of the failed run with each good one |
| `llm-optimizer` | decides which language model to use for each kind of task, so that the bill is lowest while the measured quality is shown to stay above a floor | an exact integer program over models and pairs, with a statistical test of every quality floor |
| `gpu-planner` | plans which GPU server runs which job and when, so that every deadline is met for the least rent | integer programming, a seeded search for larger cases, and a lower bound |
| `data-quality` | finds spoiled cells, gaps, duplicates and drift in a CSV file, and proposes repairs that can be undone | rules learned from the table |
| `experiment-analyst` | compares the groups of an experiment, corrects for the number of comparisons and pools the result with earlier studies | Welch intervals, permutation tests, Holm's correction and random-effects pooling |
| `hypothesis-finder` | proposes relationships between the columns of a table, and tests each on rows it held back | rank correlation and differences between groups, permutation tests and Holm's correction |
| `effect-finder` | says how much a programme, a change or a treatment moved an outcome when nobody drew lots, and how easily something hidden could explain it | weights that make the groups alike in everything recorded, or change against change |
| `research-reproducer` | computes the numbers claimed in a paper again from its data, or tests whether they fit each other, and says which match, which do not and which cannot be checked | every claim computed again, known variants, and tests of which means and deviations are possible |
| `literature-finder` | lists the effects that published abstracts report, each with its interval, sentence and DOI, and which of your topics no paper covers | text patterns, and a check that every number is in its sentence |
| `theorem-prover` | proves statements written in Lean 4, or checks a proof you wrote | Lean's automatic methods and induction, and its kernel for the check |
| `design-optimizer` | finds the best values for the parameters of a design from formulas for its goals and limits, or the front of best compromises when goals conflict | global search with polishing, or every combination where there are few |
| `material-selector` | chooses a material from a table of properties, by limits it must keep and goals with weights, and says how far the weights can move before another material wins | limits, a weighted index, and the front of the best trade-offs |
| `thermal-optimizer` | works out how hot each part of a device gets, steady or over time, and finds the cheapest changes that keep every part below its limit | a network of heat flows, steady or over time, and changes tried in order of cost |
| `physics-simulator` | follows a system through time from a table of equations for how fast each quantity changes, and says how accurate the result is and whether what should be conserved is conserved | two numerical methods held against each other |
| `digital-twin` | fits a model of a machine, a building or a process to its sensor readings, says what comes next, and notices when the real thing no longer behaves like the model | least squares through the rate equations, with ranges and a test for drift |
| `experiment-designer` | plans which runs of an experiment to do and in which order, says how likely an effect that matters is to be found, and which effects the runs cannot tell apart | factorial and Plackett-Burman designs, D-optimal exchange and exact power |
| `water-optimizer` | decides who gets how much water from which source in every period, so that short water brings the most value or leaves the least shortage | linear programming over sources, users and periods |
| `waste-reduction` | says how much to order each week so that less is thrown away without running short, and which measures against waste are worth their cost | order levels tried on the weeks in the file, and every set of measures |
| `renewable-planner` | finds how much solar, wind and battery a site should buy for the least cost over their lifetime, from its demand and the weather of every hour | linear programming over every hour of a year |
| `carbon-optimizer` | chooses which measures to take in which year to reach an emissions target at the least cost, and shows what each tonne costs | mixed-integer optimization (HiGHS) |
| `urban-heat-analyzer` | chooses cooling measures for each district within a budget, so that the people most at risk from heat gain most | integer programming (HiGHS) |
| `flood-simulator` | follows a rainstorm through catchments, channels and basins, says where the water overflows, and finds the cheapest measures that prevent it | curve numbers, Muskingum-Cunge routing, and every set of measures |
| `food-rescue` | decides which donated food goes to which charity, with which van and at what time, so that little spoils and the shares are fair | linear programming over possible rounds, made as they are needed, and local search |
| `disaster-logistics` | sends scarce supplies from depots to the places in need over the roads that are still open, the most urgent first and with a least share for everybody | linear programming over roads and periods, in order of urgency |
| `accessibility-auditor` | finds the accessibility faults that can be read from the HTML and CSS of a website, with the line of each, and names the criteria of WCAG 2.2 that a person still has to judge | rules on the HTML and CSS, after WCAG 2.2 |
| `housing-planner` | matches households to homes by size, needs, area and rent so that the most need is met, and says for each household left out what stood in the way | matching by points that lets households move to another home that fits |
| `education-planner` | plans what to study on which day before an exam, with each topic after the ones it builds on and reviewed at set gaps, so that the most value is covered in the time there is | an exchange of topics, and an integer program over the days |
| `poverty-intervention` | chooses which programmes to run in which places within a budget so that the poorest gain most, and says how likely the choice is right given how uncertain the evidence is | an integer program, solved again for 40 draws of the uncertain effects |

## Try it

You need Python 3.10 or later.

```bash
pip install "mycel[all] @ git+https://github.com/swaroski/mycel#subdirectory=python"
mycel solve document-audit --example
```

`--example` works with every solver in the table above. In a copy of the repository, install
with `pip install -e '.[all]'` in the `python` folder instead.

Without `[all]`, the install is enough for `document-audit`, `data-quality`,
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

This compares your words with what each solver says about itself. No model is used.
`mycel solve auto` goes one step further and solves the problem with the best match. If that
solver needs a table that another one can make from your files, it runs both.

`mycel install` with the name of one you have says so, and with any other name tells you
what does the same or how to look on GitHub.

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

## Checking an answer from elsewhere

`mycel check` holds an answer from another AI, a colleague or a spreadsheet to the rules a
solver's own answer has to pass:

```
$ mycel check project-planner reply.md --config problem.yaml
```

The file can be a CSV, cells copied from a spreadsheet, or a whole chat reply with Markdown
tables in it. `mycel inspect` shows the columns it needs. The solver also looks for an answer of
its own, and says if that one is better. The command exits 0 only when the answer passes.

`document-audit`, `project-planner`, `site-planner`, `timetable-planner`, `vehicle-router` and
`workforce-scheduler` can do this. An invoice review is compared with the findings of
`document-audit`, so it cannot show a mistake that `document-audit` misses too. The other five
are judged by their checkers from your files. In a problem file or in Python, the text goes in
`answer`.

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

## What if

```
$ mycel whatif site-planner --config problem.yaml --change "sites.cost * 1.1" --change "budget * 0.9"
$ mycel whatif site-planner --config problem.yaml --change "sites.cost ~ 20%" --runs 40
$ mycel whatif site-planner --config problem.yaml --facts      # lists what can be changed
```

A change multiplies a column or a limit (`*`), moves each value at random (`~`), sets it (`=`),
or takes rows away (`staff without name = Hugo Berg`). For each one you see the best answer then,
and whether the plan you have still keeps every limit.

## Testing a solver, and letting solvers compete

```
$ mycel prove ./my-solver
$ mycel challenge new clinics --judge site-planner --goal average_distance --config problem.yaml
$ mycel challenge enter clinics --solver ./my-solver
$ mycel challenge board clinics
```

`prove` solves the example twice, loosens and tightens its limits, changes its files, and spoils
answers to see whether the checker notices. A challenge draws changed versions of a problem and
keeps them in its folder. Every entry solves them, and the judge checks each answer and compares
it with its own. The board shows how far behind each entry is, how many problems it passed, its
seconds, and whether a second run gave the same answers.

An entry runs with your permissions and could read the folder. Enter only solvers you trust.

## Sharing a run

`mycel notebook mycel-runs/<run> --out run.ipynb` writes a Jupyter notebook that holds the files
of the run, solves it again and checks it.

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
which allows academic research only. The monthly series are those of the M3 competition from the
[Monash archive](https://zenodo.org/records/4656298), the repairs are a
[public log](https://zenodo.org/records/3928487) (CC BY 4.0), the flights are
[nycflights13](https://pypi.org/project/nycflights13/) (CC0), the hourly use of homes and factories is from
[Open Power System Data](https://data.open-power-system-data.org/household_data/), the weekly sales are from the
[UCI repository](https://archive.ics.uci.edu/dataset/396), the job training trial is from
[Rajeev Dehejia](https://users.nber.org/~rdehejia/nswdata2.html), the fans and valve seats are
from [Rdatasets](https://github.com/vincentarelbundock/Rdatasets), the pages with verdicts from the
[ACT Rules](https://github.com/act-rules/act-rules.github.io) of the W3C, and Mandl's bus network from
[TransitNetworkDesign](https://github.com/RenatoArbex/TransitNetworkDesign), which asks for academic use only. The river flows are from the
[US Geological Survey](https://waterdata.usgs.gov/monitoring-location/08313000/), the patterns of who fits where from the
[SuiteSparse Matrix Collection](https://sparse.tamu.edu) (CC BY 4.0), the hard knapsacks from
[Jooken, Leyman and De Causmaecker](https://github.com/JorikJooken/knapsackProblemInstances), the small ones from
[John Burkardt](https://people.math.sc.edu/Burkardt/datasets/knapsack_01/knapsack_01.html), and the orienteering
problems from [KU Leuven](https://www.mech.kuleuven.be/en/cib/op). All of them are downloaded when a benchmark runs. The other examples are
invented.
