# Finding and fixing business problems

Mycel checks the files of a business, keeps what it finds as problems, and follows each one until
newer files show that it is gone. This page says what works today, what is missing, and why it was
built this way. Last changed on 2027-01-01.

## How a problem moves

1. A solver reads files and finds something wrong, such as an invoice that was paid twice.
   Separate code checks the finding against the files.
2. The problem is kept with its rows, the money at stake, and the supplier, product or machine it
   concerns. The same problem found again is the same entry.
3. People or agents write down causes and plans. A person judges the causes, chooses a plan and
   approves it.
4. Somebody carries the plan out and says so. The problem is then being verified. It is not solved yet.
5. It is resolved when a later run of the same solver, with other files and the same settings, no
   longer finds it. Files that no longer mention it prove nothing. A person can also write down
   what they saw, and the record says that a person did.
6. If it is found again after that, it opens again.
7. Once it is resolved, a person can write down what it brought and how they measured it.

Agents and other AIs can add notes, causes and plans. They cannot judge, approve or close anything.

## What works and what does not

| Part | State | What there is | What is missing |
|---|---|---|---|
| Solvers | works | 63, each with its own checker and an example. Prices can be set for each group of customers | none that reads applications or rates people, on purpose |
| Finding problems | works | 20 solvers say which of their results are problems | needs files as Excel or CSV, or an agent that fetches them |
| Following problems | works | 16 states, proof, history, parts, merging, webhooks, API and MCP. A message goes out once when a date is three days away and once when it has passed | reminders go to one webhook, and not to the owner by mail |
| Root causes | partly | competing causes with what speaks for and against them, playbooks, agents that read the files | no automatic test of a cause against the data |
| Business map | works | things and connections read from the files, with file and line, and when each was last seen | names that differ in more than case and legal form stay two things |
| One cause, many departments | works | problems of two or more departments that meet in one thing are shown together and can be dealt with as one | the link is a shared record. It does not prove a shared cause |
| Department packs | works | finance, tax records, sales, people, contracts, supply chain, marketing, operations, technology. `mycel install ./pack.yaml` adds another | no place to share packs |
| First check | works | drop Excel or CSV files, match their columns, run the checks that fit. Decimal commas and dates such as 18.02.2026 are converted where a column leaves no doubt | no direct link to accounting or shop systems |
| Comparing plans | partly | cost, gain, days, risk and whether it can be undone, next to doing nothing. A plan can point to the solve behind it | no weighting of these by the user |
| What if | works | change facts and limits of any solve, or move them at random | works on one solve, and not on a whole case |
| Carrying out | works | an agent can carry out an approved plan, with mail, browser and connected services held by the rules. It notes what it did and what is left. A person can set the most money a plan may move. Changes made outside are listed, and an agent can put them back, with each step approved | what cannot be taken back, such as a sent mail, stays. Amounts are added up as plain numbers, whatever the currency |
| Impact | works | measured, no longer at stake and promised, kept apart, with a table by month to download | nothing sends the report by itself |
| Autonomy levels | works | five levels per department, from nothing to carrying out within the rules. Rules decide per action what is allowed, asked or refused | the level holds for problems, and not for other objectives |
| Companies and users | partly | one company per server. People join with a link that works once, and are readers, members, managers or admins. The history names who did what | everybody can read everything, and there is no way to set up a server for each new customer |
| Plans and billing | missing | nothing | all of it |

## Tests behind this page

| What | Result |
|---|---|
| A problem from finding to proof, over the API (`tests/solvers.rs`) | passes |
| Scenario A, finance (`demos/finance.py`) | passes |
| Scenarios B to F: supply chain, tax, marketing, workforce, and four departments with one supplier behind them (`demos/scenarios.py`) | pass |
| `metric-watch` on 400 planted changes | 397 found, 14 false. Comparing week with week finds 375, with 901 false |
| `tax-records` on 2,625 lost receipts | all named, no other |
| `contract-calendar` on 4,170 notice dates | all named with the right day |
| `customer-watch` on 2,277 customers who left | 2,068 found, 114 wrongly named. The rule of nothing for 90 days finds 1,973, with 210 wrongly named |
| `hours-review` on 2,000 planted faults | all found, no other |
| `skills-planner` on 150 teams | the best plan in all, confirmed by integer programming |
| `hiring-planner` on 60 companies | the cheapest plan in all, confirmed by integer programming. 14% less than hiring once hours are missing, where work grows |
| Links, roles and who did what (`tests/people.rs`, and in the browser) | a used, old or replaced link opens nothing, and a role that is too low is refused by the server |
| `profit-finder` on 360 products that lose money | all found with the right cause |
| A limit of 150 on a plan that tries to pay more, and the way back, against a stand-in bank | 150 moved and not a cent more, then put back |
| `campaign-budget` on 80 shops | 80% of the best possible gain. The usual rule reaches 72% |
| An agent with a real model carries out an approved plan (one run, `claude-haiku-5.5`) | wrote the letter the plan asked for, sent nothing, and left the rest to a person |
| An Excel workbook and a bank export with decimal commas, in the browser | the same result as the plain CSV files |

All the data behind these is invented. Nothing here has been measured at a real company.

To run the scenarios, start a server with an empty database and the solvers installed:

```bash
python demos/finance.py http://127.0.0.1:4000
python demos/scenarios.py http://127.0.0.1:4000
```

## Security

- Files, notes and the names in them are data. The text that asks agents to investigate says so, and
  an agent that is talked into something can still only add notes, causes and plans.
- Partner organizations cannot read or change problems.
- An agent can carry out a plan only after a person approved it, and only one at a time. The rules for
  mail, pages and services still apply to each of its calls. Only a person can say that it is done.
- The limit on money is kept by the server. It reads the amounts in the calls themselves. A call whose
  amount it cannot read waits for a person, and a payment that failed stays counted.
- The level of a department is set by a person. No agent can read or change it.
- Every change to a problem is in the audit log, with who made it.
- The role of a person is looked up on every request. A request that no rule names needs an admin.
- Links and sign-ins are kept as hashes. A link is in the part of the address that browsers do not send.
- On the checkup page, files are read in the browser first. They go to your server when you run a check.
- Packs hold text and the names of solvers, and no code.

## Decisions

- What counts as a problem is written in the manifest of the solver, under `detects`. The server has
  no rules for single solvers.
- A run only creates problems when a person, an AI client or a watch asks for it. Trying a solver
  out leaves no trace in the list.
- Money is counted once per record. If two problems concern the same invoice, the larger one counts.
- Findings about things that happened once, such as a skipped step, stay in the files for good.
  Finding them again does not reopen them, and a person closes them.
- A number with a comma that cannot part thousands, such as 12,50, is refused. It used to be read as 1250.
- The business map is made of two tables in the same database.

## Next

1. Keep files in step with accounting and shop systems. Access to an accounting
   system needs the owner's consent first.
2. A server of its own for each customer, with billing. This waits for decisions about the host, the
   domain and the first system to connect.
3. A way to keep a department, such as wages, from roles that should not see it.
