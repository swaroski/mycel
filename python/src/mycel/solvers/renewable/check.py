"""Judges a plan for solar, wind and battery from the files. It imports nothing from the solver."""

from __future__ import annotations

import csv
import math
from typing import Any

from mycel.core import Check, Problem


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _n(raw: str | None, empty: float = 0.0) -> float:
    raw = (raw or "").replace(",", "").strip("$£€ ")
    return float(raw) if raw else empty


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def _simple(spare: list[float], size: float, keep: float, hours: float) -> tuple[list[float], list[float]]:
    """What is bought and what is left over in each hour, when the battery takes every surplus and serves every need."""
    level, begun = 0.0, -1.0
    while abs(level - begun) > 1e-9 * max(1.0, size) and begun != math.inf:
        begun, buy, left = level, [], []
        for x in spare:
            # Limits seen from outside the battery.
            move = max(-min(size / hours, level * keep), min(size / hours, (size - level) / keep, x)) if x > 0 else -min(-x, size / hours, level * keep)
            level += move * keep if move > 0 else move / keep
            buy.append(max(0.0, move - x))
            left.append(max(0.0, x - move))
    return buy, left


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    items, rows = {r["item"].lower(): r for r in _rows(problem.datasets["equipment"])}, _rows(problem.datasets["hours"])
    limits, sell = {c.name: c.value for c in problem.limits()}, params["feed_in"]
    demand, scale = [_n(r["demand"]) for r in rows], 8760 / len(rows)
    price = [_n(r.get("price"), params["price"] or 0.0) for r in rows]
    keep, interest, slow = math.sqrt(params["battery_efficiency"]), params["interest_percent"] / 100, params["battery_hours"]

    def yearly(r: dict[str, str]) -> float:
        # Equal payments whose worth today adds up to the price.
        years = _n(r["years"])
        return _n(r["cost"]) / ((1 - (1 + interest) ** -years) / interest if interest else years) + _n(r.get("upkeep"))

    size, hours = {r["item"]: r["size"] for r in solution["sizes"]}, solution["hours"]
    broken = [f"{n} is not in equipment" for n in size if n not in items] + [f"{n} is missing" for n in items if n not in size]
    broken += [f"{n} is {z}, outside 0 to {_n(items[n].get('most'), math.inf):g}" for n, z in size.items() if n in items and not 0 <= z <= _n(items[n].get("most"), math.inf) + 1e-4]
    if len(hours) != len(rows):
        broken.append(f"it plans {len(hours)} of {len(rows)} hours")
    checks = [_check("equipment", broken, f"{len(size)} items, each within its largest size", "constraint")]
    if broken:
        return checks
    battery = size.get("battery", 0.0)
    made = [{n: _n(r[n]) for n in items if n != "battery"} for r in rows]
    slack, before = 1e-4 * max(1.0, *demand), hours[-1]["stored"]
    for r, h, m, d in zip(rows, hours, made, demand):
        got = sum(size[n] * a for n, a in m.items()) + h["grid"] + h["discharge"] - h["charge"] - h["sold"]
        level = before + h["charge"] * keep - h["discharge"] / keep
        if abs(got - d) > slack:
            broken.append(f"at {h['time']} the site gets {got:.4g} kWh and needs {d:.4g}")
        if abs(level - h["stored"]) > slack or min(h[k] for k in ("grid", "sold", "charge", "discharge", "stored")) < 0 or h["stored"] > battery + slack or max(h["charge"], h["discharge"]) > battery / slow + slack:
            broken.append(f"at {h['time']} the battery cannot do that")
        before = h["stored"]
    checks.append(_check("hours", broken, f"{len(rows):,} hours balanced again, and the battery ends as full as it began", "constraint"))

    fixed, upfront, broken = sum(yearly(items[n]) * z for n, z in size.items()), sum(_n(items[n]["cost"]) * z for n, z in size.items()), []
    near = lambda a, b: math.isclose(a, b, rel_tol=1e-5, abs_tol=0.02)  # noqa: E731

    def compare(told: dict[str, float], buy: list[float], left: list[float]) -> list[str]:
        true = {"yearly_cost": fixed + scale * (math.fsum(b * p for b, p in zip(buy, price)) - sell * math.fsum(left)), "upfront": upfront, "grid_kwh": scale * math.fsum(buy), "sold_or_unused_kwh": scale * math.fsum(left)}
        share = 1 - math.fsum(buy) / math.fsum(demand)
        return [f"{k} is {v:,.4f}, not {told[k]:,.4f}" for k, v in true.items() if not near(v, told[k])] + ([] if abs(share - told["renewable_share"]) < 1e-5 else [f"the share is {share:.5f}, not {told['renewable_share']}"])

    t = solution["totals"]
    broken += compare(t, [h["grid"] for h in hours], [h["sold"] for h in hours])
    for r in solution["sizes"]:
        n = r["item"]
        kwh = scale * math.fsum(h["discharge"] for h in hours) if n == "battery" else scale * r["size"] * math.fsum(m[n] for m in made)
        if not (near(r["upfront"], _n(items[n]["cost"]) * r["size"]) and near(r["yearly_cost"], yearly(items[n]) * r["size"]) and near(r["yearly_kwh"], kwh)):
            broken.append(f"the figures of {n} are not as told")
    checks.append(_check("cost", broken, f"{t['yearly_cost']:,.2f} a year and {t['upfront']:,.2f} up front, worked out again"))
    broken = []
    if upfront > limits.get("budget", math.inf) * (1 + 1e-6) + 0.01:
        broken.append(f"it costs {upfront:,.2f}, over the budget")
    if t["renewable_share"] < limits.get("renewable_share", 0.0) - 1e-5:
        broken.append(f"only {t['renewable_share']:.3%} does without the grid")
    checks.append(_check("limits", broken, "within the budget, with the share that is wanted", "constraint"))
    spare = [sum(size[n] * a for n, a in m.items()) - d for m, d in zip(made, demand)]
    broken = compare(solution["simple_rule"], *_simple(spare, battery, keep, slow))
    checks.append(_check("simple rule", broken, "the same equipment run again without knowing the future", "simulation"))
    if "bound" not in solution:
        return checks

    broken = [] if [r["wanted_share"] for r in solution["curve"]] == [0.25, 0.5, 0.75, 0.9, 1.0] else ["a point of the curve is missing"]
    for r in solution["curve"]:
        if not r["possible"]:
            # Not finished in time, or out of reach, which takes a largest size, nights without a battery or no production at all.
            if r["yearly_cost"] is not None or r["possible"] is False and not (any(i.get("most") for i in items.values()) or "battery" not in items or not any(sum(m.values()) for m in made)):
                broken.append(f"the point for {r['wanted_share']:.0%} cannot be right")
            continue
        size = {n: r[n] for n in items}
        fixed, upfront = sum(yearly(items[n]) * z for n, z in size.items()), sum(_n(items[n]["cost"]) * z for n, z in size.items())
        buy, left = _simple([sum(size[n] * a for n, a in m.items()) - d for m, d in zip(made, demand)], size.get("battery", 0.0), keep, slow)
        cost, share = fixed + scale * (math.fsum(b * p for b, p in zip(buy, price)) - sell * math.fsum(left)), 1 - math.fsum(buy) / math.fsum(demand)
        if not (near(cost, r["yearly_cost"]) and near(upfront, r["upfront"]) and abs(share - r["renewable_share"]) < 1e-5):
            broken.append(f"the point for {r['wanted_share']:.0%} costs {cost:,.2f} a year and covers {share:.3%}")
    checks.append(_check("curve", broken, f"{len(solution['curve'])} other plans run again with the simple rule", "simulation"))

    # Any plan pays at least what its energy is worth, whatever the worth of a kWh in each hour is taken to be
    # (duality of linear programs). Equipment that earns more than its cost only counts up to its largest size.
    extra, worth, kept, broken = solution["limits_worth"], [h["worth"] for h in hours], [h["stored_worth"] for h in hours], []
    if min(extra.values()) < 0 or any(not scale * sell - 1e-6 <= w <= scale * p + extra["grid"] + 1e-6 for w, p in zip(worth, price)):
        broken.append("a kWh is said to be worth more than the grid asks, or less than selling it brings")
    room = (1 - limits.get("renewable_share", 0.0)) * math.fsum(demand)
    bound = math.fsum(w * d for w, d in zip(worth, demand)) - extra["grid"] * room - (extra["budget"] * limits.get("budget", math.inf) if extra["budget"] else 0.0)
    for n, r in items.items():
        if n == "battery":
            earns = math.fsum(max(0.0, b - a) for a, b in zip(kept, [*kept[1:], kept[0]])) + math.fsum(max(0.0, keep * v - w) + max(0.0, w - v / keep) for w, v in zip(worth, kept)) / slow
        else:
            earns = math.fsum(w * m[n] for w, m in zip(worth, made))
        over = earns - yearly(r) - extra["budget"] * _n(r["cost"])
        if over > 1e-5 * max(1.0, yearly(r)) and not r.get("most"):
            broken.append(f"{n} would earn more than it costs, so this proves nothing")
        bound -= max(0.0, over) * _n(r.get("most"))
    if not near(bound, solution["bound"]):
        broken.append(f"the values prove {bound:,.4f}, not {solution['bound']:,.4f}")
    if bound > t["yearly_cost"] + 0.02 + 1e-5 * abs(bound):
        broken.append("the bound is above the cost of the plan")
    checks.append(_check("bound", broken, f"no plan can cost less than {bound:,.2f} a year, and this one costs {t['yearly_cost']:,.2f}", "optimality"))
    return checks
