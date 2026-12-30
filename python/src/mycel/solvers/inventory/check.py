"""Judges stock levels from the input files. It imports nothing from `model`:
it reads the files itself and follows each product day by event through a plain
loop instead of the planner's array simulator."""

from __future__ import annotations

import csv
import datetime as dt
import math
import random
from collections import defaultdict
from typing import Any

from mycel.core import Check, Problem
from mycel.skills.statistics import bootstrap_interval

WEEKS = 13


def _csv(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str | None, default: float = 0) -> float:
    return float(raw.replace(",", "").strip("$£€ ")) if raw else default


def run_policy(demand: list[float], point: float, level: float, lead: int, minimum: int, pack: int) -> tuple[float, float, int]:
    """Units met, average stock and orders for one product, one week at a time."""
    stock, due, met, held, orders = float(level), [], 0.0, 0.0, 0
    for week, asked in enumerate(demand):
        stock += sum(q for when, q in due if when == week)
        due = [(when, q) for when, q in due if when > week]
        sold = min(stock, asked)
        held += (stock + stock - sold) / 2
        stock -= sold
        met += sold
        position = stock + sum(q for _, q in due)
        if position <= point and level > position:
            size = math.ceil(max(level - position, minimum) / pack - 1e-9) * pack
            due.append((week + 1 + lead, size))
            orders += 1
    return met, held / len(demand), orders


def check(problem: Problem, solution: dict[str, Any], rate: float, order_cost: float, until: dt.date | None = None) -> list[Check]:
    items = {(r["sku"], r.get("location", "")): r for r in _csv(problem.datasets["inventory"])}
    sold: dict[tuple[str, str], dict[dt.date, float]] = defaultdict(lambda: defaultdict(float))
    sales = [r for r in _csv(problem.datasets["sales"]) if until is None or r["date"][:10] <= until.isoformat()]
    for r in sales:
        quantity = _number(r["quantity"])
        if quantity > 0:
            sold[r["sku"], r.get("location", "")][dt.date.fromisoformat(r["date"][:10])] += quantity
    all_days = [dt.date.fromisoformat(r["date"][:10]) for r in sales]
    last, weeks = max(all_days), ((max(all_days) - min(all_days)).days + 1) // 7

    waits: dict[str, list[int]] = defaultdict(list)
    for r in _csv(problem.datasets["deliveries"]) if "deliveries" in problem.datasets else []:
        waits[r["supplier"]].append((dt.date.fromisoformat(r["received"][:10]) - dt.date.fromisoformat(r["ordered"][:10])).days)

    def lead(row: dict[str, str]) -> int:
        seen = waits.get(row.get("supplier", ""), [])
        return math.ceil((sum(seen) / len(seen) if len(seen) >= 5 else _number(row["lead_time_days"])) / 7 - 1e-9)

    def weekly(key: tuple[str, str]) -> list[float]:
        out = [0.0] * weeks
        for day, quantity in sold[key].items():
            back = (last - day).days // 7
            if back < weeks:
                out[weeks - 1 - back] += quantity
        return out

    limits = {c.name: c.value for c in problem.limits()}
    target = limits.get("service_level", 0.95)
    plan = {(p["sku"], p["location"]): p for p in solution["policies"]}
    checks = []

    missing = [" at ".join(filter(None, k)) for k in items if k not in plan] + [" at ".join(filter(None, k)) for k in plan if k not in items]
    checks.append(Check(name="products", kind="constraint", passed=not missing and len(plan) == len(solution["policies"]), detail=f"no single policy for {', '.join(missing[:3])}" if missing else f"each of the {len(items)} products has one policy"))

    wrong = []
    for key, p in plan.items():
        row = items.get(key, {})
        minimum, pack = int(_number(row.get("min_order"), 1)), int(_number(row.get("pack_size"), 1))
        position = _number(row.get("on_hand")) + _number(row.get("on_order"))
        due = p["order_up_to"] - position if position <= p["reorder_point"] else 0
        size = math.ceil(max(due, minimum) / pack - 1e-9) * pack if due > 0 else 0
        if p["order_now"] != size or p["order_up_to"] < p["reorder_point"]:
            wrong.append(f"{p['sku']} should order {size}, not {p['order_now']}")
    checks.append(Check(name="orders_now", kind="constraint", passed=not wrong, detail="; ".join(wrong[:3]) or "today's orders follow from the levels, the stock on hand, minimum orders and pack sizes"))

    value = sum(p["order_up_to"] * _number(items[k]["unit_cost"]) for k, p in plan.items() if k in items)
    budget = limits.get("inventory_budget")
    if budget is not None:
        checks.append(Check(name="inventory_budget", kind="constraint", passed=value <= budget + 0.01 * len(plan), detail=f"stock at every order-up-to level is worth {value:,.2f}, against a budget of {budget:,.2f}"))

    test = solution["backtest"]
    cut = last - dt.timedelta(days=7 * WEEKS)
    pairs, cost = [], 0.0
    for p in test["policies"]:
        key = (p["sku"], p["location"])
        row, actual = items[key], weekly(key)[-WEEKS:]
        met, held, orders = run_policy(actual, p["reorder_point"], p["order_up_to"], lead(row), int(_number(row.get("min_order"), 1)), int(_number(row.get("pack_size"), 1)))
        pairs.append((met, sum(actual)))
        cost += held * WEEKS * _number(row["unit_cost"]) * rate * 7 / 365 + orders * _number(row.get("order_cost"), order_cost)
    share = lambda some: sum(m for m, _ in some) / max(1e-9, sum(a for _, a in some))  # noqa: E731
    got, (low, high) = share(pairs), bootstrap_interval(pairs, share, problem.seed)
    honest = test["decided_on"] == cut.isoformat() and abs(got - test["service_level"]) < 1e-6 and abs(cost - test["cost"]) < 0.01 * max(1, len(pairs))
    checks.append(Check(name="backtest_totals", kind="independent", passed=honest, detail=f"a second simulator gets {got:.2%} and a cost of {cost:,.2f} for the 13 weeks after {cut}; the solution says {test['service_level']:.2%} and {test['cost']:,.2f}"))
    checks.append(Check(name="service_level", kind="backtest", passed=high >= target, detail=f"{got:.1%} of units were met in 13 weeks the method had not seen (95% range over products {low:.1%} to {high:.1%}), against a target of {target:.1%}" + ("" if got >= target else ". The target is inside the range but above the result" if high >= target else "")))

    pick, asked_all, met_all, spent, low_items = random.Random(problem.seed + 1), 0.0, 0.0, 0.0, []
    floor = limits.get("item_service_level")
    for key, p in plan.items():
        row, past = items.get(key), weekly(key)[-52:]
        if row is None:
            continue
        mine = [0.0, 0.0]
        for _ in range(40):
            future: list[float] = []
            while len(future) < WEEKS:
                at = pick.randrange(max(1, len(past) - 3))
                future += past[at : at + 4]
            met, held, orders = run_policy(future[:WEEKS], p["reorder_point"], p["order_up_to"], lead(row), int(_number(row.get("min_order"), 1)), int(_number(row.get("pack_size"), 1)))
            spent += (held * WEEKS * _number(row["unit_cost"]) * rate * 7 / 365 + orders * _number(row.get("order_cost"), order_cost)) / 40
            mine = [mine[0] + met, mine[1] + sum(future[:WEEKS])]
        met_all, asked_all = met_all + mine[0], asked_all + mine[1]
        if floor is not None and mine[1] and mine[0] / mine[1] < floor:
            low_items.append(f"{p['sku']} at {mine[0] / mine[1]:.1%}")
    level = met_all / max(1e-9, asked_all)
    checks.append(Check(name="monte_carlo", kind="simulation", required=False, passed=level >= target, detail=f"{level:.1%} of units met when the last 52 weeks are reshuffled in four-week stretches, against {target:.1%}"))
    if (most := limits.get("monthly_budget")) is not None:
        month = spent * 52 / WEEKS / 12
        checks.append(Check(name="monthly_budget", kind="simulation", passed=month <= most, detail=f"holding and ordering cost {month:,.2f} a month in the same run, against a budget of {most:,.2f}"))
    if floor is not None:
        checks.append(Check(name="item_service_level", kind="simulation", required=False, passed=not low_items, detail=f"{len(low_items)} products fall below {floor:.1%} in the same run: {', '.join(low_items[:3])}" if low_items else f"every product stays at or above {floor:.1%} in the same run"))
    return checks
