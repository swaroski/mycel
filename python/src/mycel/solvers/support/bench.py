from __future__ import annotations

from mycel.bench import near_best, small_knapsack, solve_rows

ABOUT = "eight small knapsack problems with published best answers (Burkardt, KNAPSACK_01, 5 to 24 items). Every item is a programme that can run in one place with one person, its effect is the item's value and its setup the weight. The effects are taken as certain, so this tests the choice under a budget and not the odds the solver gives."
AT_ONCE = 3


def cases(quick: bool) -> list[str]:
    return [f"p0{i}" for i in range(1, 4 if quick else 9)]


def run(case: str) -> dict:
    items, room, best = small_knapsack(case)
    names = [f"p{i}" for i in range(len(items))]
    programmes = [{"programme": n, "effect": v, "low": v, "high": v, "cost": 1, "setup": w - 1} for n, (v, w) in zip(names, items)]
    places = [{"place": f"in {n}", "people": 1, "income": 1000, "without": ";".join(m for m in names if m != n)} for n in names]
    r, seconds = solve_rows("poverty-intervention", {"programmes": programmes, "places": places}, [f"budget <= {room}"], {"place_variation": 0})
    value = lambda m: round(m.get("benefit") or 0)  # noqa: E731
    return {"status": r.status, "programmes": len(items), "found": value(r.metrics), "published_best": best, "gap": round(1 - value(r.metrics) / best, 9), "down_the_list": value(r.baseline), "seconds": seconds}


summary = near_best
