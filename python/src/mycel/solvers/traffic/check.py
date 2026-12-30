"""Judges traffic flows from the files. It imports nothing from the solver."""

from __future__ import annotations

import csv
import heapq
import math
from typing import Any

from mycel.core import Check, Problem

SETTLED = 1e-3  # the most of all travel time that drivers may still save by switching


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str | None, default: float = 0.0) -> float:
    return float(raw.replace(",", "").strip("$£€ ")) if raw else default


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def _quickest(out: dict[str, list[tuple[str, float]]], start: str) -> dict[str, float]:
    done: dict[str, float] = {}
    line = [(0.0, start)]
    while line:
        at, node = heapq.heappop(line)
        if node in done:
            continue
        done[node] = at
        for to, minutes in out.get(node, []):
            if to not in done:
                heapq.heappush(line, (at + minutes, to))
    return done


def _settled(roads: list[dict[str, str]], trips: list[tuple[str, str, float]], flow: list[float], room: list[float]) -> tuple[list[str], float, float, list[float]]:
    """What is wrong with these flows, the hours driven, what switching could save, and the minutes on each road."""
    minutes, through, out = [], {}, {}
    for r, f, c in zip(roads, flow, room):
        t = _number(r["minutes"]) * (1 + _number(r.get("b"), 0.15) * (max(f, 0.0) / c) ** _number(r.get("power"), 4.0))
        minutes.append(t)
        out.setdefault(r["from"], []).append((r["to"], t))
        through[r["from"]] = through.get(r["from"], 0.0) - f
        through[r["to"]] = through.get(r["to"], 0.0) + f
    for a, b, n in trips:
        through[a] += n
        through[b] -= n
    total = sum(n for _, _, n in trips)
    broken = [f"{x['from']} to {x['to']} has a flow below zero" for x, f in zip(roads, flow) if f < 0]
    broken += [f"{abs(v):,.4g} vehicles {'vanish' if v > 0 else 'appear'} at {k}" for k, v in through.items() if abs(v) > 1e-6 * total + 1e-3]
    away: dict[str, dict[str, float]] = {}
    least = 0.0
    for a, b, n in trips:
        if a not in away:
            away[a] = _quickest(out, a)
        least += n * away[a].get(b, math.inf)
    spent = sum(f * t for f, t in zip(flow, minutes))
    return broken, spent / 60, (spent - least) / spent if spent else 0.0, minutes


def check(problem: Problem, solution: dict[str, Any]) -> list[Check]:
    roads = _rows(problem.datasets["roads"])
    trips = [(r["from"], r["to"], _number(r["trips"])) for r in _rows(problem.datasets["trips"]) if r["from"] != r["to"]]
    rows, totals = solution["roads"], solution["totals"]
    near = lambda a, b: math.isclose(a, b, rel_tol=1e-5, abs_tol=1e-3)  # noqa: E731
    broken = [] if len(rows) == len(roads) else ["a road is missing"]
    broken += [f"{r['from']} to {r['to']} is not the road in the file" for r, x in zip(rows, roads) if (r["from"], r["to"]) != (x["from"], x["to"])]
    broken += [f"{r['from']} to {r['to']} has no works to do" for r, x in zip(rows, roads) if r["widened"] and not _number(x.get("add"))]
    if broken:
        return [_check("roads", broken, "", "constraint")]
    cost = sum(_number(x.get("cost")) for r, x in zip(rows, roads) if r["widened"])
    budget = next((c.value for c in problem.limits()), 0.0)
    if cost > budget + 1e-6:
        broken.append(f"the works cost {cost:,.2f}, over the budget of {budget:,.2f}")
    if not near(cost, totals["cost"]):
        broken.append(f"the works cost {cost:,.2f}, not {totals['cost']:,.2f}")
    chosen = sorted((w["from"], w["to"], w["cost"]) for w in solution["works"] if w["chosen"])
    if chosen and chosen != sorted((x["from"], x["to"], _number(x.get("cost"))) for r, x in zip(rows, roads) if r["widened"]):
        broken.append("the works listed are not the roads that were widened")
    checks = [_check("works", broken, f"{sum(r['widened'] for r in rows)} works for {cost:,.2f}", "constraint")]

    room = [_number(x["capacity"]) for x in roads]
    wide = [c + (_number(x.get("add")) if r["widened"] else 0.0) for r, x, c in zip(rows, roads, room)]
    lost, hours, gap, minutes = _settled(roads, trips, [r["flow"] for r in rows], wide)
    checks.append(_check("traffic adds up", lost, f"{sum(n for _, _, n in trips):,.0f} trips enter and leave the {len(roads)} roads where they should", "constraint"))
    wrong = [f"{r['from']} to {r['to']} takes {t:,.4f} minutes, not {r['minutes']:,.4f}" for r, t in zip(rows, minutes) if not near(t, r["minutes"])]
    late = [r["flow"] * (t - _number(x["minutes"])) / 60 for r, x, t in zip(rows, roads, minutes)]
    wrong += [f"{r['from']} to {r['to']} loses {h:,.4f} hours, not {r['hours_lost']:,.4f}" for r, h in zip(rows, late) if not near(h, r["hours_lost"])]
    wrong += [f"{r['from']} to {r['to']} is {r['flow'] / c:.4f} full, not {r['full']}" for r, c in zip(rows, wide) if abs(r["flow"] / c - r["full"]) > 1e-3]
    if not near(hours, totals["vehicle_hours"]) or not near(sum(late), totals["hours_lost"]):
        wrong.append(f"drivers spend {hours:,.4f} hours and lose {sum(late):,.4f}, not {totals['vehicle_hours']:,.4f} and {totals['hours_lost']:,.4f}")
    checks.append(_check("times", wrong, f"{hours:,.2f} hours on the road and {sum(late):,.2f} lost, worked out again"))
    if totals["gap"] is None:
        return checks
    calm = [] if gap <= SETTLED else [f"drivers could still save {gap:.3%} by switching"]
    if abs(gap - totals["gap"]) > 1e-5:
        calm.append(f"switching could save {gap:.4%}, not {totals['gap']:.4%}")
    checks.append(_check("nobody gains by switching", calm, f"by changing their ways, drivers could save at most {max(gap, 0.0):.4%} of their time", "optimality"))
    if "today" in solution:
        before = solution["today"]
        lost, was, gap, _ = _settled(roads, trips, before["flow"], room)
        if len(before["flow"]) != len(roads):
            lost.append("a road is missing")
        if gap > SETTLED:
            lost.append(f"drivers could still save {gap:.3%} by switching")
        if not near(was, before["vehicle_hours"]):
            lost.append(f"they spend {was:,.4f} hours, not {before['vehicle_hours']:,.4f}")
        if hours > was:
            lost.append(f"the works cost drivers {hours - was:,.4f} hours")
        checks.append(_check("saving", lost, f"{was:,.2f} hours without the works and {hours:,.2f} with them, both checked the same way"))
    for x in solution.get("simulation", []):
        out: dict[str, list[tuple[str, float]]] = {}
        for r in roads:
            out.setdefault(r["from"], []).append((r["to"], _number(r["minutes"])))
        away, total = {a: _quickest(out, a) for a, _, _ in trips}, sum(n for _, _, n in trips)
        least = sum(n * away[a][b] for a, b, n in trips) / 60
        known = {(r["from"], r["to"]) for r in roads}
        odd = [] if abs(x["trips"] - total) <= 0.03 * total + 3 else [f"{x['trips']:,.0f} vehicles drove, and there are {total:,.0f} trips"]
        # Time spent is time driving at least the shortest way on empty roads, and time in queues.
        if x["vehicle_hours"] - x["hours_queueing"] < least * x["trips"] / total * 0.97 - 0.1:
            odd.append(f"{x['vehicle_hours']:,.2f} hours are fewer than even empty roads allow")
        if any((q["from"], q["to"]) not in known for q in x["queues"]) or sum(q["hours"] for q in x["queues"]) > x["hours_queueing"] + 0.01:
            odd.append("the queues do not fit the roads or the total")
        checks.append(_check(f"simulation {x['case']}", odd, f"every trip was driven, in no less time than the {least:,.2f} hours that empty roads allow"))
    return checks
