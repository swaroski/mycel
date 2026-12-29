# Benchmark results

Measured on 2026-12-28 with Python 3.10 on a 12-core WSL2 machine with 9 GB of
memory. The JSON files beside this page hold the same rows. Run
`mycel benchmark <solver>` to repeat them. No language model was used.

## workforce-scheduler

Seven public nurse rostering instances from
[schedulingbenchmarks.org](https://schedulingbenchmarks.org), 50 seconds each,
against the best values published there. The penalty counts broken requests and
missing staff, so lower is better.

| case | status | penalty | best known | above best | proven here | greedy penalty | kinds of rule greedy breaks | engine | seconds |
|---|---|---|---|---|---|---|---|---|---|
| Instance1 | solved | 607 | 607 | 0 | yes | 15 | 2 | cpsat | 0.6 |
| Instance2 | solved | 828 | 828 | 0 | no | 363 | 3 | cpsat | 50.6 |
| Instance3 | solved | 1001 | 1001 | 0 | yes | 259 | 3 | cpsat | 37.5 |
| Instance4 | solved | 1719 | 1716 | 0.0017 | no | 601 | 3 | cpsat | 50.2 |
| Instance5 | solved | 1237 | 1143 | 0.0822 | no | 329 | 3 | cpsat | 50.3 |
| Instance6 | solved | 2272 | 1950 | 0.1651 | no | 645 | 3 | cpsat | 50.3 |
| Instance7 | solved | 1190 | 1056 | 0.1269 | no | 913 | 3 | cpsat | 50.4 |

All seven rosters keep every rule, and three equal the best published value.
Instances 4 to 7 end above it, by up to 17%. The greedy rosters have low
penalties only because each of them breaks two or three kinds of rule, so the
two columns cannot be compared.

These searches stop on a time limit, so the larger instances change from run to
run. An earlier run the same day gave 1721, 1238, 2139 and 1082 for instances
4 to 7.

## inventory-optimizer

Real weekly sales of 60 products from
[Online Retail II](https://archive.ics.uci.edu/dataset/502) (Daqing Chen,
CC BY 4.0). For each of the last four quarters the solver sees only the weeks
before it, sets its levels, and is then scored on that quarter. The target is
95% of units from stock. Costs and lead times are invented.

| case | status | service level | cost | textbook service level | textbook cost | method | reproduced | seconds |
|---|---|---|---|---|---|---|---|---|
| 2011-03-11 | solved | 0.9912 | 10,219 | 0.9955 | 11,103 | optimized per product | yes | 8.4 |
| 2011-06-10 | solved | 0.9789 | 9,823 | 0.9771 | 10,602 | optimized per product | yes | 8 |
| 2011-09-09 | solved | 0.9683 | 6,985 | 0.9817 | 7,677 | optimized per product | yes | 7.8 |
| 2011-12-09 | unverified | 0.8254 | 8,032 | 0.8384 | 7,970 | optimized per product | yes | 5.6 |

Both methods meet the target in three quarters and miss it before Christmas
2011, when demand rose further than the history suggested. The solver marked
its own miss `unverified`. In that quarter the textbook method served slightly
more at a slightly lower cost. Over all four the solver cost 6% less, and it
served fewer units than the textbook method in three of them.

## document-audit

Twenty invented ledgers of 400 invoices, with planted errors. Some of the errors
are of a kind the solver has no rule for. The lookup columns are a plain match
on reference and amount.

| case | status | planted | precision | recall | lookup precision | lookup recall | matched value | reproduced | seconds |
|---|---|---|---|---|---|---|---|---|---|
| ledger-101 | solved | 80 | 0.953 | 1 | 0.056 | 0.312 | 0.9917 | yes | 2.09 |
| ledger-102 | solved | 76 | 0.987 | 1 | 0.05 | 0.263 | 0.9942 | yes | 2.6 |
| ledger-103 | solved | 85 | 0.923 | 0.988 | 0.067 | 0.318 | 0.9827 | yes | 2.19 |
| ledger-104 | solved | 64 | 0.836 | 0.953 | 0.051 | 0.297 | 0.9819 | yes | 2.67 |
| ledger-105 | solved | 75 | 0.893 | 1 | 0.056 | 0.293 | 0.983 | yes | 2.61 |
| ledger-106 | solved | 67 | 0.932 | 1 | 0.025 | 0.149 | 0.9843 | yes | 2.86 |
| ledger-107 | solved | 60 | 0.87 | 1 | 0.043 | 0.283 | 0.988 | yes | 1.8 |
| ledger-108 | solved | 89 | 0.888 | 0.966 | 0.067 | 0.315 | 0.9858 | yes | 1.92 |
| ledger-109 | solved | 86 | 0.956 | 1 | 0.068 | 0.279 | 0.99 | yes | 1.74 |
| ledger-110 | solved | 75 | 0.893 | 1 | 0.046 | 0.253 | 0.9907 | yes | 1.54 |
| ledger-111 | solved | 68 | 0.825 | 0.971 | 0.048 | 0.294 | 0.9711 | yes | 2.29 |
| ledger-112 | solved | 81 | 0.931 | 0.988 | 0.072 | 0.358 | 0.9823 | yes | 1.92 |
| ledger-113 | solved | 74 | 0.869 | 0.986 | 0.041 | 0.23 | 0.9702 | yes | 2.19 |
| ledger-114 | solved | 79 | 0.874 | 0.962 | 0.075 | 0.354 | 0.9852 | yes | 1.68 |
| ledger-115 | solved | 81 | 0.953 | 1 | 0.055 | 0.284 | 0.9834 | yes | 1.15 |
| ledger-116 | solved | 78 | 0.917 | 0.974 | 0.063 | 0.295 | 0.9858 | yes | 0.45 |
| ledger-117 | solved | 69 | 0.872 | 0.986 | 0.043 | 0.261 | 0.9885 | yes | 0.39 |
| ledger-118 | solved | 75 | 0.915 | 1 | 0.061 | 0.293 | 0.9938 | yes | 0.35 |
| ledger-119 | solved | 83 | 0.902 | 1 | 0.051 | 0.253 | 0.9858 | yes | 0.39 |
| ledger-120 | solved | 78 | 0.872 | 0.949 | 0.053 | 0.269 | 0.9615 | yes | 0.43 |

On average 90% of what it reports is a planted error, and it finds 99% of them.
Generated ledgers test the matching and the arithmetic. They are tidier than
real ones. The matching rules were written against ten other ledgers from the
same generator, which scored about the same.
