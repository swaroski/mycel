# Benchmark results

Measured from 2026-12-28 to 2027-01-01 with Python 3.10 on a 12-core WSL2 machine with 9 GB of
memory. The JSON files beside this page, or `benchmark.json` in a solver's folder, hold the same rows. Run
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

## timetable-planner

Seven university timetables from track 3 of the 2007 timetabling competition,
45 seconds each. The best known penalties are the ones listed on
[opthub.uniud.it](https://opthub.uniud.it/problems/timetabling/edutt/ctt/cb-ctt-ud2)
on 2026-12-29. By hand means the busiest teachers and groups first, each lesson
in the first period that fits.

| case | status | penalty | best known | proven here | by hand penalty | by hand left out | lessons | seconds |
|---|---|---|---|---|---|---|---|---|
| comp01 | solved | 5 | 5 | no | 590 | 1 | 160 | 45.2 |
| comp04 | solved | 35 | 35 | yes | 1,200 | 4 | 286 | 24.6 |
| comp07 | solved | 29 | 6 | no | 1,072 | 9 | 434 | 44.1 |
| comp10 | solved | 4 | 4 | yes | 585 | 8 | 370 | 44.0 |
| comp13 | solved | 77 | 59 | no | 1,514 | 1 | 308 | 44.1 |
| comp16 | solved | 37 | 18 | no | 686 | 12 | 366 | 45.3 |
| comp19 | solved | 71 | 57 | no | 630 | 26 | 277 | 44.7 |

All seven timetables keep every rule, and 3 reach the best known penalty. The
penalties add up to 258, against 184 for the best known ones, which were found
over years with much longer searches. Before annealing was added they came to
472. Placing by hand leaves lessons out in all of them. The searches race each
other, so runs differ by a few points, and comp01 is proven the best in some runs
and not in others. The annealing was adjusted on comp02, comp03, comp06, comp08,
comp14 and comp20. The exact search was adjusted earlier on comp02, comp07 and
comp16, so those two rows here may flatter it. A
school's timetable differs from these: rooms must be large enough there, and
free periods count instead of lone lessons.

## project-planner

Sixteen public project scheduling instances of 90 tasks and four shared
resources from PSPLIB (Kolisch and Sprecher, 1997), 20 seconds each, against the
best finishes published with them. The rule columns are for a planner that
always starts the task with the longest chain behind it.

| case | status | finish | best known | above best | proven here | rule finish | rule above best | seconds |
|---|---|---|---|---|---|---|---|---|
| j90_1_1 | solved | 73 | 73 | 0 | yes | 83 | 0.137 | 1.1 |
| j90_4_1 | solved | 93 | 93 | 0 | yes | 93 | 0 | 0.1 |
| j90_7_1 | solved | 88 | 88 | 0 | yes | 88 | 0 | 0.1 |
| j90_10_1 | solved | 77 | 77 | 0 | yes | 77 | 0 | 0.1 |
| j90_13_1 | solved | 144 | 138 | 0.0435 | no | 168 | 0.2174 | 20.1 |
| j90_16_1 | solved | 85 | 85 | 0 | yes | 85 | 0 | 0.1 |
| j90_19_1 | solved | 98 | 98 | 0 | yes | 98 | 0 | 0.1 |
| j90_22_1 | solved | 108 | 108 | 0 | yes | 108 | 0 | 0.2 |
| j90_25_1 | solved | 131 | 124 | 0.0565 | no | 144 | 0.1613 | 20.2 |
| j90_28_1 | solved | 80 | 80 | 0 | yes | 80 | 0 | 0.2 |
| j90_31_1 | solved | 79 | 79 | 0 | yes | 79 | 0 | 0.1 |
| j90_34_1 | solved | 83 | 83 | 0 | yes | 83 | 0 | 0.1 |
| j90_37_1 | solved | 111 | 110 | 0.0091 | no | 131 | 0.1909 | 20.1 |
| j90_40_1 | solved | 95 | 95 | 0 | yes | 95 | 0 | 0.2 |
| j90_43_1 | solved | 99 | 99 | 0 | yes | 99 | 0 | 0.2 |
| j90_46_1 | solved | 104 | 104 | 0 | yes | 118 | 0.1346 | 5.1 |

All sixteen plans pass every check, and 13 finish as early as the best known
plan, with proof. The other three are 1% to 6% later. They have scarce resources
throughout, which is the kind PSPLIB still lists without a proven best.

## energy-saver

A year of hourly electricity readings from 20 real buildings of the
[Building Data Genome Project](https://github.com/buds-lab/the-building-data-genome-project)
(Miller and Meggers, 2017). The method was adjusted on 15 other buildings. The
pattern error is how far the expected use of an hour is off in weeks left out,
as a share of average use. The average error is for the usual rule of thumb, the
mean of the same hour of the week. For the faults, something left on for 6 to 48
hours was added to the real readings, ten times per building.

| case | status | pattern error | average error | weather helps | faults found | of | stretches a year | seconds |
|---|---|---|---|---|---|---|---|---|
| Office_Elizabeth | solved | 0.314 | 0.341 | yes | 7 | 10 | 71 | 11.6 |
| PrimClass_Ebony | solved | 0.168 | 0.198 | yes | 10 | 10 | 34 | 11.9 |
| Office_Ellis | solved | 0.156 | 0.197 | no | 8 | 10 | 35 | 7.6 |
| PrimClass_Jody | solved | 0.587 | 0.641 | yes | 5 | 10 | 44 | 11.7 |
| PrimClass_Janie | solved | 0.601 | 0.618 | yes | 8 | 10 | 20 | 11.6 |
| UnivDorm_Christi | solved | 0.266 | 0.416 | no | 9 | 10 | 42 | 6.8 |
| Office_Skyler | solved | 0.224 | 0.24 | no | 9 | 10 | 41 | 5.2 |
| Office_Allyson | solved | 0.263 | 0.28 | yes | 9 | 10 | 89 | 9.6 |
| UnivClass_Andy | solved | 0.534 | 0.597 | yes | 5 | 10 | 76 | 9.9 |
| UnivClass_Beatrice | solved | 0.203 | 0.224 | no | 10 | 10 | 18 | 6.5 |
| UnivClass_Philip | solved | 0.123 | 0.136 | no | 9 | 10 | 47 | 5.6 |
| UnivClass_Nathaniel | solved | 0.105 | 0.144 | no | 10 | 10 | 20 | 5.4 |
| Office_Phebian | solved | 0.155 | 0.231 | yes | 9 | 10 | 26 | 8.7 |
| Office_Natasha | solved | 0.063 | 0.069 | no | 10 | 10 | 32 | 5.6 |
| UnivLab_Ali | solved | 0.079 | 0.187 | no | 10 | 10 | 27 | 5.5 |
| Office_Curt | solved | 0.082 | 0.114 | no | 10 | 10 | 10 | 5.3 |
| Office_Paula | solved | 0.121 | 0.247 | yes | 10 | 10 | 17 | 8.4 |
| UnivLab_Amaya | solved | 0.043 | 0.058 | no | 10 | 10 | 11 | 5.1 |
| UnivLab_Cristian | solved | 0.026 | 0.06 | no | 10 | 10 | 11 | 4.8 |
| Office_Lane | solved | 0.064 | 0.078 | yes | 10 | 10 | 28 | 7.1 |

The pattern beats the average in all 20 buildings, with a median error of 15.5%
against 21.1%. It finds 178 of the 200 added faults, and most of the ones it misses
are in buildings that are hard to predict. It also points out about 30 stretches
a year in the untouched readings. Nobody knows which of those were real waste.
This measures the pattern and the search for unusual use. Tariffs and measures
are arithmetic, which the tests cover.

## data-quality

Six public tables with a corrected version of each, from the
[Raha](https://github.com/BigDaMa/raha) error detection project (Mahdavi et al.,
2019). A repair is right when it gives the corrected value. Numbers are compared
by value, so 7.0 and 7 are the same.

| case | status | cells | wrong cells | repairs | right | precision | recall | f1 | only format | only format right | seconds |
|---|---|---|---|---|---|---|---|---|---|---|---|
| hospital | solved | 20,000 | 509 | 482 | 452 | 0.938 | 0.888 | 0.912 | 0 | - | 2.1 |
| flights | solved | 16,632 | 4,920 | 2,536 | 2,144 | 0.845 | 0.436 | 0.575 | 164 | 0.585 | 1.6 |
| beers | solved | 26,510 | 4,362 | 4,391 | 4,362 | 0.993 | 1 | 0.997 | 3,667 | 1 | 2.1 |
| movies_1 | solved | 125,630 | 7,006 | 5,505 | 5,505 | 1 | 0.786 | 0.88 | 5,505 | 1 | 12.6 |
| rayyan | solved | 11,000 | 948 | 23 | 0 | 0 | 0 | 0 | 23 | 0 | 0.5 |
| tax | solved | 300,000 | 150 | 105 | 91 | 0.867 | 0.607 | 0.714 | 91 | 1 | 29.7 |

The rules were adjusted while looking at mistakes in all six, so expect less on
a table with other kinds of damage. On its first contact with `tax` an earlier
version made 440 repairs in one block of 20,000 rows, 95% of them right, and 14
in the block measured here, none of them right. After that it learned to undo
doubled quotes and stray marks.

Two tables show its limits. In `flights`, websites disagree about departure
times, and the majority is right only 84% of the time. In `rayyan` nothing it
does matches the corrected version, which has damage of its own: the pages
3582-9 are "Sep-82" there.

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
| 2011-03-11 | solved | 0.9912 | 10,219 | 0.9955 | 11,103 | optimized per product | yes | 6 |
| 2011-06-10 | solved | 0.9789 | 9,823 | 0.9771 | 10,602 | optimized per product | yes | 6.5 |
| 2011-09-09 | solved | 0.9767 | 7,303 | 0.9817 | 7,677 | optimized per product | yes | 6.4 |
| 2011-12-09 | solved | 0.947 | 9,059 | 0.8384 | 7,970 | optimized per product | yes | 5.4 |

Before Christmas 2011 demand rose further than the history suggested. The solver
served 94.7% there, just below the target, and signed its answer off. The textbook
method served 83.8%, at a lower cost. In the other three quarters both met the
target. Over all four the solver cost 2.5% less.

Version 1.1.0 of the solver served 82.5% in that last quarter, because it gave every
product the same season. Its forecast now also uses each product's own weeks of a
year before. We found the mistake on this quarter, so this quarter no longer tests it
blindly.

## site-planner

Twenty location problems from
[OR-Library](https://people.brunel.ac.uk/~mastjjb/jeb/orlib/pmedinfo.html)
(Beasley, 1985), 20 seconds each, against the proven best totals published with
them. Every place is also a possible site. "Largest places first" opens sites
next to the places with the most people, which here all have the same.

| case | places | open | status | total | best | above best | proven within | largest places first | seconds |
|---|---|---|---|---|---|---|---|---|---|
| pmed1 | 100 | 5 | solved | 5819 | 5819 | 0 | 0 | 8322 | 2.9 |
| pmed3 | 100 | 10 | solved | 4250 | 4250 | 0 | 0.002289 | 8244 | 6.6 |
| pmed5 | 100 | 33 | solved | 1355 | 1355 | 0 | 0 | 2645 | 3.9 |
| pmed7 | 200 | 10 | solved | 5631 | 5631 | 0 | 0 | 7819 | 5.7 |
| pmed9 | 200 | 40 | solved | 2734 | 2734 | 0 | 0.000269 | 4554 | 7.1 |
| pmed11 | 300 | 5 | solved | 7696 | 7696 | 0 | 0.000551 | 10566 | 7.8 |
| pmed13 | 300 | 30 | solved | 4374 | 4374 | 0 | 0 | 6744 | 8.7 |
| pmed15 | 300 | 100 | solved | 1729 | 1729 | 0 | 0 | 3124 | 9.3 |
| pmed17 | 400 | 10 | solved | 6999 | 6999 | 0 | 0.004334 | 9512 | 8.9 |
| pmed19 | 400 | 80 | solved | 2845 | 2845 | 0 | 0 | 4476 | 11.1 |
| pmed21 | 500 | 5 | solved | 9138 | 9138 | 0 | 0 | 12313 | 12.6 |
| pmed23 | 500 | 50 | solved | 4619 | 4619 | 0 | 0 | 6873 | 12.6 |
| pmed25 | 500 | 167 | solved | 1828 | 1828 | 0 | 0.00023 | 3223 | 18.4 |
| pmed27 | 600 | 10 | solved | 8307 | 8307 | 0 | 0.000824 | 12825 | 15.9 |
| pmed29 | 600 | 120 | solved | 3033 | 3033 | 0 | 0 | 4698 | 18.9 |
| pmed31 | 700 | 5 | solved | 10086 | 10086 | 0 | 0.006025 | 13611 | 29.6 |
| pmed33 | 700 | 70 | solved | 4700 | 4700 | 0 | 0.000129 | 6677 | 22.2 |
| pmed35 | 800 | 5 | solved | 10400 | 10400 | 0 | 0.009587 | 12983 | 24.9 |
| pmed37 | 800 | 80 | solved | 5057 | 5057 | 0 | 0 | 7625 | 27.3 |
| pmed39 | 900 | 10 | solved | 9423 | 9423 | 0 | 0.006488 | 13554 | 20 |

It reached the best total in all twenty. "Proven within" is what the checker can
show by itself, without trusting the optimizer: on average no plan can be more
than 0.15% better. These problems have no budget and no longest way, which the
tests cover on small cases by trying every choice.

## incident-finder

310 failures caused on purpose in Sock Shop (ss) and Train Ticket (tt), two
microservice systems in
[RCAEval](https://github.com/phamquiluan/RCAEval) (Pham et al., 2025). The method
was adjusted on a third system, Online Boutique (ob). Its 30 faults in the code are
the last five rows, and no total here includes them.

| case | failures | services | checked | first guess right | in first three | highest peak right | first right without start | first right without traces | start off minutes | seconds |
|---|---|---|---|---|---|---|---|---|---|---|
| re1ss cpu | 25 | 15 | 25 | 25 | 25 | 24 | 25 | 25 | 0.4 | 23.7 |
| re1ss mem | 25 | 15 | 25 | 25 | 25 | 23 | 25 | 25 | 0.4 | 23 |
| re1ss disk | 25 | 16 | 25 | 25 | 25 | 19 | 24 | 25 | 0.4 | 23.4 |
| re1ss delay | 25 | 15 | 25 | 23 | 25 | 25 | 24 | 23 | 0.4 | 23.8 |
| re1ss loss | 25 | 15 | 25 | 21 | 25 | 18 | 21 | 21 | 0.4 | 24.4 |
| re1tt cpu | 25 | 64 | 25 | 25 | 25 | 9 | 25 | 25 | 0.3 | 116 |
| re1tt mem | 25 | 64 | 25 | 25 | 25 | 5 | 25 | 25 | 0.3 | 110 |
| re1tt disk | 25 | 64 | 25 | 25 | 25 | 0 | 24 | 25 | 0.4 | 94.3 |
| re1tt delay | 25 | 64 | 25 | 19 | 24 | 4 | 19 | 19 | 0.3 | 113 |
| re1tt loss | 25 | 64 | 25 | 16 | 21 | 4 | 15 | 16 | 0.3 | 112 |
| re3ss f1 | 10 | 26 | 10 | 8 | 10 | 7 | 8 | 8 | 0.8 | 97.7 |
| re3ss f2 | 3 | 15 | 3 | 2 | 3 | 0 | 2 | 2 | 0.8 | 28.4 |
| re3ss f3 | 10 | 15 | 10 | 1 | 9 | 5 | 2 | 1 | 1.2 | 86 |
| re3ss f4 | 7 | 15 | 7 | 0 | 1 | 3 | 0 | 0 | 2.4 | 57.2 |
| re3tt f1 | 7 | 69 | 7 | 0 | 0 | 3 | 0 | 0 | 1.5 | 144 |
| re3tt f2 | 7 | 69 | 7 | 0 | 0 | 0 | 0 | 0 | 1.5 | 148 |
| re3tt f3 | 10 | 69 | 10 | 0 | 0 | 0 | 0 | 0 | 1.5 | 245 |
| re3tt f4 | 6 | 69 | 6 | 0 | 0 | 0 | 0 | 0 | 1 | 139 |
| re3ob f1 | 9 | 12 | 9 | 9 | 9 | 2 | 9 | 6 | 0.8 | 93.3 |
| re3ob f2 | 3 | 12 | 3 | 3 | 3 | 1 | 3 | 3 | 2.8 | 33.5 |
| re3ob f3 | 6 | 28 | 6 | 6 | 6 | 3 | 6 | 6 | 4.8 | 68.8 |
| re3ob f4 | 6 | 12 | 6 | 6 | 6 | 3 | 5 | 4 | 4.8 | 69.9 |
| re3ob f5 | 6 | 12 | 6 | 6 | 6 | 3 | 6 | 6 | 2 | 65.2 |

The first ten rows are services that ran out of processor, memory or disk, or
whose network was slow or lost packets. The faulty one came first in 229 of 250,
against 131 for the signal with the highest peak.

The next eight are faults in the code. There it came first in 11 of 60, and the
highest peak did better with 18. In Train Ticket it never named the right service
within the first three. Two of those cases were looked at closely. The faulty
service showed almost no change of its own in either, and in one of them the
services that called it crashed. The checks passed in all 310, because they confirm the
measurements and the ranking. They cannot tell whether the first suspect is the
cause.

Traces help when they say which calls failed. On Online Boutique, reading them
raised the first guess from 25 to 30 of 30. The method was adjusted on those same
failures, so expect less elsewhere. The Train Ticket traces hold no status, and
the solver gets nothing from them.

RCAEval caused its faults in the code by restarting the service with another
build. For about a minute that service answers nobody, and the new build records
operations that the old one did not. A method that looks for either would find
the restarted service and score far higher without having diagnosed anything, so
the solver looks for neither. With the first two minutes after the start left
out, it names the right service first in 13 of 30 on Sock Shop, against 11 here.

## experiment-analyst

Five datasets with certified results from the
[NIST Statistical Reference Datasets](https://www.itl.nist.gov/div898/strd/),
the 13 trials of tuberculosis vaccine that Colditz et al. pooled in 1994, and
2,000 invented experiments with three groups and four outcomes, in which the truth
is known.

| case | status | digits that agree | seconds | experiments | false claims | false claims uncorrected | real one found | intervals that hold |
|---|---|---|---|---|---|---|---|---|
| SiRstv | solved | 13.1 | 2 | - | - | - | - | - |
| SmLs01 | solved | 15 | 6.7 | - | - | - | - | - |
| SmLs04 | solved | 10.4 | 6.2 | - | - | - | - | - |
| SmLs07 | unverified | 4.4 | 6.8 | - | - | - | - | - |
| AtmWtAg | solved | 10.2 | 2 | - | - | - | - | - |
| vaccine trials | solved | - | 1.6 | - | - | - | - | - |
| nothing real 1 | - | - | 4.3 | 250 | 10 | 73 | - | 0.951 |
| nothing real 2 | - | - | 3.9 | 250 | 13 | 78 | - | 0.9485 |
| nothing real 3 | - | - | 4.6 | 250 | 16 | 84 | - | 0.947 |
| nothing real 4 | - | - | 4.2 | 250 | 6 | 63 | - | 0.962 |
| one real 1 | - | - | 4.4 | 250 | 12 | 68 | 139 | 0.951 |
| one real 2 | - | - | 4.1 | 250 | 14 | 67 | 130 | 0.9485 |
| one real 3 | - | - | 4.2 | 250 | 17 | 78 | 148 | 0.947 |
| one real 4 | - | - | 4.3 | 250 | 6 | 55 | 161 | 0.962 |

SmLs07 adds 1,000,000,000,000 to every value, which leaves ordinary floating point
numbers too few digits. The checker works in exact fractions, noticed it, and the
result came back as `unverified`. The pooled vaccine effect and its spread equal
the published values.

94 of the 2,000 experiments, 4.7%, led to at least one false claim, where the
method aims for 5% or less. Without the correction for several comparisons it
would have been 566. The price is that it found 578 of 1,000 real differences.

## hypothesis-finder

900 invented tables of 200 rows and 8 columns. In half of them no column has to do with
another. In the other half three known pairs do.

| case | tables | with a false claim | same, believing every pattern | real ones found | same, believing every pattern | checks passed, of 10 |
|---|---|---|---|---|---|---|
| nothing real 1 | 150 | 3 | 114 | - | - | 10 |
| nothing real 2 | 150 | 6 | 118 | - | - | 10 |
| nothing real 3 | 150 | 6 | 110 | - | - | 10 |
| three real 1 | 150 | 5 | 97 | 0.913 | 0.996 | 10 |
| three real 2 | 150 | 2 | 99 | 0.916 | 0.998 | 10 |
| three real 3 | 150 | 3 | 106 | 0.933 | 0.996 | 10 |

A false claim is any relationship called real that is not. 2.8% of the tables led to at
least one, where the method aims for 5% or less. Somebody who believes every pattern that
passes an ordinary test would have made one in 72% of them. The price is that the solver
missed 7% to 9% of the real relationships, and the ordinary test missed under 1%.

## spending-review

Contracts that the City of Chicago approved from 2015 to 2019, from its
[data portal](https://data.cityofchicago.org), with 40 split purchases and 40
repeated entries added to each year.

| year | contracts | added splits found | added repeats found | splits in the register itself | repeats in the register itself | seconds |
|---|---|---|---|---|---|---|
| 2015 | 4,976 | 40 of 40 | 40 of 40 | 112 | 19 | 2.7 |
| 2016 | 3,736 | 40 of 40 | 40 of 40 | 58 | 3 | 1.7 |
| 2017 | 4,373 | 40 of 40 | 40 of 40 | 73 | 1 | 2.1 |
| 2018 | 4,199 | 40 of 40 | 40 of 40 | 98 | 12 | 1.8 |
| 2019 | 5,356 | 40 of 40 | 40 of 40 | 144 | 8 | 1.8 |

It found all that was added. The added rows follow the same definitions as the
rules, so this shows that the rules work on a real register, and says nothing
about how many real cases a reviewer would agree with. The tender limit of
100,000 was chosen for the test and is not a rule of the city. The 528 questions
in the register itself are not findings about anyone: contracts are often split or
repeated for ordinary reasons.

## cloud-costs

100 invented bills of 12 services over 120 days, with weekends, noise, monthly fees,
credits and slow growth. Each hides four rises whose first day and resource are known.

| case | rises | found | first day within 2 | right resource | false finds | found by week | false by week |
|---|---|---|---|---|---|---|---|
| steps | 80 | 75 | 74 | 75 | 0 | 66 | 60 |
| small steps | 80 | 72 | 71 | 72 | 0 | 38 | 60 |
| spikes | 80 | 80 | 80 | 80 | 0 | 77 | 60 |
| price | 80 | 78 | 77 | - | 1 | 70 | 60 |
| noisy | 80 | 76 | 74 | 76 | 6 | 79 | 60 |

"By week" compares every week with the one before it, with the same limits. All its
false finds are the monthly fee. Of the 19 rises the solver left out, 16 are smaller than
1% of the daily bill, which is the least it reports unless told otherwise. In noisy
bills the weekly look found more. Real bills are messier than these, so expect less.

It also ran on the FinOps Foundation's
[sample of 10,000 charges](https://github.com/FinOps-Open-Cost-and-Usage-Spec/FOCUS-Sample-Data)
(CC BY 4.0). It listed 13 rises in 11 of 63 services, and nothing says which of them matter.

## code-repair

30 faults written by hand into 10 small programs. The solver saw every other test and
was judged on the rest.

| | fixed, by the tests it saw | right on the hidden tests too |
|---|---|---|
| the solver's search | 21 of 30 | 20 of 30 |
| Claude Haiku 5.5, one answer each | 28 of 30 | 28 of 30 |
| the search, then the model where it found nothing | 28 of 30 | 27 of 30 |

The faults the search missed need new lines, or an edit it does not know. The model
was better, for $0.009 in all, and its changes were tested by the solver. Going to the
search first costs one right answer against the model alone. Each program is a single
short function, so this says little about large projects. `code-repair-and-model.json` has every
case.

## traffic-planner

Four networks from Transportation Networks for Research, each with a published
solution of the same model. The gap is what drivers could still save by switching to
the fastest way, as a share of all time on the road. "Flows off" is the difference
from the published flows as a share of them. The last comparison sends everybody the
way that is fastest on empty roads, and says how much more time that takes in all.

| network | roads | pairs of zones | gap | objective above the best | flows off | extra time on the empty-road way | seconds |
|---|---|---|---|---|---|---|---|
| Sioux Falls | 76 | 528 | 0.0000090 | 0.0000046 | 0.0001 | 822% | 3.2 |
| Anaheim | 914 | 1,406 | 0.0000014 | 0.0000004 | 0.0014 | 5% | 1.1 |
| Barcelona | 2,522 | 7,922 | 0.0000075 | 0.0000028 | 0.0016 | 292% | 9.0 |
| Winnipeg | 2,836 | 4,344 | 0.0000096 | 0.0000027 | 0.0035 | 51% | 18.6 |

All four pass every check. This shows that the model is solved correctly. How well the
model matches counted traffic was not measured.

## distribution-planner

19 warehouse location problems with limited capacity from OR-Library, with 16 to 50
warehouses and 50 customers. The solver reaches the published best cost in all 19 and
proves 19 of them, in 0.5 to 1.8 seconds each. Running every warehouse costs 26.1% more on
average. Every plan passes every check. The problems have no failures of warehouses in
them, so that part of the answer was only compared with a second calculation.

## architecture-review

The imports of eight public Python packages, as installed. The question is how many
places have to change so that no circular import is left. Beside it is the simple way:
walk through the program and remove every import that leads back.

| package | modules | uses | in circles | places to change | the simple way | seconds |
|---|---|---|---|---|---|---|
| setuptools 59.6.0 | 120 | 93 | 12 | 4 | 12 | 1.6 |
| pydantic 2.14.4 | 106 | 508 | 68 | 70 | 193 | 1.7 |
| numpy 2.2.6 | 240 | 721 | 130 | 70 | 144 | 3.0 |
| pip 22.0.2 | 511 | 1,777 | 134 | 64 | 174 | 4.9 |
| scipy 1.15.3 | 545 | 1,568 | 262 | 158 | 272 | 6.1 |
| ortools 9.15.6755 | 133 | 191 | 0 | 0 | 0 | 0.6 |
| PIL 12.3.0 | 97 | 307 | 22 | 17 | 22 | 1.1 |
| yaml 6.0.5 | 17 | 43 | 2 | 1 | 1 | 0.2 |

All eight numbers are proven to be the smallest, 384 against 818 in all. Many of these
circles are harmless in Python, for example when an import is only made inside a
function. Whether a cut makes sense for the program was not judged.

## agent-review

Five generated logs of 200 agent runs each. Half of the runs that fail were given a
fault. "Last call alone" counts the faults that a look at the last call of each run
would have found.

| fault | calls | faulty runs | found | sound runs blamed | last call alone |
|---|---|---|---|---|---|
| loop | 1,882 | 32 | 32 | 0 | 0 |
| wrong tool | 1,697 | 41 | 41 | 0 | 0 |
| invented tool | 1,660 | 31 | 31 | 0 | 0 |
| argument left out | 1,631 | 43 | 43 | 0 | 0 |
| error not handled | 1,596 | 24 | 24 | 0 | 24 |

The faults were written by the same hand as the rules, so this shows that the rules do
what they say. Logs of real agents have not been measured.

## theorem-prover

120 statements about whole numbers, made from a seed, half of them false. Z3 decides
which are true. The other 22 are facts from textbooks about lists and trees, written
for this benchmark. Beside it is `simp`, the method most Lean proofs start with, after
an induction where there is something to go through.

| statements | true | proved | simp | false | false ones proved | seconds |
|---|---|---|---|---|---|---|
| lists | 12 | 12 | 3 | 0 | 0 | 28 |
| trees | 10 | 9 | 2 | 0 | 0 | 15 |
| numbers, seed 0 | 10 | 10 | 1 | 10 | 0 | 38 |
| numbers, seed 1 | 10 | 10 | 2 | 10 | 0 | 39 |
| numbers, seed 2 | 10 | 10 | 1 | 10 | 0 | 37 |
| numbers, seed 3 | 10 | 10 | 1 | 10 | 0 | 42 |
| numbers, seed 4 | 10 | 10 | 1 | 10 | 0 | 38 |
| numbers, seed 5 | 10 | 10 | 3 | 10 | 0 | 35 |

81 of 82 true statements are proved, and no false one. The one left open says that a
tree of a certain height has room for only so many nodes. Collections of harder
problems, such as miniF2F, need Mathlib and were not tried.

## digital-twin

The first five are sets that NIST publishes with certified constants. The rest are 36
invented machines with noisy readings.

| case | result |
|---|---|
| constants of 5 certified sets | all found, at most 0.0003 of a standard error off |
| true constant inside the 95% range | 35 of 36 |
| machines that changed in the last quarter | noticed 12 of 12 |
| machines that did not change | no alarm in 12 of 12 |
| miss of the forecast | 0.11 of the miss of "nothing changes" |

The equations were the right ones in every case. With equations that leave something out,
the ranges are too narrow.

## effect-finder

A trial of job training in the 1970s drew lots, so its answer is known: $1,794 more in
yearly earnings. Rajeev Dehejia and Sadek Wahba swapped its control group for people from
two surveys, and the question is how close a method gets without the lots.

| compared with | plain difference | effect-finder | its range |
|---|---|---|---|
| the trial's own controls | 1,794 | 1,784 | 431 to 3,138 |
| the PSID survey | -15,205 | 2,256 | 778 to 3,733 |
| the CPS survey | -8,498 | 1,402 | -10 to 2,813 |

On both surveys the test on earlier earnings warns that the groups may differ in something
else. In 100 invented cases with every cause recorded the range holds the truth 96 times.
With one cause left out it holds 7 times, which no method can see from the data.
For a change against a change it holds 90 times.

## demand-forecaster

The 1,428 monthly series of the M3 competition, forecast 18 months ahead.

| method | sMAPE | MASE |
|---|---|---|
| demand-forecaster | 13.88 | 0.893 |
| the same month a year before | 17.24 | 1.146 |
| the half-trend method for every series | 13.96 | 0.869 |

Choosing a method per series is hardly better than using one good method for all, and
worse on MASE. Ranges meant to hold 80% of the time held 76%, so they are a little narrow.

## pricing-optimizer

Invented shops, where the true effect of a price is known. The gain is the one buyers would
have brought.

| market | gain | best possible gain |
|---|---|---|
| calm | 7.2% | 7.3% |
| demand drifts | 5.8% | 6.1% |
| few sales | 4.1% | 7.3% |
| the price moved once | 0.0% | 2.9% |
| price has no effect | 0.5% | 18.4% |
| past prices followed demand | 7.4% | 7.9% |

It leaves a price alone when the history shows no effect, which costs gains and avoids
false ones. In the last market its 95% ranges held the truth 74% of the time.

## procurement-optimizer

Invented quotes. The cheapest offer for every item costs 3.7% more than the plan at 20 items,
and about 0.2% more at 60 to 300 items, where it also puts up to 47% with one supplier.
From about 150 items the search stops on time, with a gap of at most 0.5%, and a second
run may give a slightly different plan.

## failure-predictor

For 70 diesel fans it finds the same curve as the SAS manual. For the valve seats of 41
engines it foretold 13.1 failures in the later period, and 19 happened, 12 of them in the
quarter of the engines it had ranked first.

| 100 invented types of part | cost against waiting for failures | best possible |
|---|---|---|
| never wears | +0.7% | 0.0% |
| wears a little | -7.6% | -11.0% |
| wears | -38.2% | -38.6% |
| wears a lot | -54.2% | -54.7% |

It claimed wear for 4 of the 100 types that have none. Its 90% ranges held the true shape
for 83 to 94 of 100 types.

## process-miner

A public log of 23,906 repairs with 178,078 events. A map with few connections should
follow as many cases as possible from start to end.

| connections | cases followed | by the most used connections |
|---|---|---|
| 10 | 10.5% | 0.0% |
| 20 | 34.6% | 24.2% |
| 30 | 55.8% | 51.2% |
| 40 | 71.6% | 71.6% |

The map of 10 was not proven to be the best in its 68 seconds. The other three were.

## business-simulator

Eight invented businesses simple enough to work out the chance of running dry exactly.
The simulation is 0.33 percentage points off on average and 0.76 at worst. It was not tried
on the books of a real business.

## llm-optimizer

400 invented sets of graded answers. The solver gave a plan for 366. One of those was
truly below the quality floor. Taking the cheapest model whose average is above the floor
goes wrong in 127 of the 400. The caution costs money: with 50 graded answers per task
the plan costs 4.2 times the least possible, and with 1,000 it costs 1.7 times.

## gpu-planner

12 invented sets of 10 to 120 jobs. All 12 plans keep every deadline and cost 13.6% less than
placing the most urgent job first. None was proven cheapest. They are 6.7% above a lower
bound on average and 13.1% at worst.

## database-optimizer

336,776 real flights from New York (nycflights13, CC0) in SQLite, with 14 queries written for this test.
A step is one instruction of SQLite.

| space for indexes | steps saved | by an index for each filter |
|---|---|---|
| 12 MB | 47.8% | 45.5% |
| 25 MB | 91.9% | 76.4% |
| 50 MB | 99.0% | 98.3% |
| 100 MB | 99.7% | 98.3% |

Over the four budgets the queries ran 6.9 times faster than without indexes, and 1.2 times faster than
with an index for each filter. The cost model was off by up to 16 percentage points.
PostgreSQL and MySQL were not measured.

## migration-planner

15 invented sets of 10 to 80 systems. All 15 plans keep every rule. They spend 63% less on
running old and new side by side than moving everything as soon as possible, and end 5.9
weeks later. 5 of the 15 were proven to be the best, none of them with more than 15 systems.

## architecture-simulator

Invented architectures, with the prediction held against a simulation of single requests.

| requests | average off by | 95% point off by |
|---|---|---|
| spread of 1 | 0.5% | 1.5% |
| other spreads | 1.1% | 7.1% |
| services nearly full | 5.3% | 4.2% |

The worst single case is 22% off. For 25 small architectures it named the fewest replicas
in 22, and trying every mix found none cheaper. It declined the other 3 and said why.
It was not compared with a real system.

## agent-debugger

1,500 invented runs with one mistake planted in each. The solver names the mistake first
in 1,329 and among its first three in 1,468. The first error in the log is the mistake in
386 runs, and the last error in 99. With 2 good runs to compare with it names the mistake first
in 77%, with 8 in 95%. Logs of real agents were not tried.

## experiment-designer

28 two-level designs in the tables of the NIST handbook. The solver's designs mix up as few
effects as the published ones in all 28. It also finds the balanced designs of 9, 12 and
18 runs. The largest case, 37 effects in 4 blocks, takes 26 seconds.

## material-selector

A published choice of a material for a mast, by Farag. The solver makes the same choice, and
14 of its 15 indices are within 0.3 of the book. The other one is 5.9 off, where the
printed table contradicts itself. This is the only published case we found.

## design-optimizer

Seven engineering problems with a published best design. The solver reaches it in all 7, at
most 0.0016% above, in 3 seconds or less. On a test function with 12 parameters and many
valleys it stopped at 0.995 where 0 is possible, and said that a better one may exist.

## thermal-optimizer

Six cases with an exact formula: a wall, three rods, and two bodies that cool. The largest
error is 0.016%. No measured device was compared.

## physics-simulator

Four cases with an exact formula and four hard ones from the Bari test set. At the end the
largest error is 0.00000007 of the largest value. The slowest takes 23 seconds.

## research-reproducer

60 claims from Student's paper of 1908, NIST, examples of the R package scrutiny and
printed tables. 59 verdicts are right. It finds that Student divided by n for his standard
deviations. The miss is a NIST value given to ten digits, more than the arithmetic holds.

## renewable-planner

A year of hourly use at two homes and two factories (Open Power System Data), at today's
prices and with cheap batteries. All 8 plans are proven to be the cheapest. Trying 961
sizes one by one ends 0.25% higher on average. The answers took 48 to 136 seconds, and the weather of the
year is known to the plan.

## waste-reduction

Weekly sales of 345 products (UCI, 13 weeks kept back). In all 6 cases the orders keep the limit on running short,
with 27% less waste than ordering for the busiest week. The average plus a tenth wastes
less still, and runs short of 10% to 25% of what is wanted. When use falls, the solver orders too
much.

## flood-simulator

36 values worked out in textbooks and manuals, for runoff, the shape of the wave and its
way down a channel. The furthest is 0.6% off. In 40 invented networks the water adds up. No
measured flood was compared.

## accessibility-auditor

269 short pages that the W3C's ACT Rules group publishes with the right verdict for 17 rules.
The solver decides 259 right, misses 1, raises 1 false alarm and leaves 8 to a person. The
first run had 247 right. The rules were then corrected with these pages in view, so 259 says less
about pages it has never seen.

## public-transit

Mandl's network of 15 stops, with 10 line plans published for it. All 10 answers are proven to be the
best or within 1% of it. Passengers spend 3.2% less time on average than when buses go one by one to the
fullest line. The number of buses and their size are ours, so the times cannot be compared with those in the papers.

## water-optimizer

The Rio Grande at Otowi Bridge in New Mexico, month by month from 1990 to 2019 (US Geological
Survey), with an invented reservoir, a well and three users. In all 6 cases, from no reservoir to one that
holds 16 months of flow, the plan is worth exactly as much as the best one found by a network flow
algorithm. Cutting everyone by the same share brings 3% to 15% less.

## housing-planner

Ten patterns of who fits where, taken from sparse matrices in the
[SuiteSparse collection](https://sparse.tamu.edu), with 193 to 1,270 households. The solver houses as many as the
collection says is possible in all 10. Going down the list without moving anyone falls short in
8 of them, by up to 15%. The order of need is not measured.

## disaster-logistics

The road networks of Sioux Falls and Anaheim, with invented depots, stocks and priorities. In all 5 cases
the waiting equals the least one found by a network flow algorithm. Serving the most urgent
place first is within 0.6% of it. There is one item, and truck hours are not limited.

## education-planner

Seven small knapsack problems with published best answers (Burkardt), read as topics with hours
and marks. The solver finds the best in all 7, where taking the most value per hour first finds it in 1.
Reviews and topics that build on others are only tested on small cases.

## poverty-intervention

The same seven problems and an eighth of 24 items, read as programmes with setup costs. The solver finds
the best in all 8. The effects are taken as certain, so the odds it gives are not measured.

## food-rescue

Twelve orienteering problems of Tsiligirides (1984), where one van collects as much as it can on its way to one
charity within a time limit. The best scores are from a
[thesis at TalTech](https://digikogu.taltech.ee/en/Download/e884acce-52bd-4b7a-82ee-cdfd9efdbcd0).

| set | limit | found | published best |
|---|---|---|---|
| 1 | 15 | 45 | 45 |
| 1 | 35 | 135 | 135 |
| 1 | 55 | 200 | 205 |
| 1 | 73 | 265 | 265 |
| 2 | 15 | 120 | 120 |
| 2 | 27 | 230 | 230 |
| 2 | 38 | 355 | 360 |
| 3 | 20 | 200 | 200 |
| 3 | 40 | 430 | 430 |
| 3 | 60 | 570 | 580 |
| 3 | 80 | 700 | 710 |
| 3 | 100 | 800 | 800 |

The solver plans in whole minutes and rounds each drive up, so a few of the published scores may be out of
its reach. Its first run was up to 14% below them. The search now tries more changes and
accepts a worse round for a while, which was tuned on three of these cases. Shares between
charities and days with several vans are only tested on small cases.

## urban-heat-analyzer

Six knapsack problems of 400 items that Jooken, Leyman and De Causmaecker made to be hard for
optimizers (2022). Every item is a district with one measure. The solver finds the published best in all 6. Its first run
called an answer proven that was 0.02% below the best, because HiGHS stops early when all the
figures are small. That is mended for every solver that uses it. How well a measure cools a real city is not measured.

## carbon-optimizer

The same six problems turned round, so that the cheapest measures have to reach a target. The solver finds
the published best in 5. In the sixth it ran out of time 2 units above 38.9 million, and says that it is not proven.
Plans over several years, and measures that need others, are only tested on small cases.

Both solvers hand over to SCIP when HiGHS has not finished after half the time. Without SCIP
installed, two of the six are not solved to the end.

## metric-watch

100 invented sets of 12 daily figures over 120 days, with weekends, noise and slow growth. In each
set, 4 figures change on a known day. The solver finds 397 of the 400 changes and raises 14 false
alarms. It names the first day within two days in 319 of the 397. Comparing each week with the last
finds 375 and raises 901 false alarms.

## tax-records

60 invented books of 400 payments, where equal amounts on near days are common on purpose. The
solver calls exactly the 2,625 payments undocumented whose receipts were lost. Taking the first
receipt that fits calls 2,841. It finds all 528 wrong taxes and all 37 wrong returns, and reports
none that are right.

## contract-calendar

300 invented lists of 60 contracts, seen from a known day. The day for notice was fixed first and the
contract written around it. The solver names all 4,170 contracts that need a decision within 60 days,
each with the right day, and no other. A calendar reminder 30 days before the end date written in the
contract comes in time for 677 of them, because most have renewed since or have a longer notice period.

## customer-watch

60 invented shops with 200 customers over two years. Each customer buys at a rhythm of their own, and
about a fifth leave on a known day.

| how evenly customers buy | left | found | wrongly named | found by "nothing for 90 days" | wrongly named by it |
|---|---|---|---|---|---|
| steadily | 773 | 718 | 13 | 660 | 5 |
| as usual | 756 | 698 | 32 | 664 | 47 |
| irregularly | 748 | 652 | 69 | 649 | 158 |

In 18 of these shops we looked at the 63 customers it misses. 24 had fewer than four orders, so they
have no rhythm to compare with. Most of the others had left so shortly before the last day that their
silence was not unusual yet.
When customers buy very irregularly it finds hardly more than the simple rule, with fewer false names.

## hours-review

80 invented timesheets of 30 people over 12 weeks, half of them with night shifts. They keep every
limit except for 2,000 planted faults: steady overtime, short rest, long days, overlaps and shifts
during leave. The solver finds all of them and reports nothing else. The faults are clear ones, so
this shows that the arithmetic is right. Adding up each week finds none of them.

## skills-planner

150 invented teams of 40 people with 25 skills. A quarter of the entries are certificates that have
lapsed, and the wishes to learn are in random order. Integer programming confirms that no plan closes
more gaps, or as many for less.

| case | missing | closed | closed in the order of the list | cost | cost in that order |
|---|---|---|---|---|---|
| few wishes | 2,120 | 778 | 760 | 769,820 | 781,550 |
| many wishes | 2,302 | 1,302 | 1,202 | 1,153,070 | 1,209,180 |
| a budget of 8,000 for each team | 2,172 | 687 | 458 | 371,950 | 392,870 |

With few wishes and no budget there is hardly anything to choose, and the order of the list does
almost as well.

## hiring-planner

60 invented companies with 12 roles over 24 months. Integer programming confirms that no plan costs
less. The rule to compare with opens a post once hours are missing, and keeps the people.

| case | cost | hiring when it is short | no hiring | posts | posts of the rule |
|---|---|---|---|---|---|
| growing | 44,140,045 | 51,410,788 | 56,720,250 | 467 | 650 |
| seasonal | 39,960,524 | 80,530,284 | 42,648,980 | 173 | 755 |
| a project that ends | 36,396,160 | 75,169,939 | 38,457,694 | 73 | 723 |

Where the extra work ends again, the rule is a poor one, so the gain over not hiring says more there:
6% and 5%. The solver was given the true hours of work. With a forecast that is off, it does worse.

## profit-finder

60 invented shops with 40 products that all look profitable in the price list. In each, six lose money
through discounts, returns or the cost of sending, and two of these come back too often. The solver
finds all 360 with the right cause, and all 120 that come back too often, without a false one. The
losses are clear ones here. Close to zero, the answer depends on how exact your costs are.

## campaign-budget

80 invented shops with 8 campaigns over 26 weeks, whose true answer to ads is known. The plans reach
80% of the best possible gain, and the usual rule 72%. The solver promises 1.15 for each 1.00 that
comes true, so it is somewhat too hopeful. The real gain lay in the range it gave in 71 of 80 shops.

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

## Reading scanned invoices

Forty invented invoices drawn as pictures at three qualities and read with
Tesseract. `tools/measure_scans.py` repeats it.

| scan | pages | number right | total right | item rows right |
|---|---|---|---|---|
| clean, 200 dpi | 40 | 40 | 40 | 95 of 96 |
| tilted, 200 dpi | 40 | 40 | 37 | 96 of 96 |
| poor, 120 dpi | 40 | 17 | 34 | 71 of 96 |

Poor copies are often misread. The audit therefore never calls a finding that
rests on a scan certain.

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

## The other eleven solvers and a language model working alone

Claude Haiku 5.5 got three small invented cases for each solver, with the files
and the rules in one prompt and no tools. One function judged both answers, by the
solver's own checker where there are rules to keep, and by the known truth where
something was planted. `tools/compare_all_with_a_model.py` repeats it, and
`eleven-and-model.json` has every case. The model's 33 answers cost $0.22.

| solver | measure | solver | model | model kept the rules | model, seconds each |
|---|---|---|---|---|---|
| `inventory-optimizer` | cost a quarter, lower is better | 736 | 751 | 2 of 3 | 173 |
| `workforce-scheduler` | wages, lower is better | 4,043 | 4,043 | 3 of 3 | 36 |
| `vehicle-router` | km, lower is better | 89.5 | 92.4 | 3 of 3 | 47 |
| `project-planner` | days, lower is better | 24 | 24 | 3 of 3 | 71 |
| `timetable-planner` | penalty, lower is better | 0 | 1 | 3 of 3 | 94 |
| `data-quality` | F1, higher is better | 1 | 1 | 3 of 3 | 5 |
| `energy-saver` | cost a year, lower is better | 9,423 | 9,423 | 3 of 3 | 71 |
| `incident-finder` | right service, higher is better | 1 | 1 | 3 of 3 | 6 |
| `experiment-analyst` | comparisons right, higher is better | 1 | 1 | 3 of 3 | 20 |
| `site-planner` | average km, lower is better | 13.96 | 13.96 | 3 of 3 | 43 |
| `spending-review` | F1, higher is better | 1 | 1 | 3 of 3 | 15 |

At this size the model alone is as good for eight of the eleven. It was never
ahead in a case where both kept the rules. The solvers took less than a second
each.

The third stock case went to the model. The solver's levels met 91.7% of demand
there over 400 simulated quarters, below the 95% asked for, although its own test
on past sales had passed. The model's levels met the target. In the first stock
case the model used up its 64,000 tokens before it answered. The averages leave
both cases out.

The cases are small: a week for 7 people, 10 stops, 14 tasks, 20 villages. Larger
ones were only tried for `document-audit`. Three cases each are too few to tell
small differences apart.

## One agent and several

The server got the same jobs about invented sales files three ways: whole to one
agent, to the swarm as it is, and to the swarm with the wish to split. Each job
asks for four numbers. In `apart` each comes from a file of its own, in `chained`
each needs the one before, and in `joined` each needs all four files. The agents
used Claude Haiku 5.5 and a terminal. Five jobs of each kind, with
`tools/compare_one_agent_with_several.py`. `one-agent-and-several.json` has every
run.

| job | given to | right answers | agents that worked | tokens | seconds |
|---|---|---|---|---|---|
| apart | one agent | 20 of 20 | 1 | 10,535 | 14.6 |
| apart | the swarm, its own choice | 16 of 20 | 2.2 | 19,147 | 17.5 |
| apart | the swarm, asked to split | 20 of 20 | 3.4 | 31,005 | 20.3 |
| chained | one agent | 20 of 20 | 1 | 8,866 | 12.6 |
| chained | the swarm, its own choice | 20 of 20 | 1 | 11,408 | 14.3 |
| chained | the swarm, asked to split | 20 of 20 | 1.2 | 15,015 | 18.2 |
| joined | one agent | 20 of 20 | 1 | 9,884 | 14.5 |
| joined | the swarm, its own choice | 20 of 20 | 1 | 11,335 | 16.8 |
| joined | the swarm, asked to split | 20 of 20 | 1.2 | 16,839 | 20.6 |

For jobs this short, one agent is the cheapest and the fastest. Splitting the
separate files between agents took three times the tokens and did not save
time, since each agent has to look at its file and have its work checked.
The four wrong answers are one run in which the swarm had kept to one agent. It
left out a filter, and its report said that the numbers were not the ones asked for.
Jobs that take an agent many minutes were not tried, and those are where
working side by side could pay off.

An earlier run found a bug in the server. When an agent wrote a script of
several lines, only the first line reached the terminal, which had cut short 51
of 160 commands. These results are from after the fix. A second run was discarded
because one question could be read two ways.

`"one_agent": true` in `POST /api/objectives` gives a job to one agent.
