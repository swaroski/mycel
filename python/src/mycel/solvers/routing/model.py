"""Reads the inputs into one network and searches it with PyVRP. Distances are whole metres and times whole seconds."""

from __future__ import annotations

import math
import time
import warnings
from dataclasses import dataclass
from pathlib import Path

from mycel.core import NeedsInput, Problem, TooLarge
from mycel.skills import tables

MAX_STOPS, MAX_VEHICLES = 500, 200
DAY = 24 * 3600


@dataclass
class Vehicle:
    name: str
    capacity: int
    start: int = 0
    end: int = DAY
    per_km: float = 1.0
    fixed: float = 0.0


@dataclass
class Network:
    """Place 0 is the depot."""

    places: list[str]
    demand: list[int]
    windows: list[tuple[int, int]]
    service: list[int]
    metres: list[list[int]]
    seconds: list[list[int]]
    vehicles: list[Vehicle]
    where: list[tuple[float, float] | None]
    estimated: bool = False
    max_route: int | None = None
    benchmark: bool = False


Routes = list[tuple[int, list[int]]]  # vehicle, the places it visits in order


def _haversine(a: tuple[float, float], b: tuple[float, float]) -> float:
    (p, l), (q, m) = (tuple(map(math.radians, x)) for x in (a, b))
    h = math.sin((q - p) / 2) ** 2 + math.cos(p) * math.cos(q) * math.sin((m - l) / 2) ** 2
    return 2 * 6_371_000 * math.asin(min(1, math.sqrt(h)))


def _count(raw: str) -> int:
    value = tables.whole(raw)
    if value < 0:
        raise ValueError(f"{raw!r} is negative")
    return value


def _degrees(limit: int):
    def parse(raw: str) -> float:
        value = tables.number(raw)
        if abs(value) > limit:
            raise ValueError(f"{raw!r} is not between -{limit} and {limit}")
        return value
    return parse


def read(problem: Problem, road_factor: float, speed_kmh: float) -> Network:
    files = problem.datasets
    if "vrplib" in files:
        if len(files) > 1 or problem.constraints:
            raise NeedsInput("A vrplib instance is used on its own, without other files or constraints.")
        return read_vrplib(files["vrplib"])
    absent = [r for r in ("stops", "vehicles") if r not in files]
    if absent:
        raise NeedsInput([f"Add a {r} dataset." for r in absent])
    rows = tables.read(files["stops"], {"stop": tables.text}, {"lat": _degrees(90), "lon": _degrees(180), "demand": _count, "earliest": tables.clock, "latest": tables.clock, "service_minutes": tables.positive})
    # The depot goes first, whatever its row.
    rows.sort(key=lambda r: r["stop"].lower() != "depot")
    names = [r["stop"] for r in rows]
    ask = [f"stops line {r.line}: {r['stop']} is there twice." for i, r in enumerate(rows) if r["stop"] in names[:i]]
    if names[0].lower() != "depot":
        ask.append("Add a row to stops with the name depot, where the vehicles start and end.")
    if len(rows) < 2:
        ask.append("Add at least one stop besides the depot.")
    for r in rows:
        if r["earliest"] is not None and r["latest"] is not None and r["earliest"] > r["latest"]:
            ask.append(f"stops line {r.line}: earliest is after latest.")
        if "distances" not in files and (r["lat"] is None or r["lon"] is None):
            ask.append(f"stops line {r.line}: {r['stop']} needs lat and lon, or add a distances file.")
    if ask:
        raise NeedsInput(ask[:6])
    if len(rows) - 1 > MAX_STOPS:
        raise TooLarge(f"There are {len(rows) - 1} stops, and this solver takes {MAX_STOPS}. Split them by area or day.")
    vehicles = _vehicles(files["vehicles"])
    where = [None if r["lat"] is None or r["lon"] is None else (r["lat"], r["lon"]) for r in rows]
    if "distances" in files:
        metres, seconds = _matrix(files["distances"], names)
    else:
        metres = [[round(_haversine(a, b) * road_factor) for b in where] for a in where]
        seconds = [[math.ceil(m * 3.6 / speed_kmh) for m in row] for row in metres]
    limit = problem.limit("max_route_minutes")
    if limit and (limit.op != "<=" or limit.value <= 0):
        raise NeedsInput("Give max_route_minutes as `max_route_minutes <= 480`.")
    return Network(
        places=names, demand=[0, *(r["demand"] or 0 for r in rows[1:])],
        windows=[((r["earliest"] or 0) * 60, DAY if r["latest"] is None else r["latest"] * 60) for r in rows],
        service=[0, *(math.ceil((r["service_minutes"] or 0) * 60) for r in rows[1:])],
        metres=metres, seconds=seconds, vehicles=vehicles, where=where, estimated="distances" not in files,
        max_route=int(limit.value * 60) if limit else None,
    )


def _vehicles(path: str) -> list[Vehicle]:
    out, ask = [], []
    for r in tables.read(path, {"vehicle": tables.text, "capacity": _count}, {"count": _count, "start": tables.clock, "end": tables.clock, "cost_per_km": tables.positive, "fixed_cost": tables.positive}):
        count = 1 if r["count"] is None else r["count"]
        start, end = (r["start"] or 0) * 60, DAY if r["end"] is None else r["end"] * 60
        if end <= start:
            ask.append(f"vehicles line {r.line}: end is not after start. Shifts past midnight are not modeled.")
        if len(out) + count > MAX_VEHICLES:
            raise TooLarge(f"There are more than {MAX_VEHICLES} vehicles.")
        for i in range(count):
            out.append(Vehicle(r["vehicle"] if r["count"] is None else f"{r['vehicle']} {i + 1}", r["capacity"], start, end, 1.0 if r["cost_per_km"] is None else r["cost_per_km"], r["fixed_cost"] or 0.0))
    names = [v.name for v in out]
    ask += [f"Two vehicles are called {n}." for n in sorted({n for n in names if names.count(n) > 1})]
    if not out:
        ask.append("Add at least one vehicle.")
    if ask:
        raise NeedsInput(ask[:6])
    return out


def _matrix(path: str, names: list[str]) -> tuple[list[list[int]], list[list[int]]]:
    found = {(r["from"], r["to"]): (round(r["km"] * 1000), math.ceil(round(r["minutes"] * 60, 6))) for r in tables.read(path, {"from": tables.text, "to": tables.text, "km": tables.positive, "minutes": tables.positive})}
    missing = [(a, b) for a in names for b in names if a != b and (a, b) not in found]
    if missing:
        raise NeedsInput(f"distances has no row for {len(missing)} pairs, for example from {missing[0][0]} to {missing[0][1]}.")
    pick = lambda k: [[0 if a == b else found[a, b][k] for b in names] for a in names]  # noqa: E731
    return pick(0), pick(1)


def read_vrplib(path: str) -> Network:
    """CVRP and CVRPTW with EUC_2D distances. As their published best values
    assume, distances are rounded to whole units, or cut to one decimal when
    there are time windows. Units are kept as metres, tenths as metres too."""
    head: dict[str, str] = {}
    parts: dict[str, list[list[float]]] = {}
    section = ""
    try:
        for line in Path(path).read_text("utf-8").splitlines():
            words = line.replace(":", " : ").split()
            if not words or words[0] == "EOF":
                continue
            if words[0].endswith("_SECTION"):
                section = words[0]
                parts[section] = []
            elif ":" in words:
                head[words[0]] = " ".join(words[words.index(":") + 1:])
            else:
                parts[section].append([float(w) for w in words])
        xy = [(x, y) for _, x, y in parts["NODE_COORD_SECTION"]]
        demand = [int(d) for _, d in parts["DEMAND_SECTION"]]
        capacity = int(head["CAPACITY"])
        timed = "TIME_WINDOW_SECTION" in parts
        scale = 10 if timed else 1
        windows = [(int(a) * scale, int(b) * scale) for _, a, b in parts["TIME_WINDOW_SECTION"]] if timed else [(0, 10**9)] * len(xy)
        if head["EDGE_WEIGHT_TYPE"] != "EUC_2D" or parts["DEPOT_SECTION"][0][0] != 1 or not len(xy) == len(demand) == len(windows) or capacity <= 0:
            raise ValueError("only EUC_2D instances with one depot, listed first, are read")
    except (KeyError, ValueError, IndexError, UnicodeDecodeError) as e:
        raise NeedsInput(f"{Path(path).name} is not a VRPLIB instance this solver reads: {e}") from e
    if len(xy) - 1 > MAX_STOPS:
        raise TooLarge(f"The instance has {len(xy) - 1} stops, and this solver takes {MAX_STOPS}.")
    metres = [[int(math.dist(a, b) * scale + (0 if timed else 0.5)) for b in xy] for a in xy]
    fleet = int(head.get("VEHICLES", math.ceil(sum(demand) / capacity * 1.05) + 2))
    service = int(head.get("SERVICE_TIME", 0)) * scale
    # Cost comes out in the instance's own units.
    vehicles = [Vehicle(str(i + 1), capacity, 0, windows[0][1], 1000 / scale) for i in range(fleet)]
    return Network([str(i + 1) for i in range(len(xy))], demand, windows, [0] + [service] * (len(xy) - 1), metres, metres, vehicles, list(xy), benchmark=True)


def timetable(net: Network, vehicle: Vehicle, route: list[int]) -> tuple[int, list[int], int]:
    """When to leave, when service begins at each stop, and when it is back:
    as early back as possible, and leaving no earlier than that needs."""
    path = [0, *route, 0]
    legs = [net.service[a] + net.seconds[a][b] for a, b in zip(path, path[1:])]
    opens = [max(vehicle.start, net.windows[0][0]), *(net.windows[i][0] for i in route), 0]
    shuts = [vehicle.end, *(net.windows[i][1] for i in route), 0]
    at = [opens[0]]
    for leg, low in zip(legs, opens[1:]):
        at.append(max(at[-1] + leg, low))
    latest = at[-1]
    for leg, high in zip(reversed(legs), reversed(shuts[:-1])):
        latest = min(high, latest - leg)
    at[0] = latest
    for i, (leg, low) in enumerate(zip(legs, opens[1:]), 1):
        at[i] = max(at[i - 1] + leg, low)
    return at[0], at[1:-1], at[-1]


def fits(net: Network, vehicle: Vehicle, route: list[int]) -> bool:
    if sum(net.demand[i] for i in route) > vehicle.capacity:
        return False
    out, begins, back = timetable(net, vehicle, route)
    return (
        out >= vehicle.start and back <= min(vehicle.end, net.windows[0][1])
        and all(t <= net.windows[i][1] for t, i in zip(begins, route)) and (net.max_route is None or back - out <= net.max_route)
    )


def search(net: Network, fewest: bool, seed: int, seconds: float, rounds: int) -> tuple[Routes, bool]:
    """The best routes found, and whether the clock ended the search. Ended by
    its count of rounds, the search is the same on every run. Stops are left
    out only when no plan with all of them was found."""
    import numpy as np
    from pyvrp import Client, Depot, ProblemData, VehicleType, solve
    from pyvrp.stop import MaxIterations, MaxRuntime, MultipleCriteria

    # PyVRP counts in whole numbers and works best with small ones, so costs are
    # in units of a metre in the cheapest vehicle.
    # MINIMAL: where cost per km differs, it is rounded to a tenth of the lowest. Reported costs are exact.
    paid = [v.per_km for v in net.vehicles if v.per_km > 0]
    fine = 1 if len(set(v.per_km for v in net.vehicles)) == 1 else 10
    unit = min(paid, default=1.0)
    # For the fewest vehicles, one more must cost more than any saving on roads or fixed costs.
    most = min(len(net.vehicles), len(net.places)) * max(v.fixed for v in net.vehicles) / unit * 1000
    dear = round(sum(map(max, net.metres)) + most) * fine if fewest else 0
    alike: dict[tuple, list[int]] = {}
    for k, v in enumerate(net.vehicles):
        alike.setdefault((v.capacity, v.start, v.end, v.per_km, v.fixed), []).append(k)
    low, high = net.windows[0]
    kinds = [
        VehicleType(
            num_available=len(ks), capacity=[capacity], fixed_cost=round(fixed / unit * 1000 * fine) + dear, tw_early=max(start, low), tw_late=max(start, low, min(end, high)),
            unit_distance_cost=round(per_km / unit * fine), **({} if net.max_route is None else {"max_duration": net.max_route}),
        )
        for (capacity, start, end, per_km, fixed), ks in alike.items()
    ]
    metres, times = np.array(net.metres, dtype=np.int64), np.array(net.seconds, dtype=np.int64)
    at = [(0, 0) if w is None else (round(w[0] * 1e5), round(w[1] * 1e5)) for w in net.where]
    # More than a trip for one stop could ever cost.
    prize = 2 * max(map(max, net.metres)) * max(k.unit_distance_cost for k in kinds) + max(k.fixed_cost for k in kinds) + 1
    began = time.monotonic()
    for needed in (True, False):
        stops = [Client(*at[i], delivery=[net.demand[i]], service_duration=net.service[i], tw_early=net.windows[i][0], tw_late=net.windows[i][1], required=needed, prize=0 if needed else prize) for i in range(1, len(net.places))]
        data = ProblemData(stops, [Depot(*at[0])], kinds, [metres], [times])
        left = max(0.5, (seconds - (time.monotonic() - began)) / (2 if needed else 1))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            found = solve(data, MultipleCriteria([MaxIterations(rounds), MaxRuntime(left)]), seed=seed, collect_stats=False, display=False)
        if found.is_feasible():
            break
    limited = found.num_iterations < rounds
    if not found.is_feasible():
        return [], limited
    free = [iter(ks) for ks in alike.values()]
    return [(next(free[r.vehicle_type()]), list(r.visits())) for r in found.best.routes()], limited
