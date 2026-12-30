from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from mycel import compute
from mycel.answer import ALONE, names, same
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict
from mycel.skills import tables

from . import model
from .check import check_instance, check_plan
from .model import Network, Routes


class Params(Strict):
    priority: Literal["cheapest", "fewest_vehicles"] = Field("cheapest", description="Which of the two plans to recommend")
    road_factor: float = Field(1.3, ge=1, le=3, description="Road distance as a multiple of the straight line, when no distances are given")
    speed_kmh: float = Field(40, gt=0, le=130, description="Average driving speed, when no distances are given")
    effort: int = Field(1000, ge=1, le=1_000_000, description="Rounds of search for each plan, unless the time runs out first")


class Data:
    def __init__(self, net: Network, params: Params, seed: int):
        self.net, self.params, self.seed = net, params, seed


def clock(seconds: int) -> str:
    return f"{seconds // 3600:02}:{seconds % 3600 // 60:02}:{seconds % 60:02}"


class VehicleRouter(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("pyvrp")
        net = model.read(problem, params.road_factor, params.speed_kmh)
        self._possible(net)
        return Data(net, params, problem.seed)

    def _possible(self, net: Network) -> None:
        """What simple arithmetic can rule out. Anything subtler is reported as stops left out, without claiming proof."""
        reasons, room, asked = [], sum(v.capacity for v in net.vehicles), sum(net.demand)
        if asked > room:
            reasons.append(f"The stops ask for {asked:,} in total and all vehicles together carry {room:,}.")
        alone = [net.places[i] for i in range(1, len(net.places)) if not any(model.fits(net, v, [i]) for v in net.vehicles)]
        if alone:
            more = f" and {len(alone) - 5} more" if len(alone) > 5 else ""
            reasons.append(f"No vehicle can serve these even if it goes nowhere else: {', '.join(alone[:5])}{more}. Each asks for too much, or its window cannot be reached and left again within a shift.")
        if reasons:
            check = Check(name="infeasible", kind="constraint", passed=True, detail="capacity added up, and every stop tried alone with every vehicle")
            raise Infeasible(reasons, [check], {"cannot_be_served": alone})

    def _candidate(self, data: Data, name: str, routes: Routes, limited: bool = False) -> Candidate:
        net = data.net
        rows, plan, metres, cost, longest = [], [], 0, 0.0, 0
        for k, visits in routes:
            v = net.vehicles[k]
            far = sum(net.metres[a][b] for a, b in zip([0, *visits], [*visits, 0]))
            out, begins, back = model.timetable(net, v, visits)
            spent = far * v.per_km / 1000 + v.fixed
            metres, cost, longest = metres + far, cost + spent, max(longest, back - out)
            load = sum(net.demand[i] for i in visits)
            route = {"vehicle": v.name, "stops": len(visits), "load": load, "capacity": v.capacity}
            if not net.benchmark:
                route |= {"leaves": clock(out), "back": clock(back), "distance_km": round(far / 1000, 3), "cost": round(spent, 2)}
            rows.append(route)
            for order, (i, t) in enumerate(zip(visits, begins), 1):
                visit = {"vehicle": v.name, "order": order, "stop": net.places[i], "demand": net.demand[i]}
                if not net.benchmark:
                    visit["service_begins"] = clock(t)
                    if net.where[i]:
                        visit |= {"lat": net.where[i][0], "lon": net.where[i][1]}
                plan.append(visit)
        seen = {i for _, visits in routes for i in visits}
        left = [net.places[i] for i in range(1, len(net.places)) if i not in seen]
        total = {"cost": round(cost, 2), "vehicles_used": len(routes)}
        if not net.benchmark:
            total |= {"distance_km": round(metres / 1000, 3), "longest_route_minutes": round(longest / 60, 1)}
        solution = {"routes": rows, "visits": plan, "left_out": left, "totals": total}
        if net.where[0] and not net.benchmark:
            solution["depot"] = {"lat": net.where[0][0], "lon": net.where[0][1]}
        # The preferred plan wins; the other is offered beside it.
        first = (len(routes), cost) if data.params.priority == "fewest_vehicles" and not net.benchmark else (0, cost)
        return Candidate(name=name, solution=solution, metrics={**total, "stops_served": round(len(seen) / (len(net.places) - 1), 4)}, score=1e12 * len(left) + 1e9 * first[0] + first[1], time_limited=limited)

    answer = ({"vehicle": tables.text, "stop": tables.text}, {"order": tables.whole, "service_begins": tables.clock})

    def outside(self, data: Data, rows: list[tables.Row]) -> tuple[Candidate, list[Check]]:
        net = data.net
        if net.benchmark:
            raise NeedsInput(ALONE)
        vans, stops = {same(v.name): k for k, v in enumerate(net.vehicles)}, {same(p): i for i, p in enumerate(net.places)}
        routes, strange = {}, []
        if all(r.values.get("order") is not None for r in rows):
            rows = sorted(rows, key=lambda r: r["order"])
        for r in rows:
            k, i = vans.get(same(r["vehicle"])), stops.get(same(r["stop"]))
            if k is None or i is None:
                strange.append(f"there is no vehicle called {r['vehicle']}" if k is None else f"{r['stop']} is not a stop")
            elif i:  # the depot is where every route starts and ends
                routes.setdefault(k, []).append((i, r.values.get("service_begins")))
        c = self._candidate(data, "the answer", [(k, [i for i, _ in v]) for k, v in routes.items()])
        for (k, visits), row in zip(routes.items(), c.solution["routes"]):
            if any(t is None for _, t in visits):
                continue  # without times, the best ones for this order were worked out
            opens = max(net.vehicles[k].start, net.windows[0][0])
            begins, now, last = [], opens, 0
            for i, minute in visits:
                soonest = now + net.service[last] + net.seconds[last][i]
                # A time in whole minutes may be up to one short of the real one.
                now = soonest if 0 < soonest - minute * 60 < 60 else minute * 60
                begins.append(now)
                last = i
            row["leaves"] = clock(max(opens, begins[0] - net.seconds[0][visits[0][0]]))
            row["back"] = clock(now + net.service[last] + net.seconds[last][0])
            for v, t in zip((v for v in c.solution["visits"] if v["vehicle"] == row["vehicle"]), begins):
                v["service_begins"] = clock(t)
        return c, [names(list(dict.fromkeys(strange)))]

    def baseline(self, data: Data) -> Candidate:
        """Each vehicle in turn drives to the nearest stop it can still serve."""
        net, left, routes = data.net, set(range(1, len(data.net.places))), []
        for k, v in enumerate(net.vehicles):
            visits: list[int] = []
            while True:
                at = visits[-1] if visits else 0
                near = next((i for i in sorted(left, key=lambda i: (net.metres[at][i], i)) if model.fits(net, v, [*visits, i])), None)
                if near is None:
                    break
                visits.append(near)
                left.remove(near)
            if visits:
                routes.append((k, visits))
        return self._candidate(data, "always the nearest stop next", routes)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt > 2 or data.net.benchmark and attempt:
            return []
        # A plan that left stops out is searched for again from another seed.
        names = ["cheapest"] if data.net.benchmark else ["cheapest", "fewest_vehicles"]
        return [self._candidate(data, n.replace("_", " "), *model.search(data.net, n == "fewest_vehicles", data.seed + attempt, seconds / len(names), data.params.effort)) for n in names]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        if "vrplib" in problem.datasets:
            return check_instance(problem.datasets["vrplib"], solution)
        return check_plan(problem, params.road_factor, params.speed_kmh, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, b, net, p = best.metrics, baseline.metrics, data.net, data.params
        left, missed = best.solution["left_out"], baseline.solution["left_out"]
        far = "" if net.benchmark else f" and {m['distance_km']:,.1f} km"
        served = len(net.places) - 1 - len(left)
        findings = [Finding(status="uncertain", text="This is the best plan the search found. It does not prove that no better one exists.")]
        if left:
            findings.append(Finding(status="uncertain", text=f"Stops left out: {', '.join(left[:10])}{' and more' if len(left) > 10 else ''}. No plan with them was found, which does not prove there is none."))
        if missed:
            findings.append(Finding(status="verified", text=f"Always driving to the nearest stop leaves {len(missed)} stops out."))
        elif not left:
            findings.append(Finding(status="verified", text=f"Always driving to the nearest stop costs {b['cost']:,.2f} with {b['vehicles_used']} vehicles; this plan costs {m['cost']:,.2f} with {m['vehicles_used']}."))
        if net.estimated:
            findings.append(Finding(status="assumption", text=f"Roads are taken to be {p.road_factor:g} times the straight line, driven at {p.speed_kmh:g} km/h all day. Real road distances can be given as a distances file."))
        return f"The plan serves {served} of {len(net.places) - 1} stops with {m['vehicles_used']} of {len(net.vehicles)} vehicles, at a cost of {m['cost']:,.2f}{far}.", findings
