"""Judges a siting plan from the files. It imports nothing from the solver."""

from __future__ import annotations

import csv
import math
from typing import Any

from mycel.core import Check, Problem

NONE = math.inf


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str | None) -> float:
    return float((raw or "0").replace(",", "").strip("$£€ ") or 0)


def _way(a: dict[str, str], b: dict[str, str]) -> float:
    if a.get("lat"):
        # The angle between two points on the globe, from their directions in space.
        def point(r: dict[str, str]) -> tuple[float, float, float]:
            p, q = math.radians(_number(r["lat"])), math.radians(_number(r["lon"]))
            return math.cos(p) * math.cos(q), math.cos(p) * math.sin(q), math.sin(p)

        return 2 * 6371.0088 * math.asin(min(1.0, math.dist(point(a), point(b)) / 2))
    return math.dist((_number(a["x"]), _number(a["y"])), (_number(b["x"]), _number(b["y"])))


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def check(problem: Problem, solution: dict[str, Any]) -> list[Check]:
    near = lambda a, b: math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-3)  # noqa: E731
    places, sites = _rows(problem.datasets["places"]), _rows(problem.datasets["sites"])
    people = [_number(p["people"]) for p in places]
    limits = {c.name: c.value for c in problem.limits()}
    if "distances" in problem.datasets:
        told = {(r["place"], r["site"]): _number(r["distance"]) for r in _rows(problem.datasets["distances"])}
        way = [[told.get((p["place"], s["site"]), NONE) for s in sites] for p in places]
    else:
        way = [[_way(p, s) for s in sites] for p in places]
    running = {s["site"] for s in sites if s.get("open", "").lower() in ("yes", "true", "1", "open")}
    cost = [0.0 if s["site"] in running else _number(s.get("cost")) for s in sites]
    names, chosen = [s["site"] for s in sites], [s["site"] for s in solution["open"]]
    broken = [f"{s} is not in the file" for s in chosen if s not in names] + [f"{s} is open today and missing" for s in running - set(chosen)]
    if len(set(chosen)) != len(chosen) or not chosen:
        broken.append("a site is listed twice, or none is")
    checks = [_check("sites", broken, f"{len(chosen)} sites, all in the file, with the {len(running)} that run today", "constraint")]
    if broken:
        return checks
    at = [names.index(s) for s in chosen]
    spent = sum(cost[j] for j in at)
    nearest = [min(row[j] for j in at) for row in way]
    longest = max((d for d, n in zip(nearest, people) if n), default=0.0)
    reach = limits.get("farthest", NONE)
    broken = []
    if len(chosen) > limits.get("sites", NONE):
        broken.append(f"{len(chosen)} sites are open, over the limit of {limits['sites']:g}")
    if spent > limits.get("budget", NONE) + 1e-6:
        broken.append(f"it costs {spent:,.2f}, over the budget of {limits['budget']:,.2f}")
    if any(d > reach + 1e-6 for d in nearest) or longest == NONE:
        broken.append(f"someone has {longest:.4g} to go")
    checks.append(_check("limits", broken, f"{len(chosen)} sites, {spent:,.2f} spent and at most {longest:.4g} to go", "constraint"))

    t = solution["totals"]
    total = sum(d * n for d, n in zip(nearest, people) if n)
    broken = [f"{r['place']} has {d:.4g} to go, not {r['distance']}" for r, d in zip(solution["places"], nearest) if abs(r["distance"] - d) > 1e-3 or not near(way[solution["places"].index(r)][names.index(r["site"])], d)] if len(places) <= 200 else [f"{r['place']} has {d:.4g} to go, not {r['distance']}" for r, d in zip(solution["places"], nearest) if abs(r["distance"] - d) > 1e-3]
    if len(solution["places"]) != len(places):
        broken.append("a place is missing")
    if not (near(total, t["total_distance"]) and near(longest, t["farthest"]) and near(spent, t["cost"])):
        broken.append(f"the ways add up to {total:,.4f}, not {t['total_distance']:,.4f}")
    if sum(people) and not near(total / sum(people), t["average"]):
        broken.append(f"the average is {total / sum(people):,.4f}, not {t['average']:,.4f}")
    for g in solution["groups"]:
        mine = [(d, n) for p, d, n in zip(places, nearest, people) if p.get("group") == g["group"] and n]
        if mine and abs(sum(d * n for d, n in mine) / sum(n for _, n in mine) - g["average"]) > 1e-3:
            broken.append(f"the average of {g['group']} is not as told")
    checks.append(_check("ways", broken, f"the way of {sum(people):,.0f} people in {len(places)} places measured again"))
    if "prices" not in solution:
        return checks

    # Swapping one chosen site for one other, from each place's nearest and second nearest.
    money, spare = limits.get("budget", NONE) - spent, len(chosen) < limits.get("sites", NONE)
    change = [[0.0] * len(sites) for _ in at]
    alone = [0.0] * len(sites)
    for row, n in zip(way, people):
        if not n:
            continue
        ranked = sorted(range(len(at)), key=lambda k: row[at[k]])
        d1, d2, k = row[at[ranked[0]]], row[at[ranked[1]]] if len(at) > 1 else NONE, ranked[0]
        gone = change[k]
        for j, d in enumerate(row):
            if d > reach:
                d = NONE
            saved = n * min(0.0, d - d1)
            alone[j] += saved
            gone[j] += n * (min(d, d2 if d2 <= reach else NONE) - d1) - saved
    slack, better = 1e-6 * max(total, 1.0), []
    for j, name in enumerate(names):
        if name in chosen:
            continue
        if spare and cost[j] <= money + 1e-9 and alone[j] < -slack:
            better.append(f"adding {name} shortens the ways")
        better += [f"{name} instead of {chosen[k]} shortens the ways" for k in range(len(at)) if chosen[k] not in running and cost[j] <= money + cost[at[k]] + 1e-9 and alone[j] + change[k][j] < -slack]
    checks.append(_check("no better swap", better, f"none of the {len(at) * (len(sites) - len(at)):,} swaps shortens the ways"))

    prices = solution["prices"]
    worth = [sum(min(0.0, (n * row[j] if row[j] <= reach else NONE if n else 0.0) - p) for row, n, p in zip(way, people, prices)) for j in range(len(sites))]
    kept = sum(worth[j] for j, s in enumerate(names) if s in running)
    free = [j for j, s in enumerate(names) if s not in running and worth[j] < 0 and cost[j] <= limits.get("budget", NONE) + 1e-9]
    room = int(min(limits.get("sites", len(sites)), len(sites))) - len(running)
    by_count, left, by_money = sum(sorted(worth[j] for j in free)[:room]), limits.get("budget", NONE), 0.0
    for j in sorted(free, key=lambda j: worth[j] / max(cost[j], 1e-12)):
        part = 1.0 if cost[j] <= left else left / cost[j]
        by_money += worth[j] * part
        left -= cost[j] * part
    bound = sum(prices) + kept + max(by_count, by_money)
    ok = min(prices) >= 0 and bound >= solution["bound"] - 1e-6 * max(1.0, abs(total)) and solution["bound"] <= total + 1e-6 * max(1.0, total)
    share = (total - min(bound, total)) / total if total else 0.0
    checks.append(_check("bound", [] if ok else [f"the multipliers prove {bound:,.4f}, not {solution['bound']:,.4f}"], f"no plan can have less than {bound:,.2f} in all, so this one is within {share:.3%} of the best", "optimality"))
    return checks
