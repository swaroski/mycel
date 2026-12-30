from __future__ import annotations

import itertools
import math
import time
from typing import Any

import numpy as np
from pydantic import Field

from mycel import compute
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import constraints, simulation, tables

from .check import check

MOST_ROADS, MOST_ORIGINS, EVERY = 5000, 1000, 6
FINE, ROUGH = 1e-5, 1e-4


class Params(Strict):
    show: int = Field(5, ge=1, le=50, description="How many of the worst roads to name in the findings")
    simulate: bool = Field(False, description="Also drive the vehicles one by one, to see queues grow and clear")
    period_minutes: float = Field(60, gt=0, le=1440, description="How long the period is that capacity and trips cover, for the simulation")


def above(raw: str) -> float:
    value = tables.number(raw)
    if value <= 0:
        raise ValueError(f"{raw!r} is not above zero")
    return value


class Data:
    def __init__(self, problem: Problem, params: Params):
        from . import model

        self.params, self.seed = params, problem.seed
        optional = {"b": tables.positive, "power": tables.positive, "add": above, "cost": tables.positive}
        self.roads = tables.read(problem.datasets["roads"], {"from": tables.text, "to": tables.text, "capacity": above, "minutes": tables.positive}, optional)
        trips = tables.read(problem.datasets["trips"], {"from": tables.text, "to": tables.text, "trips": tables.positive})
        if len(self.roads) > MOST_ROADS:
            raise TooLarge(f"There are {len(self.roads)} roads, and this solver takes {MOST_ROADS}. Leave out the small streets.")
        names: dict[str, int] = {}
        for r in self.roads:
            for end in (r["from"], r["to"]):
                names.setdefault(end, len(names))
            if r["power"] is not None and r["power"] < 1 and r["b"] != 0:
                raise NeedsInput(f"Line {r.line} of roads has a power of {r['power']:g}. It must be at least 1.")
            if (r["add"] is None) != (r["cost"] is None):
                raise NeedsInput(f"Line {r.line} of roads needs both `add` and `cost`, or neither.")
        for r in trips:
            for end in (r["from"], r["to"]):
                if end not in names:
                    raise NeedsInput(f"Line {r.line} of trips names {end}, and no road goes there.")
        self.inside = sum(r["trips"] for r in trips if r["from"] == r["to"])
        going = [r for r in trips if r["from"] != r["to"] and r["trips"] > 0]
        if not going:
            raise NeedsInput("There are no trips from one place to another.")
        origins = {o: i for i, o in enumerate(sorted({names[r["from"]] for r in going}))}
        if len(origins) > MOST_ORIGINS:
            raise TooLarge(f"Trips start in {len(origins)} places, and this solver takes {MOST_ORIGINS}. Join small places that lie together.")
        table = np.zeros((len(origins), len(names)))
        for r in going:
            table[origins[names[r["from"]]], names[r["to"]]] += r["trips"]
        get = lambda k, d=0.0: np.array([d if r[k] is None else r[k] for r in self.roads], dtype=float)  # noqa: E731
        self.going = [(names[r["from"]], names[r["to"]], r["trips"]) for r in going]
        self.net = model.Network(np.array([names[r["from"]] for r in self.roads]), np.array([names[r["to"]] for r in self.roads]), get("minutes"), get("capacity"), get("b", 0.15), np.maximum(1.0, get("power", 4.0)), len(names), np.array(list(origins)), table)
        self.free_way, self.free_flow = self.net.quickest(self.net.free)
        places, starts = list(names), list(origins)
        cut = [f"{places[starts[i]]} to {places[j]}" for i, j in zip(*np.nonzero((table > 0) & ~np.isfinite(self.free_way)))]
        if cut:
            more = f" and {len(cut) - 5} more" if len(cut) > 5 else ""
            raise Infeasible([f"No road leads from {', '.join(cut[:5])}{more}."], [Check(name="infeasible", kind="constraint", passed=True, detail="read from the roads")])
        self.budget = constraints.at_most(problem).get("budget")
        self.add, self.cost = get("add"), get("cost")
        self.works = [i for i in np.flatnonzero(self.add > 0).tolist()]
        if self.budget is not None and not self.works:
            raise NeedsInput("There is a budget and nothing to spend it on. Give `add` and `cost` for the works you are considering.")


class TrafficPlanner(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("scipy")
        return Data(problem, params)

    def _net(self, data: Data, chosen: tuple[int, ...]):
        more = np.zeros(len(data.roads))
        more[list(chosen)] = data.add[list(chosen)]
        return data.net.widened(more)

    def _candidate(self, data: Data, name: str, flow: np.ndarray, gap: float | None, chosen: tuple[int, ...] = ()) -> Candidate:
        net = self._net(data, chosen)
        minutes = net.minutes(flow)
        lost = flow * (minutes - net.free) / 60
        rows = [
            {"from": r["from"], "to": r["to"], "flow": float(f"{f:.12g}"), "minutes": round(float(m), 6), "full": round(float(f / c), 4), "hours_lost": round(float(h), 4), "widened": i in chosen}
            for i, (r, f, m, c, h) in enumerate(zip(data.roads, flow, minutes, net.capacity, lost))
        ]
        totals = {"vehicle_hours": float((flow * minutes).sum() / 60), "hours_lost": float(lost.sum()), "cost": float(data.cost[list(chosen)].sum()), "gap": gap}
        metrics = {"vehicle_hours": round(totals["vehicle_hours"], 3), "hours_lost": round(totals["hours_lost"], 3), "cost": totals["cost"]}
        if gap is not None:
            metrics["gap"] = round(gap, 8)
        return Candidate(name=name, solution={"roads": rows, "totals": totals, "works": []}, metrics=metrics, score=totals["vehicle_hours"])

    def baseline(self, data: Data) -> Candidate:
        """Everyone on the way that is quickest when the roads are empty."""
        return self._candidate(data, "as if the roads were empty", data.free_flow, None)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        from . import model

        until = time.perf_counter() + seconds * 0.85
        today = model.balance(data.net, seconds * 0.3, FINE)
        hours = lambda net, flow: float((net.minutes(flow) * flow).sum() / 60)  # noqa: E731
        now, tried = hours(data.net, today.flow), {(): today.flow}

        def saved(chosen: tuple[int, ...]) -> float:
            if chosen not in tried:
                near = max((k for k in tried if set(k) <= set(chosen)), key=len)
                net = self._net(data, chosen)
                tried[chosen] = model.balance(net, max(0.05, (until - time.perf_counter()) / 4), ROUGH, tried[near]).flow
            return now - hours(self._net(data, chosen), tried[chosen])

        alone = {i: saved((i,)) for i in data.works if time.perf_counter() < until}
        chosen, every = (), False
        if data.budget is not None:
            fits = lambda c: float(data.cost[list(c)].sum()) <= data.budget + 1e-9  # noqa: E731
            if len(data.works) <= EVERY:
                sets = [c for n in range(1, len(data.works) + 1) for c in itertools.combinations(data.works, n) if fits(c)]
                done = [c for c in sets if time.perf_counter() < until and saved(c) is not None]
                every = len(done) == len(sets)
                chosen = max([(), *done], key=lambda c: saved(c) if c else 0.0)
            else:
                # Once by time saved for the money and once by time saved, since either can miss.
                for worth in (lambda i, gain: gain / max(float(data.cost[i]), 1e-9), lambda i, gain: gain):
                    mine: tuple[int, ...] = ()
                    while time.perf_counter() < until:
                        open_ = sorted((i for i in alone if i not in mine and fits((*mine, i))), key=lambda i: -worth(i, alone[i]))[:4]
                        gains = {i: saved(tuple(sorted((*mine, i)))) - (saved(mine) if mine else 0.0) for i in open_ if time.perf_counter() < until}
                        step = max(gains, key=lambda i: worth(i, gains[i]), default=None)
                        if step is None or gains[step] <= 0:
                            break
                        mine = tuple(sorted((*mine, step)))
                    chosen = max(chosen, mine, key=lambda c: saved(c) if c else 0.0)
        cut = time.perf_counter() > until
        end = model.balance(self._net(data, chosen), max(1.0, seconds * 0.15), FINE, tried[chosen]) if chosen else today
        best = self._candidate(data, "drivers settled on their ways", end.flow, end.gap, chosen)
        best.time_limited = cut or max(end.gap, today.gap) > ROUGH
        if chosen:
            best.solution["today"] = {"flow": [float(f"{f:.12g}") for f in today.flow], "vehicle_hours": now, "gap": today.gap}
            best.metrics["hours_saved"] = round(now - best.solution["totals"]["vehicle_hours"], 3)
        best.solution["works"] = [
            {"from": data.roads[i]["from"], "to": data.roads[i]["to"], "cost": float(data.cost[i]), "saves_hours": round(alone[i], 3) if i in alone else None, "chosen": i in chosen}
            for i in sorted(data.works, key=lambda i: -alone.get(i, -math.inf))
        ]
        best.solution["tried_every_set"] = every
        if data.params.simulate:
            best.solution["simulation"] = [self._drive(data, "today", ())] + ([self._drive(data, "with the works", chosen)] if chosen else [])
        return [best]

    def _drive(self, data: Data, name: str, chosen: tuple[int, ...]) -> dict[str, Any]:
        net = self._net(data, chosen)
        t = simulation.traffic(net.tail, net.head, net.free, net.capacity, data.going, data.params.period_minutes, data.seed)
        worst = [i for i in np.argsort(-t.queueing, kind="stable")[:10].tolist() if t.queueing[i] > 0]
        return {
            "case": name, "trips": round(t.trips, 3), "vehicle_hours": round(t.vehicle_hours, 3), "hours_queueing": round(float(t.queueing.sum()), 3), "minutes_until_clear": round(t.cleared, 2),
            "queues": [{"from": data.roads[i]["from"], "to": data.roads[i]["to"], "longest": round(float(t.longest[i]), 1), "hours": round(float(t.queueing[i]), 3)} for i in worst],
        }

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, s = best.metrics, best.solution
        worst = sorted((r for r in s["roads"] if r["hours_lost"] > 0), key=lambda r: -r["hours_lost"])
        findings = [Finding(status="verified", text=f"{r['from']} to {r['to']} costs drivers {r['hours_lost']:,.4g} hours. It carries {r['flow']:,.0f}, which is {r['full']:.0%} of its capacity.") for r in worst[: data.params.show]]
        if worst:
            half, total = 0, 0.0
            while total < m["hours_lost"] / 2 and half < len(worst):
                total += worst[half]["hours_lost"]
                half += 1
            findings.append(Finding(status="verified", text=f"{half} of {len(s['roads'])} roads account for half of all the time lost."))
        findings.append(Finding(status="verified", text=f"All drivers together could save less than {max(math.ceil(m['gap'] * 1e4), 1) / 1e4:.2%} of their time by changing their way."))
        chosen = [w for w in s["works"] if w["chosen"]]
        if chosen:
            findings.append(Finding(status="estimate", text="Every set of works within the budget was tried, and this one saves the most." if s["tried_every_set"] else "The works were chosen one after another. Not every set was tried, so a better one may exist."))
        for x in s.get("simulation", []):
            late, first = x["minutes_until_clear"] - data.params.period_minutes, next(iter(x["queues"]), None)
            findings.append(Finding(status="estimate", text=f"Driven one by one {x['case']}, vehicles take {x['vehicle_hours']:,.4g} hours, and the last arrives {late:,.0f} minutes after the period ends." + (f" The worst queue is at the end of {first['from']} to {first['to']}, with up to {first['longest']:,.0f} vehicles." if first else " No queue forms.")))
        if len(s.get("simulation", [])) == 2:
            before, after = (x["vehicle_hours"] for x in s["simulation"])
            if after >= before:
                findings.append(Finding(status="uncertain", text="The works save time by the formula and none in the simulation. Look at the queues before you decide."))
        for w in s["works"]:
            if w["saves_hours"] is not None and w["saves_hours"] < -1e-4 * m["vehicle_hours"]:
                findings.append(Finding(status="estimate", text=f"More room from {w['from']} to {w['to']} would cost drivers {-w['saves_hours']:,.1f} hours, because it draws traffic onto roads that are already full."))
        if data.inside:
            findings.append(Finding(status="uncertain", text=f"{data.inside:,.0f} trips start and end in the same place and are not on any road here."))
        findings.append(Finding(status="assumption", text="Drivers know the quickest way and take it, and the number of trips does not change."))
        if chosen:
            names = ", ".join(f"{w['from']} to {w['to']}" for w in chosen[:4]) + (f" and {len(chosen) - 4} more" if len(chosen) > 4 else "")
            return f"Widen {names} for {m['cost']:,.0f}. Drivers then save {m['hours_saved']:,.4g} of {s['today']['vehicle_hours']:,.4g} hours.", findings
        if data.budget is not None:
            return "None of the works within the budget saves drivers any time.", findings
        lead = f" The worst is {worst[0]['from']} to {worst[0]['to']}." if worst else ""
        return f"Drivers spend {m['vehicle_hours']:,.4g} hours on the road, and {m['hours_lost']:,.4g} of them are lost to traffic.{lead}", findings
