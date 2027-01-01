from __future__ import annotations

import datetime

from mycel.bench import near_best, small_knapsack, solve_rows

ABOUT = "seven small knapsack problems with published best answers (Burkardt, KNAPSACK_01, 5 to 15 items). Every item is a topic, its weight is the hours and its value the marks, and the days give as many hours as the knapsack holds. There are no reviews and no topics that build on others, so this tests only which topics are taken."
AT_ONCE = 3


def cases(quick: bool) -> list[str]:
    return [f"p0{i}" for i in range(1, 4 if quick else 8)]


def run(case: str) -> dict:
    items, room, best = small_knapsack(case)
    start = datetime.date(2026, 1, 1)
    days = [{"date": start + datetime.timedelta(i), "hours": min(10, room - 10 * i)} for i in range(-(-room // 10))]
    r, seconds = solve_rows("education-planner", {"topics": [{"topic": f"t{i}", "hours": h, "value": v} for i, (v, h) in enumerate(items)], "days": days}, parameters={"gaps": []})
    found = r.metrics.get("value") or 0
    return {"status": r.status, "topics": len(items), "hours": room, "found": found, "published_best": best, "gap": round(1 - found / best, 9), "most_value_per_hour": r.baseline.get("value"), "seconds": seconds}


summary = near_best
