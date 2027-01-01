from __future__ import annotations

from mycel.bench import KNAPSACKS, knapsack, near_best, solve_rows

ABOUT = "knapsack problems made to be hard, with published best answers (Jooken, Leyman and De Causmaecker, 2022, 400 items each), turned round: every item is a measure that costs its value and saves its weight in tonnes, and what the knapsack leaves out is the cheapest way to the target. This tests the choice for one year. It has no budgets by year and no measures that need others."
AT_ONCE = 2


def cases(quick: bool) -> list[str]:
    return list(KNAPSACKS)[: 2 if quick else None]


def run(case: str) -> dict:
    items, room, best = knapsack(case)
    least = sum(v for v, _ in items) - best
    measures = [{"measure": f"m{i}", "cost": v, "tonnes": w, "years": 1} for i, (v, w) in enumerate(items)]
    r, seconds = solve_rows("carbon-optimizer", {"measures": measures}, [f"tonnes >= {sum(w for _, w in items) - room}"])
    cost = r.metrics.get("total_cost")
    return {"status": r.status, "cost": cost, "published_best": least, "gap": round(cost / least - 1, 9) if cost else 1.0, "cheapest_tonne_first": r.baseline.get("total_cost"), "proven": r.metrics.get("proven_optimal"), "seconds": seconds}


summary = near_best
