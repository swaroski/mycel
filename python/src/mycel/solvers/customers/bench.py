from __future__ import annotations

import csv
import datetime as dt
import random
import tempfile
import time
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "Invented shops with 200 customers over two years. Each customer buys at a rhythm of their own, and a fifth leave for good on a known day. No real customers were used."
START, DAYS = dt.date(2025, 1, 1), 730
# How evenly customers buy: the shape of a gamma distribution, 1 being pure chance.
KINDS = {"steady": 12.0, "usual": 4.0, "irregular": 1.5}


def orders(kind: str, seed: int) -> tuple[list[tuple], dict[str, int]]:
    """Rows, and the day on which each customer who left made their last order."""
    r, rows, left = random.Random(f"{kind} {seed}"), [], {}
    for n in range(200):
        name, gap, size = f"customer {n}", r.choice((7, 14, 30, 45, 60)), r.choice((40, 150, 600))
        stop = r.randint(200, DAYS - 1) if r.random() < 0.2 else DAYS
        day, last = r.randint(0, 120), None
        while day < stop:
            rows.append((START + dt.timedelta(day), name, round(size * r.uniform(0.6, 1.4), 2)))
            last, day = day, day + max(1, round(r.gammavariate(KINDS[kind], gap / KINDS[kind])))
        if stop < DAYS and last is not None and day < DAYS:
            left[name] = last
    return rows, left


def cases(quick: bool) -> list[str]:
    return ["usual"] if quick else list(KINDS)


def run(case: str) -> dict:
    began, solver, shops = time.perf_counter(), Solver.load("customer-watch"), 20
    got = {"solved": 0, "left": 0, "called": 0, "right": 0, "rule_called": 0, "rule_right": 0}
    for seed in range(shops):
        rows, left = orders(case, seed)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "orders.csv"
            with path.open("w", newline="") as f:
                csv.writer(f).writerows([("date", "customer", "amount"), *rows])
            problem = Problem(datasets={"orders": str(path)})
            told = solver.solve(problem)
            rule = solver.baseline(solver.prepare(problem, solver.Params())).solution["quiet"]
        got["solved"] += told.status == "solved"
        got["left"] += len(left)
        for key, listed in (("", told.solution["quiet"]), ("rule_", rule)):
            got[f"{key}called"] += len(listed)
            got[f"{key}right"] += sum(x["customer"] in left for x in listed)
    return {"shops": shops, **got, "seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    total = lambda k: sum(r[k] for r in rows)  # noqa: E731
    return {
        "shops_that_pass_every_check": f"{total('solved')} of {total('shops')}", "customers_who_left_found": f"{total('right')} of {total('left')}", "wrongly_called_quiet": total("called") - total("right"),
        "ninety_day_rule_found": f"{total('rule_right')} of {total('left')}", "ninety_day_rule_wrongly": total("rule_called") - total("rule_right"),
    }
