from __future__ import annotations

import csv
import datetime as dt
import random
import tempfile
import time
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "Invented shops with 8 campaigns over 26 weeks, whose true answer to spend is known. Each plan is paid out on the true curves. No real ad account was used."
KINDS = {"lively": (0.35, 0.05), "steady": (0.08, 0.05), "noisy": (0.35, 0.25), "few orders": (0.35, 0.05)}


def shop(kind: str, seed: int, weeks: int = 26) -> tuple[list[tuple], list[tuple], dict[str, tuple[float, float, float]]]:
    r, rows, about, truth = random.Random(f"{kind} {seed}"), [("date", "campaign", "spend", "conversions")], [("campaign", "value")], {}
    moves, noise = KINDS[kind]
    for n in range(8):
        name, b, usual, value = f"campaign {n}", r.uniform(0.4, 0.9), r.uniform(200, 3000), round(r.uniform(15, 120), 2)
        # From losing money to earning three times what it costs.
        a = usual ** (1 - b) * r.uniform(0.6, 3) / value
        if kind == "few orders":
            a, value = a / 8, value * 8
        truth[name] = a, b, value
        about.append((name, value))
        for w in range(weeks):
            spend = usual * r.uniform(1 - moves, 1 + moves)
            wanted = a * spend**b * r.gauss(1, noise)
            rows.append((dt.date(2026, 1, 4) + dt.timedelta(7 * w), name, round(spend, 2), max(0, round(r.gauss(wanted, max(wanted, 0) ** 0.5)))))
    return rows, about, truth


def cases(quick: bool) -> list[str]:
    return ["lively"] if quick else list(KINDS)


def run(case: str) -> dict:
    began, solver, n = time.perf_counter(), Solver.load("campaign-budget"), 20
    got = {"shops": n, "pass_every_check": 0, "gain": 0.0, "rule_gain": 0.0, "best_gain": 0.0, "told_gain": 0.0, "better_than_now": 0, "called_worth_it": 0, "worth_it_and_true": 0, "in_range": 0}
    for seed in range(n):
        rows, about, truth = shop(case, seed)
        with tempfile.TemporaryDirectory() as folder:
            for name, table in (("results", rows), ("campaigns", about)):
                with (Path(folder) / f"{name}.csv").open("w", newline="") as f:
                    csv.writer(f).writerows(table)
            problem = Problem(datasets={k: str(Path(folder) / f"{k}.csv") for k in ("results", "campaigns")})
            told = solver.solve(problem)
            data = solver.prepare(problem, solver.Params())
            rule = {p["campaign"]: p["plan"] for p in solver.baseline(data).solution["plan"]}
        model = __import__(f"{type(solver).__module__.rsplit('.', 1)[0]}.model", fromlist=["model"])
        true = lambda spend: sum(truth[c][2] * truth[c][0] * s ** truth[c][1] - s for c, s in spend.items())  # noqa: E731, B023
        now, m = true(data.now), told.metrics
        best = true(model.divide({c: model.Curve(a, b) for c, (a, b, _) in truth.items()}, {c: v for c, (_, _, v) in truth.items()}, data.least, data.most, data.budget))
        gain = true({p["campaign"]: p["plan"] for p in told.solution["plan"]}) - now
        got["pass_every_check"] += told.status == "solved"
        for k, v in (("gain", gain), ("rule_gain", true(rule) - now), ("best_gain", best - now), ("told_gain", m["gain"])):
            got[k] += v
        got["better_than_now"] += gain > 0
        got["called_worth_it"] += m["gain_low"] > 0
        got["worth_it_and_true"] += m["gain_low"] > 0 and gain > 0
        got["in_range"] += m["gain_low"] <= gain <= m["gain_high"]
    return {k: round(v, 0) if isinstance(v, float) else v for k, v in got.items()} | {"seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    total = lambda k: sum(r[k] for r in rows)  # noqa: E731
    return {
        "shops_that_pass_every_check": f"{total('pass_every_check')} of {total('shops')}", "share_of_the_best_gain": round(total("gain") / total("best_gain"), 3), "share_by_the_usual_rule": round(total("rule_gain") / total("best_gain"), 3),
        "told_gain_for_each_real_one": round(total("told_gain") / total("gain"), 3), "called_worth_it_and_was": f"{total('worth_it_and_true')} of {total('called_worth_it')}", "gain_in_its_range": f"{total('in_range')} of {total('shops')}",
    }
