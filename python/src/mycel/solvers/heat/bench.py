from __future__ import annotations

from mycel.bench import KNAPSACKS, knapsack, near_best, solve_rows

ABOUT = "knapsack problems made to be hard, with published best answers (Jooken, Leyman and De Causmaecker, 2022, 400 items each). Every item is a district with one measure, the people in it are the item's value and the cost is its weight. This tests the choice under a budget. It says nothing about how well a measure cools a real city."
AT_ONCE = 2


def cases(quick: bool) -> list[str]:
    return list(KNAPSACKS)[: 2 if quick else None]


def run(case: str) -> dict:
    items, room, best = knapsack(case)
    districts = [{"district": f"d{i}", "people": v, "vulnerable": 0, "heat": 1} for i, (v, _) in enumerate(items)]
    measures = [{"measure": "trees", "cost": w, "cooling": 1, "district": f"d{i}", "most": 1} for i, (_, w) in enumerate(items)]
    r, seconds = solve_rows("urban-heat-analyzer", {"districts": districts, "measures": measures}, [f"budget <= {room}"])
    value = lambda m: round(m.get("relief_all") or 0)  # noqa: E731
    return {"status": r.status, "found": value(r.metrics), "published_best": best, "gap": round(1 - value(r.metrics) / best, 9), "hottest_first": value(r.baseline), "proven": r.metrics.get("proven_optimal"), "seconds": seconds}


summary = near_best
