from __future__ import annotations

import csv
import random
import tempfile
import time
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "Invented companies of 12 roles over 24 months whose work grows, comes in seasons, or ends after some months. The rule to compare with opens a post once hours are missing. No real company's figures were used."
MONTHS, ROLES, COMPANIES = 24, 12, 20


def company(kind: str, seed: int) -> tuple[list[tuple], list[tuple], list[tuple]]:
    r, work, roles, leaving = random.Random(f"{kind} {seed}"), [], [], []
    for n in range(ROLES):
        name, people, each = f"role {n}", r.randint(1, 15), r.choice((80, 120, 140))
        pay = r.randint(3000, 7000)
        # Having an hour covered costs 1.1 to 2 times what an hour of one's own costs.
        roles.append((name, people, each, pay, round(pay / each * r.uniform(1.1, 2), 2), r.randint(0, 8000), r.randint(1, 5), r.choice((0.5, 0.75, 1))))
        start, size, turn = people * each * r.uniform(0.9, 1.05), r.uniform(0.1, 0.5), r.randint(8, 16)
        for k in range(MONTHS):
            more = {"growing": size * k / MONTHS, "seasonal": size * ((k + n) % 12 < 4), "a project that ends": size * (4 <= k < turn)}[kind]
            work.append((name, f"{2027 + k // 12}-{k % 12 + 1:02d}-01", round(start * (1 + more) * r.uniform(0.97, 1.03))))
        if people > 2 and r.random() < 0.4:
            leaving.append((name, f"2027-{r.randint(2, 12):02d}-01", 1))
    return work, roles, leaving or [("role 0", "2027-06-01", 0)]


def cases(quick: bool) -> list[str]:
    return ["growing"] if quick else ["growing", "seasonal", "a project that ends"]


def run(case: str) -> dict:
    began, solver, got = time.perf_counter(), Solver.load("hiring-planner"), {"solved": 0, "cost": 0.0, "cost_of_the_rule": 0.0, "cost_without_hiring": 0.0, "posts": 0, "posts_of_the_rule": 0}
    for seed in range(COMPANIES):
        heads = {"work": ("role", "month", "hours"), "roles": ("role", "people", "hours_each", "monthly_cost", "cover_cost", "hire_cost", "months_to_fill", "first_month"), "leaving": ("role", "month", "people")}
        with tempfile.TemporaryDirectory() as folder:
            for (name, head), rows in zip(heads.items(), company(case, seed), strict=True):
                with open(Path(folder) / f"{name}.csv", "w", newline="") as f:
                    csv.writer(f).writerows([head, *rows])
            told = solver.solve(Problem(datasets={n: str(Path(folder) / f"{n}.csv") for n in heads}))
        got["solved"] += told.status == "solved"
        for key, value in {"cost": told.metrics["cost"], "cost_of_the_rule": told.baseline["cost"], "cost_without_hiring": told.metrics["cost_without"], "posts": told.metrics["posts"], "posts_of_the_rule": told.baseline["posts"]}.items():
            got[key] += value
    return {"companies": COMPANIES, **{k: round(v) for k, v in got.items()}, "seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    return {
        "proven_cheapest": f"{sum(r['solved'] for r in rows)} of {sum(r['companies'] for r in rows)}",
        **{f"{r['case']}, cheaper than hiring when it is short": f"{1 - r['cost'] / r['cost_of_the_rule']:.0%}" for r in rows},
        **{f"{r['case']}, cheaper than no hiring": f"{1 - r['cost'] / r['cost_without_hiring']:.0%}" for r in rows},
    }
