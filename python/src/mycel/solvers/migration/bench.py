from __future__ import annotations

import csv
import random
import tempfile
import time

from mycel.core import Problem, Solver

ABOUT = "invented landscapes of 10 to 80 systems, each linked with others near it. It compares the cost of the bridges with moving whatever is ready as soon as possible, and says how often the optimizer proved the plan to be the best. Lower is better."
SIZES = (10, 15, 25, 50, 80)
SECONDS, AT_ONCE = 40, 2


def cases(quick: bool) -> list[str]:
    return [f"{n} systems, set {i}" for n in SIZES[: 1 if quick else None] for i in (1, 2, 3)]


def run(case: str) -> dict:
    rng, began, n = random.Random(case), time.perf_counter(), int(case.split()[0])
    systems = [(f"s{i}", f"team {i % 3}", rng.randint(3, 20), rng.randint(1, 5), rng.randint(1, 6)) for i in range(n)]
    pairs = sorted({tuple(sorted(rng.sample(range(max(0, i - 6), i + 1), 2))) for i in range(1, n) for _ in range(2)})
    links = [(f"s{b}", f"s{a}", rng.choice(["", "", "", "first"]), rng.choice([1, 1, 2, 5])) for a, b in pairs]
    with tempfile.TemporaryDirectory() as folder:
        rows = {
            "systems": [("system", "team", "days", "risk", "back_hours"), *systems], "links": [("system", "needs", "rule", "cost"), *links],
            "teams": [("team", "days_per_week"), *((f"team {k}", round(n / 1.8)) for k in range(3))], "freezes": [("from", "to"), ("2027-02-15", "2027-02-26"), ("2027-04-05", "2027-04-09")],
        }
        for role, table in rows.items():
            with open(f"{folder}/{role}.csv", "w", newline="") as f:
                csv.writer(f).writerows(table)
        r = Solver.load("migration-planner").solve(Problem(datasets={k: f"{folder}/{k}.csv" for k in rows}, constraints=[f"risk <= {max(12, n // 2)}"], parameters={"start": "2027-01-04"}), time_limit=SECONDS)
    m = r.metrics
    return {"status": r.status, "links": len(links), "bridge_cost": m["bridge_cost"], "as_soon_as_possible": r.baseline["bridge_cost"], "weeks": m["weeks"], "weeks_as_soon_as_possible": r.baseline["weeks"], "proven": m["proven_optimal"], "seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    return {
        "plans_that_pass_every_check": f"{sum(r['status'] == 'solved' for r in rows)} of {len(rows)}", "proven_best": f"{sum(r['proven'] for r in rows)} of {len(rows)}",
        "bridge_cost_saved": round(1 - sum(r["bridge_cost"] for r in rows) / sum(r["as_soon_as_possible"] for r in rows), 4),
        "weeks_longer_on_average": round(sum(r["weeks"] - r["weeks_as_soon_as_possible"] for r in rows) / len(rows), 1),
    }
