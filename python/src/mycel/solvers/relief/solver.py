from __future__ import annotations

import heapq
import math
from dataclasses import replace
from typing import Any

from pydantic import Field

from mycel import compute
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from .check import check

MOST = 25_000  # flows on a road in one direction, per item and period
ROADS_TRIED = 12


class Params(Strict):
    periods: int = Field(3, ge=1, le=60, description="How many periods to plan, for example days")
    load: float = Field(10, gt=0, description="Tons that one truck carries")


def opening(raw: str) -> float:
    """The first period in which a road is open."""
    if raw.lower() in ("never", "closed"):
        return math.inf
    if (value := tables.whole(raw)) < 1:
        raise ValueError(f"{raw!r} is not a period. Count from 1, or write never")
    return value


class Data:
    def __init__(self, problem: Problem, params: Params):
        from . import model

        text, amount, whole = tables.text, tables.positive, tables.whole
        depots = tables.read(problem.datasets["depots"], {"depot": text, "item": text, "tons": amount}, {"period": whole})
        needs = tables.read(problem.datasets["needs"], {"place": text, "item": text, "tons": amount}, {"priority": amount, "period": whole})
        roads = tables.read(problem.datasets["roads"], {"from": text, "to": text, "hours": amount}, {"tons_per_period": amount, "opens": opening})
        ask, names = [], list(dict.fromkeys(n for r in roads for n in (r["from"], r["to"])))
        for role, column, rows in (("depots", "depot", depots), ("needs", "place", needs)):
            for r in rows:
                if r[column] not in names:
                    ask.append(f"{role} line {r.line}: no road leads to {r[column]}. Add its roads, or write its name as in roads.")
                if r["period"] is not None and not 1 <= r["period"] <= params.periods:
                    ask.append(f"{role} line {r.line}: period {r['period']} is not one of the {params.periods} that are planned.")
        pairs = set()
        for r in roads:
            if r["from"] == r["to"] or frozenset((r["from"], r["to"])) in pairs:
                ask.append(f"roads line {r.line}: {r['from']} to {r['to']} is there twice, or leads back to itself. A road counts for both directions.")
            pairs.add(frozenset((r["from"], r["to"])))
            if not r["hours"]:
                ask.append(f"roads line {r.line}: {r['from']} to {r['to']} takes no time. Give its hours.")
        limits = {c.name: c for c in problem.limits()}
        for c in limits.values():
            if c.op != {"truck_hours": "<=", "lowest_share": ">="}[c.name] or c.value < 0 or (c.name == "lowest_share" and c.value > 1):
                ask.append("Give limits as `truck_hours <= number` or `lowest_share >= 40%`, from 0 to 100%.")
        stock, need, weight = {}, {}, {}
        for r in depots:
            row = stock.setdefault((r["depot"], r["item"]), [0.0] * params.periods)
            for t in range((r["period"] or 1) - 1, params.periods) if not ask else ():
                row[t] += r["tons"]
        for r in needs:
            key = (r["place"], r["item"])
            row = need.setdefault(key, [0.0] * params.periods)
            for t in range((r["period"] or 1) - 1, params.periods) if not ask else ():
                row[t] += r["tons"]
            if weight.setdefault(key, 1.0 if r["priority"] is None else r["priority"]) != (1.0 if r["priority"] is None else r["priority"]):
                ask.append(f"needs line {r.line}: {r['place']} has another priority for {r['item']} in an earlier line.")
        if not ask and not sum(v[-1] for v in need.values()):
            ask.append("Nobody needs anything. Fill in `tons` in needs.")
        if ask:
            raise NeedsInput(ask[:6])
        items = {i for _, i in need}
        size = 2 * len(roads) * len(items) * params.periods
        if size > MOST:
            raise TooLarge(f"{len(roads)} roads, {len(items)} items and {params.periods} periods are too much for one plan. Join items that travel together, or plan fewer periods.")
        at = {n: k for k, n in enumerate(names)}
        self.closed = [k for k, r in enumerate(roads) if (r["opens"] or 1) > 1]
        self.net = model.Net(
            names, [(at[r["from"]], at[r["to"]], r["hours"], math.inf if r["tons_per_period"] is None else r["tons_per_period"], (r["opens"] or 1) - 1) for r in roads],
            {(at[d], i): v for (d, i), v in stock.items()}, {(at[p], i): v for (p, i), v in need.items() if v[-1]}, {(at[p], i): v for (p, i), v in weight.items()},
            params.periods, params.load, limits["truck_hours"].value if "truck_hours" in limits else None, limits["lowest_share"].value if "lowest_share" in limits else None,
        )
        self.clearing: list[tuple[str, float]] = []


def ways(net: Any, t: int, start: int, room: list[float]) -> dict[int, tuple[float, list[int]]]:
    """The quickest open way from one place to all others, over roads with room left, as places passed."""
    best, queue = {}, [(0.0, start, [start])]
    while queue:
        hours, at, way = heapq.heappop(queue)
        if at in best:
            continue
        best[at] = hours, way
        for r, (a, b, h, _, opens) in enumerate(net.roads):
            if opens <= t and room[r] > 1e-9 and at in (a, b) and (to := b if at == a else a) not in best:
                heapq.heappush(queue, (hours + h, to, [*way, to]))
    return best


class DisasterLogistics(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("highs")
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, trips: list[tuple[int, str, list[int], float]], rest: dict[str, Any]) -> Candidate:
        net, names = data.net, data.net.places
        hours = {frozenset(r[:2]): r[2] for r in net.roads}
        rows, got, used = [], {k: [0.0] * net.periods for k in net.need}, [0.0] * net.periods
        for t, item, way, tons in sorted(trips, key=lambda x: (x[0], x[1], names[x[2][-1]], x[2])):
            if (tons := round(tons, 4)) <= 0:
                continue
            long = sum(hours[frozenset(p)] for p in zip(way, way[1:]))
            rows.append({"period": t + 1, "item": item, "depot": names[way[0]], "place": names[way[-1]], "tons": tons, "route": " > ".join(names[p] for p in way), "hours_one_way": round(long, 4), "truck_hours": round(2 * long * tons / net.load, 4)})
            used[t] += 2 * long * tons / net.load
            for u in range(t, net.periods):
                got[way[-1], item][u] += tons
        places, waiting, weighted = [], 0.0, 0.0
        for (p, i), want in net.need.items():
            lack = sum(w - g for w, g in zip(want, got[p, i]))
            waiting, weighted = waiting + lack, weighted + lack * net.weight[p, i]
            places.append({"place": names[p], "item": i, "priority": net.weight[p, i], "needed": want[-1], "delivered": round(got[p, i][-1], 4), "share": round(got[p, i][-1] / want[-1], 4), "ton_periods_waiting": round(lack, 4)})
        needed, brought = sum(v[-1] for v in net.need.values()), sum(v[-1] for v in got.values())
        totals = {"needed": round(needed, 4), "delivered": round(brought, 4), "waiting": round(waiting, 4), "weighted_waiting": round(weighted, 4), "lowest_share": min(p["share"] for p in places), "truck_hours": round(sum(used), 4)}
        solution = {"deliveries": rows, "places": places, "periods": [{"period": t + 1, "truck_hours": round(h, 4)} for t, h in enumerate(used)], "totals": totals, **rest}
        metrics = {k: totals[k] for k in ("delivered", "weighted_waiting", "lowest_share", "truck_hours")} | {"share_met": round(brought / needed, 4)}
        return Candidate(name=name, solution=solution, metrics=metrics, score=round(weighted + 1e-4 * sum(used), 6))

    def baseline(self, data: Data) -> Candidate:
        """Period by period, the most urgent place first, from the nearest depot that still has some."""
        net, trips, sent = data.net, [], dict.fromkeys(data.net.stock, 0.0)
        got = dict.fromkeys(net.need, 0.0)
        for t in range(net.periods):
            left, room = math.inf if net.hours is None else net.hours, [r[3] for r in net.roads]
            for p, i in sorted(net.need, key=lambda k: (-net.weight[k], k)):
                while net.need[p, i][t] - got[p, i] > 1e-9 and left > 1e-9:
                    near = ways(net, t, p, room)
                    reach = [(near[d][0], d, near[d][1][::-1]) for (d, item), have in net.stock.items() if item == i and have[t] - sent[d, i] > 1e-9 and d in near]
                    if not reach:
                        break
                    h, d, way = min(reach)
                    on = [r for r, road in enumerate(net.roads) if set(road[:2]) in [set(s) for s in zip(way, way[1:])]]
                    tons = min([net.need[p, i][t] - got[p, i], net.stock[d, i][t] - sent[d, i], left * net.load / (2 * h) if h else math.inf, *(room[r] for r in on)])
                    left -= 2 * h * tons / net.load
                    sent[d, i] += tons
                    got[p, i] += tons
                    for r in on:
                        room[r] -= tons
                    trips.append((t, i, way, tons))
        return self._candidate(data, "most urgent first", trips, {})

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        import time

        from .model import solve

        ends, net = time.monotonic() + seconds * 0.4, data.net
        found = solve(net)
        if found.status != "optimal":
            self._explain(data)
            return []
        names = net.places
        prices = [{"what": k[0], "place": "", "to": "", "item": "", "period": 0, "price": v} | {
            "stock": lambda k: {"place": names[k[1]], "item": k[2], "period": k[3] + 1}, "least": lambda k: {"place": names[k[1]], "item": k[2]},
            "hours": lambda k: {"period": k[1] + 1}, "road": lambda k: {"place": names[net.roads[k[1]][0]], "to": names[net.roads[k[1]][1]], "period": k[2] + 1},
        }[k[0]](k) for k, v in found.prices.items()]
        best = self._candidate(data, "least waiting", found.trips, {"prices": prices, "bound": found.cost})
        best.metrics["proven_optimal"] = True
        data.clearing = []
        for r in data.closed[:ROADS_TRIED]:
            if time.monotonic() > ends:
                break
            other = solve(replace(net, roads=[(*road[:4], 0) if k == r else road for k, road in enumerate(net.roads)]))
            if other.status == "optimal":
                data.clearing.append((f"{names[net.roads[r][0]]} to {names[net.roads[r][1]]}", found.cost - other.cost))
        return [best]

    def _explain(self, data: Data) -> None:
        from .model import solve

        net, reasons = data.net, []
        reach = {(to, i) for (d, i) in net.stock for to in ways(net, net.periods - 1, d, [r[3] for r in net.roads])}
        away = [f"{net.places[p]} ({i})" for p, i in net.need if (p, i) not in reach]
        if away:
            raise Infeasible([f"No open road leads from a depot with the right goods to {', '.join(away[:5])}, so its share stays 0%."], [Check(name="infeasible", kind="constraint", passed=True, detail="read from the roads")])
        share = solve(net, "share")
        reasons.append(f"The largest lowest_share that can be kept is {math.floor(share.value * 1000) / 10:g}%." if share.status == "optimal" else "The limits clash.")
        if net.hours is not None and (more := solve(replace(net, hours=None), "hours")).status == "optimal":
            reasons.append(f"Keeping {net.least:.0%} takes {math.ceil(more.value * 10) / 10:g} truck hours per period.")
        elif net.hours is not None:
            reasons.append("More trucks would not help, since the stock or the roads are the limit.")
        raise Infeasible(reasons, [Check(name="infeasible", kind="constraint", passed=True, detail="the linear program has no solution, which HiGHS proves")])

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, b, s, net = best.metrics, baseline.metrics, best.solution, data.net
        findings = [Finding(status="verified", text=f"Serving the most urgent place first gives {b['weighted_waiting']:,.4g} weighted tons times periods of waiting, against {m['weighted_waiting']:,.4g} here, which no other plan within the limits can beat.")]
        if net.least and baseline.metrics["lowest_share"] < net.least:
            findings.append(Finding(status="verified", text=f"That simple plan also leaves a place with {baseline.metrics['lowest_share']:.0%} of its need, below the limit of {net.least:.0%}."))
        low = sorted(s["places"], key=lambda p: (p["share"], -p["needed"]))
        short = [f"{p['place']} gets {p['share']:.0%} of its {p['item']}" for p in low if p["share"] < 0.9995]
        if short:
            findings.append(Finding(status="verified", text="Not everything can be met in time: " + ", ".join(short[:5]) + (f" and {len(short) - 5} more" if len(short) > 5 else "") + "."))
        for i in sorted({i for _, i in net.need}):
            have, want = sum(v[-1] for (_, x), v in net.stock.items() if x == i), sum(v[-1] for (_, x), v in net.need.items() if x == i)
            if have < want:
                findings.append(Finding(status="verified", text=f"The depots hold {have:g} tons of {i}, and {want:g} are needed. More trucks cannot close that gap."))
        clear = sorted((c for c in data.clearing if c[1] > 1e-3), key=lambda c: -c[1])
        if clear:
            findings.append(Finding(status="estimate", text=f"Of the closed roads, clearing {clear[0][0]} from the start would help most: {clear[0][1]:,.3g} less weighted waiting." + (f" Next is {clear[1][0]} with {clear[1][1]:,.3g}." if len(clear) > 1 else "")))
        busy = max((p for p in s["prices"] if p["what"] == "hours"), key=lambda p: p["price"], default=None)
        if busy:
            findings.append(Finding(status="estimate", text=f"Trucks are the limit. Ten more truck hours in period {busy['period']} would take away about {10 * busy['price']:,.3g} of weighted waiting."))
        findings.append(Finding(status="assumption", text="Trucks drive back empty, a part load counts as a part of a truck, and goods arrive in the period in which they leave."))
        findings.append(Finding(status="uncertain", text="Needs and road conditions change quickly after a disaster. Solve again when reports come in."))
        return f"Delivers {m['delivered']:,.4g} of {s['totals']['needed']:,.4g} tons in {net.periods} periods. Every place gets at least {m['lowest_share']:.0%} of each item it needs.", findings
