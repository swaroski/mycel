from __future__ import annotations

import csv
import datetime as dt
import random
import tempfile
import time
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "Invented shops with 40 products that all look profitable in the price list. In each, six were made to lose money through discounts, returns or the cost of sending, and two come back too often. No real sales were used."
START = dt.date(2026, 1, 1)


def shop(size: int, seed: int) -> tuple[dict[str, list[tuple]], dict[str, str], set[str]]:
    """The files, the losing products with the cause, and those that come back too often."""
    r = random.Random(f"{size} {seed}")
    names = [f"product {n}" for n in range(40)]
    losing = dict(zip(r.sample(names, 6), ["the discounts", "the returns", "the cost of sending it"] * 2, strict=True))
    sales, costs, returns = [], [], []
    for name in names:
        price = r.choice((20, 45, 90, 240))
        why = losing.get(name)
        costs.append((name, round(price * 0.6, 2), round(price * (0.48 if why == "the cost of sending it" else 0.05), 2), round(price * 0.1, 2)))
        for n in range(size):
            units = r.randint(1, 4)
            off = 0.45 if why == "the discounts" else r.choice((0, 0, 0.05))
            sales.append((START + dt.timedelta(r.randint(0, 364)), name, units, price, round(units * price * off, 2)))
            back = sum(r.random() < 0.02 for _ in range(units)) if why != "the returns" else (units if n % 5 < 3 else 0)
            if back:
                returns.append((START + dt.timedelta(r.randint(0, 364)), name, back, round(back * price * (1 - off), 2), 0 if why == "the returns" else back))
    return {"sales": [("date", "product", "quantity", "price", "discount"), *sales], "costs": [("product", "unit_cost", "handling", "return_cost"), *costs], "returns": [("date", "product", "quantity", "refund", "resold"), *returns]}, losing, {k for k, w in losing.items() if w == "the returns"}


def cases(quick: bool) -> list[str]:
    return ["60 sales each"] if quick else ["15 sales each", "60 sales each", "200 sales each"]


def run(case: str) -> dict:
    began, solver, shops = time.perf_counter(), Solver.load("profit-finder"), 20
    got = {"solved": 0, "losing": 0, "found": 0, "with_the_right_cause": 0, "wrongly_named": 0, "come_back": 0, "come_back_found": 0, "come_back_wrongly": 0, "price_list_found": 0}
    for seed in range(shops):
        files, losing, back = shop(int(case.split()[0]), seed)
        with tempfile.TemporaryDirectory() as folder:
            for name, rows in files.items():
                with open(Path(folder) / f"{name}.csv", "w", newline="") as f:
                    csv.writer(f).writerows(rows)
            problem = Problem(datasets={n: str(Path(folder) / f"{n}.csv") for n in files})
            told = solver.solve(problem)
            simple = solver.baseline(solver.prepare(problem, solver.Params())).solution["losses"]
        found, often = {x["product"]: x["because"] for x in told.solution["losses"]}, {x["product"] for x in told.solution["returned"]}
        got["solved"] += told.status == "solved"
        got["losing"] += len(losing)
        got["found"] += len(set(found) & set(losing))
        got["with_the_right_cause"] += sum(found.get(k) == w for k, w in losing.items())
        got["wrongly_named"] += len(set(found) - set(losing))
        got["come_back"] += len(back)
        got["come_back_found"] += len(back & often)
        got["come_back_wrongly"] += len(often - back)
        got["price_list_found"] += sum(x["product"] in losing for x in simple)
    return {"shops": shops, **got, "seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    total = lambda k: sum(r[k] for r in rows)  # noqa: E731
    return {
        "shops_that_pass_every_check": f"{total('solved')} of {total('shops')}", "losing_products_found": f"{total('found')} of {total('losing')}", "with_the_right_cause": f"{total('with_the_right_cause')} of {total('losing')}",
        "wrongly_named": total("wrongly_named"), "products_that_come_back_found": f"{total('come_back_found')} of {total('come_back')}", "price_list_finds": f"{total('price_list_found')} of {total('losing')}",
    }
