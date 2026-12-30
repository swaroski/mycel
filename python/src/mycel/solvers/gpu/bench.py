from __future__ import annotations

import csv
import random
import tempfile
import time

from mycel.core import Problem, Solver

ABOUT = "invented sets of 10 to 120 jobs of 1 to 8 GPUs over two to seven days, on three types of rented servers. It compares the bill with starting the most urgent job first, and with the least that the optimizer says any plan can cost. Lower is better."
SIZES = {10: 48, 20: 72, 40: 96, 120: 168}
SECONDS, AT_ONCE = 30, 2


def cases(quick: bool) -> list[str]:
    return [f"{n} jobs, set {i}" for n in list(SIZES)[: 1 if quick else None] for i in (1, 2, 3)]


def run(case: str) -> dict:
    rng, began, n = random.Random(case), time.perf_counter(), int(case.split()[0])
    jobs = []
    for i in range(n):
        hours, first = round(min(24.0, max(1.0, rng.lognormvariate(1.7, 0.8))), 1), rng.randint(0, SIZES[n] // 2)
        jobs.append((f"j{i}", rng.choice([1, 1, 1, 2, 2, 4, 8]), rng.choice([16, 16, 24, 40, 70]), hours, min(SIZES[n], first + round(hours * rng.uniform(1.2, 4)) + 1), first))
        if jobs[-1][4] - first < hours + 1:
            jobs[-1] = (*jobs[-1][:5], max(0, int(jobs[-1][4] - hours - 1)))
    with tempfile.TemporaryDirectory() as folder:
        files = {k: f"{folder}/{k}.csv" for k in ("jobs", "servers")}
        rows = {"jobs": [("job", "gpus", "memory", "hours", "deadline", "earliest"), *jobs], "servers": [("server", "gpus", "memory", "price", "speed"), ("one", 1, 24, 0.9, 0.8), ("four", 4, 48, 5.2, 1), ("eight", 8, 80, 17.6, 1.7)]}
        for role, table in rows.items():
            with open(files[role], "w", newline="") as f:
                csv.writer(f).writerows(table)
        r = Solver.load("gpu-planner").solve(Problem(datasets=files), time_limit=SECONDS)
    m, least = r.metrics, r.metrics["least_possible"]
    return {"status": r.status, "cost": m["cost"], "urgent_first": r.baseline["cost"], "least_possible": least, "above_least": round(m["cost"] / least - 1, 4), "proven": m["proven_optimal"], "seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    return {
        "plans_that_pass_every_check": f"{sum(r['status'] == 'solved' for r in rows)} of {len(rows)}", "proven_cheapest": f"{sum(r['proven'] for r in rows)} of {len(rows)}",
        "mean_above_least": round(sum(r["above_least"] for r in rows) / len(rows), 4), "worst_above_least": max(r["above_least"] for r in rows),
        "saved_against_urgent_first": round(1 - sum(r["cost"] for r in rows) / sum(r["urgent_first"] for r in rows), 4),
    }
