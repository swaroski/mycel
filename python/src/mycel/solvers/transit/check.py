"""Judges bus frequencies from the files. It imports nothing from the solver."""

from __future__ import annotations

import csv
import math
from typing import Any

from mycel.core import Check, Problem


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str | None) -> float:
    return float((raw or "0").replace(",", "") or 0)


def _check(name: str, broken: list[str], fine: str, kind: str = "independent", required: bool = True) -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine, required=required)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    near = lambda a, b: a is not None and b is not None and math.isclose(a, b, abs_tol=2e-3, rel_tol=1e-6)  # noqa: E731
    stops: dict[str, dict[str, float]] = {}  # the minutes from the start of a line to each stop
    for r in _rows(problem.datasets["lines"]):
        line = stops.setdefault(r["line"], {})
        line[r["stop"]] = (max(line.values()) + _number(r.get("minutes"))) if line else 0.0
    demand = [(r["from"], r["to"], _number(r["passengers"])) for r in _rows(problem.datasets["demand"])]
    limits = {c.name: c.value for c in problem.limits()}
    told = {x["line"]: x for x in solution["lines"]}
    if list(told) != list(stops) or any(x["per_hour"] not in params["frequencies"] for x in told.values()):
        return [_check("lines", ["the lines are not those in the file, or a frequency is not one to choose from"], "", "constraint")]
    trip = {a: 2 * max(at.values()) + 2 * params["layover"] for a, at in stops.items()}
    need = lambda rate: {a: math.ceil(f * trip[a] / 60 - 1e-9) for a, f in rate.items()}  # noqa: E731
    rate = {a: x["per_hour"] for a, x in told.items()}
    buses = need(rate)
    ways: dict[tuple[str, str], list[tuple[float, str, str, str]]] = {}
    for a, b, _ in demand:
        found = ways[a, b] = []
        for x, at in stops.items():
            if a in at and b in at:
                found.append((abs(at[a] - at[b]), x, "", ""))
            elif a in at:
                for y, on in stops.items():
                    if y != x and b in on:
                        found += [(abs(at[a] - at[s]) + abs(on[s] - on[b]) + params["change"], x, s, y) for s in at if s in on and s != b]

    def quickest(rate: dict[str, float], a: str, b: str) -> float:
        return min((m + 30 / rate[x] + (30 / rate[y] if y else 0) for m, x, _, y in ways[a, b] if rate[x] and (not y or rate[y])), default=math.inf)

    # Everybody rides as told, and nobody may have a quicker way.
    broken, load, riders = [], {}, dict.fromkeys(stops, 0.0)
    total = waited = carried = changing = 0.0
    if [(r["from"], r["to"]) for r in solution["trips"]] != [(a, b) for a, b, _ in demand]:
        return [_check("trips", ["the pairs of stops are not those in the file"], "")]
    for r, (a, b, n) in zip(solution["trips"], demand):
        best = min(quickest(rate, a, b), params["lost"])
        if not near(r["passengers"], n):
            broken.append(f"{n:g} passengers go from {a} to {b}")
        if r["line"]:
            legs = [(r["line"], a, r["change_at"] or b), *([(r["then"], r["change_at"], b)] if r["then"] else [])]
            if any(x not in stops or not rate[x] or p not in stops[x] or q not in stops[x] for x, p, q in legs):
                broken.append(f"no bus goes from {a} to {b} as told")
                continue
            wait = sum(30 / rate[x] for x, _, _ in legs)
            spent = wait + sum(abs(stops[x][p] - stops[x][q]) for x, p, q in legs) + params["change"] * (len(legs) - 1)
            carried, waited, changing = carried + n, waited + n * wait, changing + n * (len(legs) - 1)
            for x, p, q in legs:
                riders[x] += n
                low, high = sorted((stops[x][p], stops[x][q]))
                for s, m in stops[x].items():  # the stretch that begins at each stop, by direction
                    if low <= m <= high and s != (q if stops[x][q] >= stops[x][p] else p):
                        load[x, s, stops[x][q] > stops[x][p]] = load.get((x, s, stops[x][q] > stops[x][p]), 0.0) + n
        else:
            wait, spent = 0.0, params["lost"]
        if not near(r["waiting"], wait) or not near(r["minutes"], spent):
            broken.append(f"{a} to {b} takes {spent:.4g} minutes with {wait:.4g} waiting")
        if spent > best + 2e-3:
            broken.append(f"{a} to {b} can be done in {best:.4g} minutes")
        total += n * spent
    checks = [_check("trips", broken, f"the quickest way for {len(demand)} pairs of stops found again")]

    full = params["capacity"] * limits.get("load", 1.0)
    most = {a: max((n for (x, _, _), n in load.items() if x == a), default=0.0) for a in stops}
    broken = [f"{a} has {most[a]:g} passengers on its busiest stretch and room for {rate[a] * full:g}" for a in stops if most[a] > rate[a] * full + 1e-3]
    if sum(buses.values()) > limits["buses"]:
        broken.append(f"it takes {sum(buses.values())} buses")
    checks.append(_check("buses and room", broken, f"{sum(buses.values())} buses, and room for everybody on every stretch", "constraint"))

    broken = []
    for a, x in told.items():
        if not (x["buses"] == buses[a] and near(x["round_trip"], trip[a]) or abs(x["round_trip"] - trip[a]) < 0.006 and x["buses"] == buses[a]) or not near(x["riders"], riders[a]) or not near(x["busiest_stretch"], most[a]):
            broken.append(f"{a} takes {buses[a]} buses and has {riders[a]:g} riders")
        if not near(x["load"], most[a] / rate[a] / params["capacity"] if rate[a] else 0.0) or (x["every_minutes"] is None) != (not rate[a]) or rate[a] and abs(x["every_minutes"] - 60 / rate[a]) > 0.006:
            broken.append(f"the load or the time between buses of {a} is not as told")
    everybody, t = sum(n for _, _, n in demand), solution["totals"]
    mine = {"passenger_minutes": total, "minutes_per_passenger": total / everybody, "waiting_per_rider": waited / carried if carried else 0.0, "carried": carried, "not_carried": everybody - carried, "changing": changing, "buses": sum(buses.values()), "highest_load": max(x["load"] for x in told.values())}
    broken += [f"{k} is {v:,.6g}, not {t[k]:,.6g}" for k, v in mine.items() if not near(v, t[k])]
    checks.append(_check("figures", broken, "buses, riders, loads and minutes added up again"))

    # One line up or down, or a bus moved from one line to another. Loads are left aside, so this only informs.
    steps, better, tried = sorted(params["frequencies"]), [], 0
    turn = lambda a, d: steps[i] if 0 <= (i := steps.index(rate[a]) + d) < len(steps) else None  # noqa: E731
    changes = [{a: turn(a, 1)} for a in stops] + [{a: turn(a, 1), b: turn(b, -1)} for a in stops for b in stops if a != b]
    if len(changes) * len(demand) <= 400_000:
        for c in changes:
            now = {**rate, **c}
            if None in c.values() or sum(need(now).values()) > limits["buses"]:
                continue
            tried += 1
            if sum(n * min(quickest(now, a, b), params["lost"]) for a, b, n in demand) < total - 1e-3 * max(1, total) * 1e-2:
                better.append(" and ".join(f"{a} at {f:g} an hour" for a, f in c.items()) + " would be quicker, if the buses hold everybody")
    checks.append(_check("no better step", better, f"none of {tried} changes to one or two lines is quicker", "optimality", required=False))
    return checks
