from __future__ import annotations

import csv
import datetime as dt
import tempfile
import time
from pathlib import Path

import numpy as np

from mycel.core import Problem, Solver

ABOUT = "invented markets of 200 items over 104 weeks in which the true effect of the price is known. In the last kind the shop raises prices when demand is high, which breaks the method's main assumption. Gains are judged by the true demand, against today's prices and against the best price within the same limits."
KINDS = {"calm": {}, "demand drifts": {"drift": 0.7}, "few sales": {"units": 4.0}, "price moved once": {"moves": 0.0}, "no effect at all": {"elastic": 0.0}, "price follows demand": {"drift": 0.7, "follow": 0.5}}
ITEMS, WEEKS, CHANGE = 200, 104, 0.1
AT_ONCE = 2


def cases(quick: bool) -> list[str]:
    return list(KINDS)[:2] if quick else list(KINDS)


def run(case: str) -> dict:
    k, r, began = KINDS[case], np.random.default_rng(17), time.perf_counter()
    history, items, truth = [], [], []
    for i in range(ITEMS):
        base, elastic = round(float(r.uniform(2, 20)), 2), k.get("elastic", float(-r.uniform(1.2, 4)))
        cost, size = round(base * float(r.uniform(0.4, 0.75)), 2), k.get("units", 1.0) * (1 if "units" in k else float(r.uniform(30, 300)))
        price, state, keep = base, 0.0, k.get("drift", 0.2)
        for t in range(WEEKS):
            state = keep * state + float(r.normal(0, 0.1))
            if t and r.random() < k.get("moves", 0.2) or k.get("moves") == 0.0 and t == 60:
                price = round(base * float(np.exp(r.choice([-0.15, -0.1, -0.05, 0, 0, 0.05, 0.1]) + k.get("follow", 0) * state)), 2)
            real = size * float(np.exp(state))
            history.append(((dt.date(2024, 1, 1) + dt.timedelta(7 * t)).isoformat(), f"i{i:03d}", price, int(r.poisson(real * (price / base) ** elastic))))
        items.append((f"i{i:03d}", cost))
        truth.append((size, base, elastic, cost))
    with tempfile.TemporaryDirectory() as folder:
        for name, head, rows in (("history", ("date", "item", "price", "units"), history), ("items", ("item", "cost"), items)):
            with (Path(folder) / f"{name}.csv").open("w", newline="") as out:
                csv.writer(out).writerows([head, *rows])
        result = Solver.load("pricing-optimizer").solve(Problem(datasets={n: str(Path(folder) / f"{n}.csv") for n in ("history", "items")}, constraints=[f"change <= {CHANGE}"], parameters={"price_step": 0.01}))
    held = shown = known = 0
    now = got = best = 0.0
    for (size, base, elastic, cost), p, e in zip(truth, result.solution["prices"], result.solution["effects"]):
        earns = lambda q: (q - cost) * size * (q / base) ** elastic  # noqa: B023, E731
        shown += e["low"] is not None
        held += e["low"] is not None and e["low"] <= elastic <= e["high"]
        known += e["effect"] == "known"
        now, got = now + earns(p["price_now"]), got + earns(p["price"])
        reach = np.linspace(max(e["lowest_price"], p["price_now"] * (1 - CHANGE)), min(e["highest_price"], p["price_now"] * (1 + CHANGE)), 200)
        best += float(max(earns(reach).max(), earns(p["price_now"])))
    return {
        "status": result.status, "effect_claimed": f"{known} of {ITEMS}", "interval_holds_the_truth": round(held / shown, 3) if shown else None, "said_profit": f"{result.metrics['profit'] / result.metrics['profit_now'] - 1:+.1%}",
        "true_profit": f"{got / now - 1:+.1%}", "best_possible": f"{best / now - 1:+.1%}", "seconds": round(time.perf_counter() - began, 1),
    }


def summary(rows: list[dict]) -> dict:
    return {f"{r['case']}, true gain of the best possible": f"{r['true_profit']} of {r['best_possible']}" for r in rows} | {"all_checks_passed": all(r["status"] == "solved" for r in rows)}
