"""Judges a plan from the input files. It imports nothing from `model`, reads
the files itself and drives every route again by the clock."""

from __future__ import annotations

import csv
import math
import re
from collections import Counter, defaultdict
from typing import Any

from mycel.core import Check, Problem


def _csv(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _amount(raw: str | None, default: float = 0) -> float:
    return float(raw.replace(",", "").strip("$£€ ")) if raw else default


def _minutes(raw: str | None, default: float) -> float:
    """Minutes since midnight, from HH:MM or HH:MM:SS."""
    return sum(float(p) / 60**i for i, p in enumerate(raw.split(":"))) * 60 if raw else default


def _straight_km(a: dict[str, str], b: dict[str, str]) -> float:
    """Along the sphere, from the angle between two vectors."""
    def vector(p: dict[str, str]) -> tuple[float, float, float]:
        lat, lon = math.radians(_amount(p["lat"])), math.radians(_amount(p["lon"]))
        return math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat)
    u, v = vector(a), vector(b)
    cross = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
    return 6371 * math.atan2(math.hypot(*cross), sum(x * y for x, y in zip(u, v)))


def _check(name: str, broken: list[str], fine: str, kind: str = "constraint") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def _visited(stops: set[str], solution: dict[str, Any]) -> Check:
    seen = Counter(v["stop"] for v in solution["visits"])
    broken = [f"{s} is not visited" for s in sorted(stops - seen.keys())]
    broken += [f"{s} is not a stop" for s in sorted(seen.keys() - stops)] + [f"{s} is visited {n} times" for s, n in seen.items() if n > 1]
    return _check("every_stop", broken, f"all {len(stops)} stops are visited once")


def _by_vehicle(solution: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    routes: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for v in sorted(solution["visits"], key=lambda v: v["order"]):
        routes[v["vehicle"]].append(v)
    return routes


def check_plan(problem: Problem, road_factor: float, speed: float, solution: dict[str, Any]) -> list[Check]:
    files = problem.datasets
    stops = {r["stop"]: r for r in _csv(files["stops"])}
    depot = next(n for n in stops if n.lower() == "depot")
    fleet: dict[str, dict[str, str]] = {}
    for r in _csv(files["vehicles"]):
        fleet |= {f"{r['vehicle']} {i + 1}": r for i in range(int(_amount(r["count"])))} if r.get("count") else {r["vehicle"]: r}
    roads = {(r["from"], r["to"]): (_amount(r["km"]), _amount(r["minutes"])) for r in _csv(files["distances"])} if "distances" in files else None

    def leg(a: str, b: str) -> tuple[float, float]:
        if roads is not None:
            return roads[a, b]
        km = _straight_km(stops[a], stops[b]) * road_factor
        return km, km / speed * 60

    routes, listed = _by_vehicle(solution), {r["vehicle"]: r for r in solution["routes"]}
    loads, windows, shifts, long, wrong = [], [], [], [], []
    limit = next((c.value for c in problem.limits() if c.name == "max_route_minutes"), None)
    distance = cost = 0.0
    if routes.keys() != listed.keys():
        wrong.append("the routes and the visits name different vehicles")
    for name in routes.keys() & listed.keys():
        van, row, path = fleet.get(name), listed[name], routes[name]
        if van is None:
            shifts.append(f"there is no vehicle called {name}")
            continue
        if any(v["stop"] not in stops for v in path):
            continue  # reported by every_stop
        load = sum(_amount(stops[v["stop"]].get("demand")) for v in path)
        if load > _amount(van["capacity"]):
            loads.append(f"{name} carries {load:g} and holds {van['capacity']}")
        leaves, back = _minutes(row["leaves"], 0), _minutes(row["back"], 0)
        # Whole seconds on the plan may differ from exact driving time by one a leg.
        slack = (len(path) + 2) / 60
        at, now, km = depot, leaves, 0.0
        for v in path:
            far, driving = leg(at, v["stop"])
            stop, begins = stops[v["stop"]], _minutes(v["service_begins"], 0)
            if begins < now + driving - slack:
                windows.append(f"{name} cannot be at {v['stop']} by {v['service_begins']}")
            if not _minutes(stop.get("earliest"), 0) - 1e-6 <= begins <= _minutes(stop.get("latest"), 1440) + 1e-6:
                windows.append(f"{v['stop']} is served at {v['service_begins']}, outside {stop.get('earliest') or '00:00'} to {stop.get('latest') or '24:00'}")
            at, now, km = v["stop"], begins + _amount(stop.get("service_minutes")), km + far
        far, driving = leg(at, depot)
        km += far
        if back < now + driving - slack:
            windows.append(f"{name} cannot be back by {row['back']}")
        opens = max(_minutes(van.get("start"), 0), _minutes(stops[depot].get("earliest"), 0))
        shuts = min(_minutes(van.get("end"), 1440), _minutes(stops[depot].get("latest"), 1440))
        if leaves < opens - 1e-6 or back > shuts + 1e-6:
            shifts.append(f"{name} is out from {row['leaves']} to {row['back']}, outside its shift")
        if limit is not None and back - leaves > limit + 1e-6:
            long.append(f"{name} is out for {back - leaves:.0f} minutes")
        spent = km * _amount(van.get("cost_per_km"), 1) + _amount(van.get("fixed_cost"))
        if abs(km - row["distance_km"]) > 0.001 * (len(path) + 2) or load != row["load"]:
            wrong.append(f"{name} drives {km:.3f} km with {load:g}, and the plan says {row['distance_km']} km with {row['load']}")
        distance, cost = distance + km, cost + spent
    said, legs = solution["totals"], len(solution["visits"]) + len(routes)
    dearest = max(_amount(v.get("cost_per_km"), 1) for v in fleet.values())
    if abs(distance - said["distance_km"]) > 0.001 * legs + 0.001 or abs(cost - said["cost"]) > 0.001 * legs * dearest + 0.01:
        wrong.append(f"the routes add up to {distance:.3f} km and {cost:.2f}, and the plan says {said['distance_km']} km and {said['cost']}")
    checks = [
        _visited(stops.keys() - {depot}, solution),
        _check("capacity", loads, "no vehicle carries more than it holds"),
        _check("windows", windows, "driven again by the clock, every stop is reached inside its window"),
        _check("shifts", shifts, "every vehicle leaves and returns within its shift"),
        _check("totals", wrong, f"recomputed {distance:,.1f} km and a cost of {cost:,.2f}", "independent"),
    ]
    if limit is not None:
        checks.insert(4, _check("route_length", long, f"no vehicle is out for more than {limit:g} minutes"))
    return checks


def check_instance(path: str, solution: dict[str, Any]) -> list[Check]:
    """For a VRPLIB instance: the cost by the rules its best known value uses."""
    text = open(path, encoding="utf-8").read()

    def section(name: str) -> dict[str, list[int]]:
        found = re.search(name + r"_SECTION\s*\n(.*?)(?=\n[A-Z])", text, re.S)
        return {w[0]: [int(float(x)) for x in w[1:]] for w in map(str.split, found[1].splitlines()) if w} if found else {}

    def header(name: str) -> int:
        found = re.search(rf"^{name}\s*:\s*(\d+)", text, re.M)
        return int(found[1]) if found else 0

    xy, demand, windows = section("NODE_COORD"), section("DEMAND"), section("TIME_WINDOW")
    loads, late, total = [], [], 0.0
    routes = _by_vehicle(solution)
    for name, visits in routes.items():
        path_ = ["1", *(v["stop"] for v in visits if v["stop"] in xy), "1"]
        load = sum(demand[s][0] for s in path_)
        if load > header("CAPACITY"):
            loads.append(f"route {name} carries {load}")
        now = 0.0
        for a, b in zip(path_, path_[1:]):
            exact = math.hypot(xy[a][0] - xy[b][0], xy[a][1] - xy[b][1])
            far = math.floor(exact * 10) / 10 if windows else math.floor(exact + 0.5)
            total += far
            if windows:
                now = max(now + (header("SERVICE_TIME") if a != "1" else 0) + far, windows[b][0])
                if now > windows[b][1] + 1e-6:
                    late.append(f"route {name} reaches {b} at {now:.1f}, after {windows[b][1]}")
    if header("VEHICLES") and len(routes) > header("VEHICLES"):
        loads.append(f"{len(routes)} routes, and there are {header('VEHICLES')} vehicles")
    claimed = solution["totals"]["cost"]
    checks = [_visited(xy.keys() - {"1"}, solution), _check("capacity", loads, "no route carries more than a vehicle holds")]
    if windows:
        checks.append(_check("windows", late, "every stop is reached inside its window"))
    wrong = [] if abs(total - claimed) < 0.05 else [f"the routes cost {total:.1f}, and the plan says {claimed}"]
    return [*checks, _check("totals", wrong, f"recomputed a cost of {total:,.1f}", "independent")]
