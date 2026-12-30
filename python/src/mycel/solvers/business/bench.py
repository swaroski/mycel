from __future__ import annotations

import csv
import math
import tempfile
import time
from pathlib import Path

import numpy as np
from scipy.stats import norm

from mycel.core import Problem, Solver

ABOUT = "eight invented businesses with one income and one cost, 10,000 runs each, for which the chance of running out of cash can be worked out exactly by numerical integration. A plan with one figure for each line says that none of them runs out."
INCOME, COST = 50_000.0, 48_000.0
# Cash at the start, months, and as shares of the amount: how unsure the level of the income is, and how much both swing.
SETUPS = {
    "swings, thin": (20_000, 12, 0.0, 0.10), "swings, safe": (60_000, 12, 0.0, 0.10), "level, thin": (20_000, 12, 0.08, 0.0), "level, safe": (60_000, 12, 0.08, 0.0),
    "both, thin": (20_000, 12, 0.08, 0.10), "both, safe": (60_000, 12, 0.08, 0.10), "both, 3 months": (20_000, 3, 0.08, 0.10), "both, 3 years": (90_000, 36, 0.05, 0.08),
}
AT_ONCE = 2


def cases(quick: bool) -> list[str]:
    return ["both, thin"] if quick else list(SETUPS)


def exact(cash: float, months: int, level: float, swing: float) -> float:
    """The chance that a sum of normal steps, whose mean is itself normal, is below zero at the end of some month."""
    points, weights = (np.array([0.0]), np.array([1.0])) if not level else np.polynomial.hermite_e.hermegauss(80)
    if not swing:
        return float(norm.cdf(-(cash / months + INCOME - COST) / (level * INCOME)))
    total = 0.0
    for z, weight in zip(points, weights / weights.sum()):
        income = INCOME * (1 + level * z)
        mean, sd = income - COST, swing * math.hypot(income, COST)
        top = cash + max(0.0, mean * months) + 9 * sd * math.sqrt(months)
        grid = np.linspace(0, top, 1201)
        # The density of the runs that are still above zero, one month after the other.
        step, trapezoid = norm.pdf(grid[:, None] - grid[None, :], mean, sd), np.full(1201, grid[1])
        trapezoid[[0, -1]] /= 2
        alive = norm.pdf(grid, cash + mean, sd)
        for _ in range(months - 1):
            alive = step @ (alive * trapezoid)
        total += weight * (1 - float(alive @ trapezoid))
    return total


def run(case: str) -> dict:
    cash, months, level, swing = SETUPS[case]
    tenth = 1.2815515655446004 * level * INCOME
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "flows.csv"
        with path.open("w", newline="") as out:
            csv.writer(out).writerows([("name", "kind", "amount", "low", "high", "swing"), ("Sales", "income", INCOME, INCOME - tenth, INCOME + tenth, swing), ("Costs", "cost", COST, COST, COST, swing)])
        began = time.perf_counter()
        r = Solver.load("business-simulator").solve(Problem(datasets={"flows": str(path)}, parameters={"cash": cash, "first": "2026-01", "months": months}))
        seconds = time.perf_counter() - began
    truth = exact(cash, months, level, swing)
    return {"status": r.status, "chance": round(r.metrics["risk"], 4), "exact": round(truth, 4), "off_by": round(abs(r.metrics["risk"] - truth), 4), "seconds": round(seconds, 1)}


def summary(rows: list[dict]) -> dict:
    return {"all_checks_passed": all(r["status"] == "solved" for r in rows), "largest_error": max(r["off_by"] for r in rows), "average_error": round(sum(r["off_by"] for r in rows) / len(rows), 4)}
