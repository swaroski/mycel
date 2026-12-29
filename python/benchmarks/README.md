# Benchmark results

Measured on 2026-12-28 and 2026-12-29 with Python 3.10 on a 12-core WSL2 machine with 9 GB of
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

## vehicle-router

Six capacity instances from Uchoa et al. (2017) with 100 to 199 stops, and
RC208 from Solomon (1987) with 100 stops and delivery windows. The best known
costs are the ones published with the files in the PyVRP project. The nearest
stop columns are for a vehicle that always drives to the closest stop it can
still serve.

| case | status | cost | best known | above best | nearest stop cost | nearest stop above best | stopped on time | seconds |
|---|---|---|---|---|---|---|---|---|
| RC208 | solved | 776 | 776 | 0 | 1,392 | 0.7929 | no | 8.6 |
| X-n101-k25 | solved | 27,610 | 27591 | 0.0007 | 41,944 | 0.5202 | no | 8.4 |
| X-n120-k6 | solved | 13,333 | 13332 | 0.0001 | 15,889 | 0.1918 | no | 15.6 |
| X-n143-k7 | solved | 15,780 | 15700 | 0.0051 | 22,533 | 0.4352 | no | 19.5 |
| X-n162-k11 | solved | 14,148 | 14138 | 0.0007 | 17,889 | 0.2653 | no | 19.9 |
| X-n181-k23 | solved | 25,712 | 25569 | 0.0056 | 27,718 | 0.084 | no | 22.1 |
| X-n200-k36 | solved | 58,864 | 58578 | 0.0049 | 69,192 | 0.1812 | no | 30.3 |

All seven plans pass every check. RC208 equals the best known cost, and the
others end 0.01% to 0.56% above it. The search is PyVRP's, which was developed
on instances like these, so expect less on data that looks different. Each
search ended after its 1,000 rounds and not on the clock, so it repeats.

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
| ledger-101 | solved | 80 | 0.988 | 1 | 0.056 | 0.312 | 0.9984 | yes | 0.22 |
| ledger-102 | solved | 76 | 1 | 1 | 0.05 | 0.263 | 0.9975 | yes | 0.25 |
| ledger-103 | solved | 85 | 0.944 | 0.988 | 0.067 | 0.318 | 0.9962 | yes | 0.24 |
| ledger-104 | solved | 64 | 0.926 | 0.984 | 0.051 | 0.297 | 0.9971 | yes | 0.23 |
| ledger-105 | solved | 75 | 0.938 | 1 | 0.056 | 0.293 | 0.9924 | yes | 0.21 |
| ledger-106 | solved | 67 | 0.971 | 1 | 0.025 | 0.149 | 0.9984 | yes | 0.24 |
| ledger-107 | solved | 60 | 0.968 | 1 | 0.043 | 0.283 | 0.9975 | yes | 0.18 |
| ledger-108 | solved | 89 | 0.937 | 0.989 | 0.067 | 0.315 | 0.997 | yes | 0.21 |
| ledger-109 | solved | 86 | 0.989 | 1 | 0.068 | 0.279 | 0.9978 | yes | 0.2 |
| ledger-110 | solved | 75 | 0.962 | 1 | 0.046 | 0.253 | 0.9972 | yes | 0.22 |
| ledger-111 | solved | 68 | 0.932 | 1 | 0.048 | 0.294 | 0.9983 | yes | 0.23 |
| ledger-112 | solved | 81 | 1 | 1 | 0.072 | 0.358 | 0.9983 | yes | 0.23 |
| ledger-113 | solved | 74 | 0.949 | 1 | 0.041 | 0.23 | 0.9984 | yes | 0.22 |
| ledger-114 | solved | 79 | 0.963 | 1 | 0.075 | 0.354 | 0.9981 | yes | 0.22 |
| ledger-115 | solved | 81 | 0.976 | 1 | 0.055 | 0.284 | 0.9983 | yes | 0.22 |
| ledger-116 | solved | 78 | 0.963 | 1 | 0.063 | 0.295 | 0.9986 | yes | 0.18 |
| ledger-117 | solved | 69 | 0.907 | 0.986 | 0.043 | 0.261 | 0.9971 | yes | 0.19 |
| ledger-118 | solved | 75 | 0.962 | 1 | 0.061 | 0.293 | 0.9976 | yes | 0.25 |
| ledger-119 | solved | 83 | 0.943 | 1 | 0.051 | 0.253 | 0.9935 | yes | 0.25 |
| ledger-120 | solved | 78 | 0.975 | 1 | 0.053 | 0.269 | 0.9982 | yes | 0.24 |

On average 96% of what it reports is a planted error, and it finds 99.7% of them.
Most of the rest are questions, such as whether a payment through a processor was
meant for the invoice with the same sum.
Generated ledgers test the matching and the arithmetic. They are tidier than
real ones. The matching rules were written against twenty other ledgers from the
same generator, which scored about the same.

## document-audit and a language model working alone

Claude Haiku 5.5 got every file of a ledger in one prompt with the rules in
words, and no tools. Both sides had the same five ledgers at each size.
`tools/compare_with_models.py` repeats it and needs an OpenRouter key.

| invoices | by | answered | precision | recall | seconds each | cost each |
|---|---|---|---|---|---|---|
| 80 | `document-audit` | 5 of 5 | 1 | 1 | 0.3 | none |
| 80 | Claude Haiku 5.5 | 5 of 5 | 1 | 1 | 70 | $0.012 |
| 400 | `document-audit` | 5 of 5 | 0.97 | 0.997 | 1 | none |
| 400 | Claude Haiku 5.5 | 0 of 5 | - | - | 207 | $0.039 |

On small ledgers neither made a mistake. Version 1.0.0 of the solver had made a
few there (precision 0.97, recall 0.99), and its matching rules were improved
afterwards on other ledgers. At
400 invoices the model used up its 64,000 tokens of output before it gave an
answer, so its accuracy at that size is unknown. A larger limit, a larger model,
or a model that may run code could do better. The solver's findings also quote
the file and line behind each one, which was not asked of the model.
