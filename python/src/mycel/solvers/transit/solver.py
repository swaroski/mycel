from __future__ import annotations

import itertools
import math
import time
from typing import Any

from pydantic import Field, field_validator

from mycel import compute
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from .check import check

MOST_LINES, MOST_PAIRS = 40, 3000
EVERY = 200_000  # plans up to which all of them are tried when none seems to work


class Params(Strict):
    capacity: float = Field(70, gt=0, description="Passengers one bus holds, seated and standing")
    layover: float = Field(5, ge=0, description="Minutes a bus stands at each end of its line")
    change: float = Field(5, ge=0, description="What changing buses counts for in minutes, on top of the second wait")
    lost: float = Field(60, gt=0, description="Minutes that count for somebody who does not ride, because no way is quicker than this")
    frequencies: list[float] = Field([1, 2, 3, 4, 5, 6, 8, 10, 12, 15], min_length=1, max_length=16, description="Buses per hour to choose from, in each direction. Add 0 if a line may be dropped")

    @field_validator("frequencies")
    @classmethod
    def _rising(cls, value: list[float]) -> list[float]:
        if min(value) < 0 or max(value) > 60 or max(value) == 0:
            raise ValueError("frequencies are buses per hour, from 0 to 60")
        return sorted(set(value))


class Data:
    def __init__(self, problem: Problem, params: Params):
        import numpy as np

        from . import model

        rows = tables.read(problem.datasets["lines"], {"line": tables.text, "stop": tables.text}, {"minutes": tables.positive})
        trips = tables.read(problem.datasets["demand"], {"from": tables.text, "to": tables.text, "passengers": tables.positive})
        self.lines: dict[str, list[str]] = {}
        self.at: dict[str, list[float]] = {}
        ask = []
        for r in rows:
            stops, at = self.lines.setdefault(r["line"], []), self.at.setdefault(r["line"], [])
            if r["stop"] in stops:
                ask.append(f"lines line {r.line}: {r['line']} calls at {r['stop']} twice. Split a line that goes round into two.")
            if stops and r["minutes"] is None:
                ask.append(f"lines line {r.line}: give the minutes from {stops[-1]} to {r['stop']}.")
            at.append((at[-1] + (r["minutes"] or 0.0)) if stops else 0.0)
            stops.append(r["stop"])
        ask += [f"{name} has one stop only." for name, stops in self.lines.items() if len(stops) < 2]
        known, seen = {s for stops in self.lines.values() for s in stops}, set()
        for r in trips:
            if r["from"] == r["to"] or (r["from"], r["to"]) in seen:
                ask.append(f"demand line {r.line}: {r['from']} to {r['to']} is there twice, or goes nowhere.")
            if lost := [s for s in (r["from"], r["to"]) if s not in known]:
                ask.append(f"demand line {r.line}: no line calls at {lost[0]}. Write it as in lines, or leave the row out.")
            seen.add((r["from"], r["to"]))
        limits = {c.name: c for c in problem.limits()}
        if "buses" not in limits:
            ask.append("Say how many buses there are, as `buses <= number`.")
        if any(c.op != "<=" or c.value <= 0 for c in limits.values()):
            ask.append("Give limits as `buses <= number` and `load <= 100%`.")
        if not sum(r["passengers"] for r in trips):
            ask.append("Nobody wants to ride. Fill in `passengers`.")
        if ask:
            raise NeedsInput(ask[:6])
        if len(self.lines) > MOST_LINES or len(trips) > MOST_PAIRS:
            raise TooLarge(f"There are {len(self.lines)} lines and {len(trips)} pairs of stops, and this solver takes {MOST_LINES} and {MOST_PAIRS}. Join stops that lie together.")
        self.params, self.trips, self.seed, self.names = params, trips, problem.seed, list(self.lines)
        self.cycle = [2 * self.at[a][-1] + 2 * params.layover for a in self.names]
        # Every way with at most one change. For each two lines, the change that rides least counts.
        self.ways: list[tuple[int, int, str]] = []  # line, second line or -1, where to change
        pair, minutes, rides, start = [], [], [], {}
        for k, name in enumerate(self.names):
            start[k] = sum(2 * (len(self.lines[n]) - 1) for n in self.names[:k])

        def leg(k: int, a: str, b: str) -> tuple[float, range]:
            stops, at = self.lines[self.names[k]], self.at[self.names[k]]
            i, j = stops.index(a), stops.index(b)
            return abs(at[i] - at[j]), range(start[k] + i, start[k] + j) if i < j else range(start[k] + len(stops) - 1 + j, start[k] + len(stops) - 1 + i)

        for p, r in enumerate(trips):
            a, b = r["from"], r["to"]
            for k in range(len(self.names)):
                if a not in self.lines[self.names[k]]:
                    continue
                if b in self.lines[self.names[k]]:
                    found = [(leg(k, a, b)[0], k, -1, "", [leg(k, a, b)[1]])]
                else:
                    found = []
                    for n in range(len(self.names)):
                        both = [s for s in self.lines[self.names[n]] if s in self.lines[self.names[k]] and s != b] if b in self.lines[self.names[n]] and n != k else []
                        if both:
                            spent, stop = min((round(leg(k, a, s)[0] + leg(n, s, b)[0], 9), s) for s in both)
                            found.append((spent + params.change, k, n, stop, [leg(k, a, stop)[1], leg(n, stop, b)[1]]))
                for spent, first, second, stop, legs in found:
                    pair.append(p)
                    minutes.append(spent)
                    rides.append([v for part in (*legs, range(0))[:2] for v in (part.start, part.stop)])
                    self.ways.append((first, second, stop))
        if not self.ways:
            raise NeedsInput("No line joins any of the pairs in demand, not even with one change.")
        rates = params.frequencies
        buses = np.array([[math.ceil(f * c / 60 - 1e-9) for f in rates] for c in self.cycle])
        self.stretch = [(k, d, i) for k, n in enumerate(self.names) for d in (0, 1) for i in range(len(self.lines[n]) - 1)]
        self.net = model.Net(
            np.array([r["passengers"] for r in trips]), np.array(pair), np.array(minutes), np.array([w[0] for w in self.ways]), np.array([w[1] for w in self.ways]), np.array(rides),
            np.array([k for k, _, _ in self.stretch]), buses, rates, int(limits["buses"].value), params.capacity * (limits["load"].value if "load" in limits else 1.0), params.lost,
        )
        least = int(buses[:, 0].sum())
        if least > self.net.fleet:
            self.fault = f"Every line at {rates[0]:g} buses an hour takes {least} buses, and there are {self.net.fleet}. Allow {least}, or add 0 to frequencies so that lines may be dropped."
        else:
            self.fault = ""


class PublicTransit(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("highs")
        data = Data(problem, params)
        if data.fault:
            raise Infeasible([data.fault], [Check(name="infeasible", kind="constraint", passed=True, detail="read from the running times")])
        return data

    def _candidate(self, data: Data, name: str, pick: Any) -> Candidate:
        from .model import fleet, ride

        net, p = data.net, data.params
        total, way, load = ride(net, pick)
        rate = [net.rate[k] for k in pick]
        lines, rows, carried, waited, changed = [], [], 0.0, 0.0, 0.0
        riders = [0.0] * len(rate)
        for r, w, n in zip(data.trips, way, net.demand):
            row = {"from": r["from"], "to": r["to"], "passengers": float(n), "line": "", "change_at": "", "then": "", "waiting": 0.0, "minutes": p.lost}
            if w >= 0:
                a, b, stop = data.ways[w]
                wait = 30 / rate[a] + (30 / rate[b] if b >= 0 else 0.0)
                row |= {"line": data.names[a], "change_at": stop, "then": data.names[b] if b >= 0 else "", "waiting": round(wait, 4), "minutes": round(float(net.minutes[w]) + wait, 4)}
                carried, waited, changed = carried + n, waited + n * wait, changed + n * (b >= 0)
                for k in {a, b} - {-1}:
                    riders[k] += n
            rows.append(row)
        for k, line in enumerate(data.names):
            most = max(float(load[s]) for s, (x, _, _) in enumerate(data.stretch) if x == k)
            full = most / (rate[k] * p.capacity) if rate[k] else 0.0
            lines.append({"line": line, "per_hour": rate[k], "every_minutes": round(60 / rate[k], 2) if rate[k] else None, "round_trip": round(data.cycle[k], 2), "buses": int(net.buses[k, pick[k]]), "riders": round(riders[k], 3), "busiest_stretch": round(most, 3), "load": round(full, 4)})
        everybody = float(net.demand.sum())
        totals = {"passenger_minutes": round(total, 3), "minutes_per_passenger": round(total / everybody, 4), "waiting_per_rider": round(waited / carried, 4) if carried else 0.0, "carried": round(float(carried), 3), "not_carried": round(everybody - float(carried), 3), "changing": round(float(changed), 3), "buses": fleet(net, pick), "highest_load": max(x["load"] for x in lines)}
        metrics = {k: totals[k] for k in ("minutes_per_passenger", "waiting_per_rider", "not_carried", "highest_load", "buses")}
        return Candidate(name=name, solution={"lines": lines, "trips": rows, "totals": totals}, metrics=metrics, score=round(total, 3))

    def _by_load(self, data: Data) -> Any:
        """Every line at the lowest frequency, then one step more for the fullest, while there are buses."""
        import numpy as np

        from .model import fleet, ride

        net = data.net
        pick = np.zeros(len(data.names), dtype=int)
        while True:
            _, _, load = ride(net, pick)
            full = [max(float(load[s]) for s, (x, _, _) in enumerate(data.stretch) if x == k) / max(net.rate[pick[k]], 1e-3) for k in range(len(pick))]
            for k in sorted(range(len(pick)), key=lambda k: (-full[k], net.rate[pick[k]], k)):
                more = pick.copy()
                more[k] += 1
                if more[k] < len(net.rate) and fleet(net, more) <= net.fleet:
                    pick = more
                    break
            else:
                return pick

    def baseline(self, data: Data) -> Candidate:
        return self._candidate(data, "more buses where they are fullest", self._by_load(data))

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        import numpy as np

        from .model import excess, fleet, floor, improve, ride

        net, began = data.net, time.monotonic()
        until = lambda share: lambda: time.monotonic() > began + seconds * share  # noqa: E731
        luck = np.random.default_rng(data.seed)
        pick, over, total = improve(net, self._by_load(data), until(0.4), luck)
        late = until(0.4)()
        if over and len(net.rate) ** len(data.names) <= EVERY:
            plans = [np.array(p) for p in itertools.product(range(len(net.rate)), repeat=len(data.names))]
            good = [(ride(net, p)[0], n) for n, p in enumerate(plans) if fleet(net, p) <= net.fleet and not excess(net, p, ride(net, p)[2])]
            if not good:
                raise Infeasible([f"With {net.fleet} buses, no choice of frequencies keeps every bus within its load.", self._enough(data, luck)], [Check(name="infeasible", kind="constraint", passed=True, detail=f"all {len(plans):,} plans tried")])
            pick, over, total = plans[min(good)[1]], 0.0, min(good)[0]
        other, bound = floor(net, max(1.0, seconds * 0.45))
        if other is not None and fleet(net, other) <= net.fleet:
            found = improve(net, other, until(0.95), luck)
            if found[1:] < (over, total - 1e-7):
                pick, over, total = found
        gap = max(0.0, total - bound) / total if total else 0.0
        best = self._candidate(data, "least time for all", pick)
        best.metrics |= {"gap": round(gap, 5), "proven_optimal": not over and gap < 1e-5}
        best.time_limited = late or time.monotonic() > began + seconds * 0.44 and gap >= 1e-5
        return [best]

    def _enough(self, data: Data, luck: Any) -> str:
        from dataclasses import replace

        from .model import improve

        for more in range(data.net.fleet + 1, data.net.fleet * 4 + 10):
            wide = replace(data.net, fleet=more)
            data.net, old = wide, data.net
            start = self._by_load(data)
            data.net = old
            if not improve(wide, start, lambda: False, luck)[1]:
                return f"With {more} buses it can be done."
        return "Longer buses or more frequent choices are needed."

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, b, s = best.metrics, baseline.metrics, best.solution
        t = s["totals"]
        also = " but overfills some buses" if b["highest_load"] * data.params.capacity > data.net.room + 1e-6 else ""
        findings = [Finding(status="verified", text=f"Adding buses where they are fullest takes {b['minutes_per_passenger']:.4g} minutes per passenger{also}, against {m['minutes_per_passenger']:.4g} here.")]
        findings.append(Finding(status="estimate", text="The optimizer reports that no other choice of frequencies is quicker." if m["proven_optimal"] else f"The optimizer reports that no choice of frequencies can be quicker by more than {m['gap']:.1%}."))
        full = max(s["lines"], key=lambda x: x["load"])
        findings.append(Finding(status="verified", text=f"The fullest bus is on {full['line']}, at {full['load']:.0%} of its room on the busiest stretch."))
        if t["not_carried"]:
            worst = sorted((r for r in s["trips"] if not r["line"]), key=lambda r: -r["passengers"])
            findings.append(Finding(status="verified", text=f"{t['not_carried']:g} passengers an hour have no way with at most one change that takes less than {data.params.lost:g} minutes. Most go from {worst[0]['from']} to {worst[0]['to']}."))
        gone = [x["line"] for x in s["lines"] if not x["per_hour"]]
        if gone:
            findings.append(Finding(status="verified", text=f"These lines are dropped: {', '.join(gone)}."))
        choice = sum(n for p, n in enumerate(data.net.demand) if sum(w[1] < 0 for w, q in zip(data.ways, data.net.pair) if q == p) > 1)
        if choice:
            findings.append(Finding(status="uncertain", text=f"{choice / data.net.demand.sum():.0%} of the passengers have more than one direct line. They can take the first that comes, so they wait less than told here, and the lines share them."))
        findings.append(Finding(status="assumption", text="Passengers come at random and wait half the time between two buses, and each takes the way that is quickest on average."))
        return f"Runs {t['buses']} buses on {sum(x['per_hour'] > 0 for x in s['lines'])} lines. A passenger needs {m['minutes_per_passenger']:.4g} minutes on average, of which {t['waiting_per_rider']:.3g} waiting.", findings
