"""Judges the plan from the files. It imports nothing from the solver."""

from __future__ import annotations

import csv
import datetime as dt
from collections import defaultdict
from typing import Any

from mycel.core import Check, Problem


def _rows(path: str | None) -> list[dict[str, str]]:
    if not path:
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _n(raw: str | None) -> float:
    return float((raw or "0").replace(",", "").strip("$£€ ") or 0)


def _check(name: str, wrong: list[str], fine: str, kind: str = "independent") -> Check:
    return Check(name=name, kind=kind, passed=not wrong, detail="; ".join(wrong[:3]) + (f" and {len(wrong) - 3} more" if len(wrong) > 3 else "") if wrong else fine)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    rows, about = _rows(problem.datasets["results"]), {r["campaign"]: r for r in _rows(problem.datasets.get("campaigns"))}
    last = max(dt.date.fromisoformat(r["date"][:10]) for r in rows)
    recent: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    eight: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for r in rows:
        age = (last - dt.date.fromisoformat(r["date"][:10])).days
        if age < 28:
            recent[r["campaign"]][0] += _n(r["spend"])
            recent[r["campaign"]][1] += _n(r["conversions"])
        if age < 56:
            eight[r["campaign"]][0] += _n(r.get("revenue"))
            eight[r["campaign"]][1] += _n(r["conversions"])
    now = {n: s / 4 for n, (s, _) in recent.items() if s > 0}
    value = {n: _n(about[n]["value"]) if about.get(n, {}).get("value") else eight[n][0] / eight[n][1] if eight[n][1] else 0.0 for n in now}
    near = lambda a, b: abs(a - b) <= 0.02 + 1e-6 * abs(b)  # noqa: E731
    # What cannot be delivered earns nothing from now on.
    worth = {n: 0.0 if about.get(n, {}).get("stock") and _n(about[n]["stock"]) == 0 else v for n, v in value.items()}
    plan = {p["campaign"]: p for p in solution["plan"]}

    limit = next((c.value for c in problem.limits() if c.name == "budget"), sum(now.values()))
    wrong = [f"{n} is {'not running' if n in plan else 'left out'}" for n in sorted(set(plan) ^ set(now))]
    if (spent := sum(p["plan"] for p in plan.values())) > limit + 0.01 * len(plan) + 1e-6 * limit:
        wrong.append(f"the plan spends {spent:,.2f}, and the budget is {limit:,.2f}")
    bounds = {}
    for n in set(plan) & set(now):
        a, move = about.get(n, {}), params["change_percent"] / 100
        own = _n(a.get("least")), _n(a["most"]) if a.get("most") else float("inf")
        low, high = min(max(now[n] * (1 - move), own[0]), own[1]), max(min(now[n] * (1 + move), own[1]), own[0])
        if a.get("stock") and _n(a["stock"]) == 0:
            low = high = own[0]
        bounds[n] = low, high
        if not low - 0.01 <= plan[n]["plan"] <= high + 0.01:
            wrong.append(f"{n} gets {plan[n]['plan']:,.2f}, and may get {low:,.2f} to {high:,.2f}")
    checks = [_check("limits", wrong, f"{len(plan)} campaigns within the budget of {limit:,.2f} and their own limits", "constraint")]

    wrong = [f"{n} spends {now[n]:,.2f} a week today" for n in bounds if not near(plan[n]["now"], now[n])] + [f"a conversion of {n} earns {value[n]:,.2f}" for n in bounds if not near(plan[n]["value"], worth[n])]
    losing = {r["campaign"]: r for r in solution["losing"]}
    for n in now:
        loss = recent[n][0] - recent[n][1] * value[n]
        if (loss > 0) != (n in losing) and abs(loss) > 0.01 or n in losing and not near(losing[n]["loss"], loss):
            wrong.append(f"{n} {'lost' if loss > 0 else 'earned'} {abs(loss):,.2f}")
    short = {n for n in now if about.get(n, {}).get("stock") and (_n(about[n]["stock"]) == 0 or recent[n][1] and _n(about[n]["stock"]) / (recent[n][1] / 4) < params["weeks_of_stock"])}
    wrong += [f"the stock behind {n} is not as told" for n in sorted(short ^ {r["campaign"] for r in solution["unsellable"]})]
    checks.append(_check("past", wrong, f"spend and earnings of {len(now)} campaigns in the last four weeks added up again"))

    # Small moves of money on the curves, from any campaign to any other or out of the budget.
    wrong = []
    earns = lambda n, s: worth[n] * plan[n]["curve"][0] * max(s, 0.0) ** plan[n]["curve"][1] - s  # noqa: E731
    names, step = list(bounds), 0.005 * limit / max(1, len(bounds))
    for n in names:
        a, b = plan[n]["curve"]
        level = recent[n][1] / 4
        if not (0 < b < 1) or level >= 5 and not 0.4 < a * now[n] ** b / level < 2.5:
            wrong.append(f"the curve of {n} does not pass near its own results")
        if not near(plan[n]["profit_plan"], earns(n, plan[n]["plan"])) or not near(plan[n]["profit_now"], earns(n, now[n])):
            wrong.append(f"the profit of {n} does not follow from its curve")
    spare = limit - spent
    gives = {n: earns(n, plan[n]["plan"] - step) - earns(n, plan[n]["plan"]) for n in names if plan[n]["plan"] - step >= bounds[n][0]}
    takes = {n: earns(n, plan[n]["plan"] + step) - earns(n, plan[n]["plan"]) for n in names if plan[n]["plan"] + step <= bounds[n][1]}
    slack = 1e-4 * max(1.0, sum(abs(p["profit_now"]) for p in plan.values()))
    for a, lost in gives.items():
        if lost > slack:
            wrong.append(f"{a} would earn more with less")
        for b, won in takes.items():
            if a != b and lost + won > slack:
                wrong.append(f"moving {step:,.2f} from {a} to {b} earns {lost + won:,.2f} more")
    wrong += [f"{n} could take more of the budget" for n, won in takes.items() if spare >= step and won > slack]
    checks.append(_check("best", wrong, f"{len(gives) * len(takes)} moves of money tried, and none earns more"))

    low, high = solution["range"]
    test = solution["test"]
    checks.append(Check(name="unseen_weeks", kind="backtest", passed=test["curves"] <= max(0.5, 1.25 * test["average"]), required=False, detail=f"{test['curves']:.0%} off in four weeks the curves had not seen, a plain average {test['average']:.0%}"))
    wrong = [] if abs(solution["budget"] - limit) < 0.02 and solution["last_day"] == str(last) else [f"the budget is {limit:,.2f} a week up to {last}"]
    for n in names:
        (a, b), p = plan[n]["curve"], plan[n]
        if not (near(p["conversions_now"], a * now[n] ** b) and near(p["conversions_plan"], a * p["plan"] ** b) and near(p["least"], bounds[n][0]) and near(p["most"], bounds[n][1]) and abs(p["change"] - (p["plan"] / now[n] - 1)) < 1e-3 + 0.02 / now[n] and abs(p["gain"] - (p["profit_plan"] - p["profit_now"])) < 0.03):
            wrong.append(f"the figures of {n} do not agree with each other")
    earlier: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for r in rows:
        if 28 <= (last - dt.date.fromisoformat(r["date"][:10])).days < 56:
            earlier[r["campaign"]][0] += _n(r["spend"])
            earlier[r["campaign"]][1] += _n(r["conversions"])
    each = lambda pair: pair[0] / pair[1] if pair[1] else 0.0  # noqa: E731
    for x in solution["losing"]:
        n = x["campaign"]
        if not (near(x["spend"], recent[n][0]) and near(x["conversions"], recent[n][1]) and near(x["earned"], recent[n][1] * value.get(n, 0)) and near(x["cost_per_conversion"] or 0, each(recent[n])) and near(x["before"] or 0, each(earlier[n]))):
            wrong.append(f"what {n} lost is not added up right")
    for x in solution["unsellable"]:
        sells = recent[x["campaign"]][1] / 4
        if not (near(x["stock"], _n(about.get(x["campaign"], {}).get("stock"))) and near(x["sells_per_week"], sells) and near(x["spend"], now.get(x["campaign"], -1)) and abs(x["weeks_left"] - (x["stock"] / sells if sells else 0)) < 0.06):
            wrong.append(f"the stock behind {x['campaign']} is not as told")
    checks.append(_check("figures", wrong, "every other figure worked out again", "evidence"))

    sums = sum(p["gain"] for p in plan.values())
    honest = [] if low <= high and bool(solution["shift"]) == (low > 0) else ["the plan is called worth it where its range reaches below zero"]
    if abs(sums - sum(p["profit_plan"] - p["profit_now"] for p in plan.values())) > 0.05 * max(1, len(plan)) or any(abs(s["gain"] - sums) > 0.02 + 0.01 * len(plan) for s in solution["shift"]):
        honest.append("the gains of the campaigns do not add up")
    checks.append(_check("gain_range", honest, f"the gain lies between {low:,.2f} and {high:,.2f}", "evidence"))
    return checks
