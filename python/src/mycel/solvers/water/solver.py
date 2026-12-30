from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import Field

from mycel import compute
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from .check import check

MOST = 20_000
LEVELS = (0.5, 0.7, 0.85, 1.15)
SMALL = 1e-6
ROUGH = 1e-4  # how close to the best a scenario has to be


class Params(Strict):
    goal: Literal["", "value", "shortage"] = Field("", description="Most value, or least shortage. Left out, it is value when the files say what water is worth")
    unit: str = Field("m³", max_length=20, description="The unit of the water, for the text")


def percent(raw: str) -> float:
    value = tables.positive(raw.rstrip("% "))
    if value >= 100:
        raise ValueError(f"{raw!r} is not a percentage below 100")
    return value / 100


def amount(value: float) -> str:
    return f"{value:,.0f}" if value >= 1000 else f"{value:.4g}"


class Data:
    def __init__(self, problem: Problem, params: Params):
        files, self.params, quantity = problem.datasets, params, tables.positive
        supply = tables.read(files["sources"], {"source": tables.text, "period": tables.text, "available": quantity}, {"cost": quantity, "most": quantity})
        wants = tables.read(files["demands"], {"user": tables.text, "period": tables.text, "demand": quantity}, {"minimum": quantity, "value": quantity, "response": quantity})
        self.periods, self.sources = list(dict.fromkeys(r["period"] for r in supply)), list(dict.fromkeys(r["source"] for r in supply))
        self.users = list(dict.fromkeys(r["user"] for r in wants))
        self.supply = {(r["source"], r["period"]): r for r in supply}
        self.wants = {(r["user"], r["period"]): r for r in wants}
        if len(self.supply) != len(supply) or len(self.wants) != len(wants):
            raise NeedsInput("Each source and each user can have only one row per period.")
        ask = [f"Line {r.line} of demands names the period {r['period']}, which sources does not have." for r in wants if r["period"] not in self.periods]
        ask += [f"Line {r.line} of demands has a minimum above the demand." for r in wants if (r["minimum"] or 0) > r["demand"]]
        # A gap or another order would mix up what is stored from one period to the next.
        ask += [f"Give {s} a row for each of the {len(self.periods)} periods, in the same order as the other sources. Write 0 where nothing comes." for s in self.sources if [r["period"] for r in supply if r["source"] == s] != self.periods]
        self.harvest = self._by_name(files, "harvests", "user", self.users, {"harvest": quantity}, {}, ask)
        self.store = self._by_name(files, "storage", "source", self.sources, {"capacity": quantity}, {"start": quantity, "end": quantity, "loss_percent": percent}, ask)
        for s, r in self.store.items():
            if max(r["start"] or 0, r["end"] or 0) > r["capacity"]:
                ask.append(f"{s} starts or ends with more than its capacity of {r['capacity']:g}.")
        if "links" in files:
            rows = tables.read(files["links"], {"source": tables.text, "user": tables.text}, {"loss_percent": percent})
            ask += [f"Line {r.line} of links names {r['source']} and {r['user']}, and one of them is not in the other files." for r in rows if r["source"] not in self.sources or r["user"] not in self.users]
            self.links = {(r["source"], r["user"]): r["loss_percent"] or 0.0 for r in rows}
        else:
            self.links = {(s, u): 0.0 for s in self.sources for u in self.users}
        priced = bool(self.harvest) or any(r["value"] is not None for r in wants)
        self.goal = params.goal or ("value" if priced else "shortage")
        for r in wants if self.goal == "value" else []:
            if r["user"] in self.harvest and (r["response"] is None or r["value"] is not None):
                ask.append(f"Line {r.line} of demands: {r['user']} has a harvest, so give its response and no value.")
            elif r["user"] not in self.harvest and r["value"] is None:
                ask.append(f"Line {r.line} of demands: say what a unit of water is worth to {r['user']} as `value`, or give its harvest.")
        self.budget, self.served = math.inf, 0.0
        for c in problem.limits():
            if c.op != {"budget": "<=", "served": ">="}[c.name] or c.value < 0 or c.name == "served" and c.value > 1:
                ask.append("Give the limits as `budget <= amount` and `served >= share`, with a share from 0 to 1.")
            elif c.name == "budget":
                self.budget = c.value
            else:
                self.served = c.value
        if ask:
            raise NeedsInput(ask[:5])
        self.total = sum(r["demand"] for r in wants)
        if not self.total:
            raise NeedsInput("Nobody wants any water. Fill in `demand`.")
        if (size := len(self.links) * len(self.periods)) > MOST:
            raise TooLarge(f"There are {size:,} combinations of source, user and period, and this solver takes {MOST:,}. Join users that are alike, or periods.")

    @staticmethod
    def _by_name(files: dict[str, str], role: str, key: str, known: list[str], needed: tables.Columns, more: tables.Columns, ask: list[str]) -> dict[str, tables.Row]:
        rows = tables.read(files[role], {key: tables.text, **needed}, more) if role in files else []
        ask += [f"Line {r.line} of {role} names {r[key]}, which is not in the other files." for r in rows if r[key] not in known]
        if len({r[key] for r in rows}) != len(rows):
            ask.append(f"{role} names a {key} twice.")
        return {r[key]: r for r in rows}


class WaterOptimizer(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("highs")
        return Data(problem, params)

    def _solve(self, d: Data, seconds: float, water: float = 1.0, aim: str = "plan") -> tuple[compute.Outcome, dict[tuple[str, str, str], float]]:
        """The best plan with a multiple of the water. Other aims look for the least `cost`, the
        highest share `served`, or the least water that is `missing` for the minimums."""
        m, plan = compute.LinearModel(), aim == "plan"
        take = {}
        for (s, u), loss in d.links.items():
            for p in d.periods:
                if (u, p) in d.wants:
                    price = d.supply[s, p]["cost"] or 0.0
                    worth = (d.wants[u, p]["value"] or 0.0) * (1 - loss) if u not in d.harvest else 0.0
                    # Among plans with the same shortage the cheaper one is taken.
                    cost = price - worth if plan and d.goal == "value" else price * SMALL / d.total if plan else price if aim == "cost" else 0.0
                    take[s, u, p] = m.var(0, math.inf, cost, False)
        into: dict[tuple[str, str], dict[int, float]] = {k: {} for k in d.wants}
        out: dict[tuple[str, str], dict[int, float]] = {}
        for (s, u, p), v in take.items():
            into[u, p][v] = 1 - d.links[s, u]
            out.setdefault((s, p), {})[v] = 1.0
        for k, r in d.wants.items():
            low = r["minimum"] or 0.0
            if aim == "missing" and low:
                m.add({**into[k], m.var(0, low, 1, False): 1}, low)
            elif low:
                m.add(into[k], low)
            m.add(into[k], high=r["demand"])
        for s in d.sources:
            before, kept = None, d.store.get(s)
            for i, p in enumerate(d.periods):
                r, used = d.supply[s, p], out.get((s, p), {})
                inflow = r["available"] * water
                if r["most"] is not None:
                    m.add(used, high=r["most"])
                if not kept:
                    m.add(used, high=inflow)
                    continue
                stays = 1 - (kept["loss_percent"] or 0.0)
                now = m.var((kept["end"] or 0.0) if i == len(d.periods) - 1 else 0.0, kept["capacity"], 0, False)
                # What is left over may be let go, so the balance is an upper limit.
                m.add({**used, now: 1.0, **({} if before is None else {before: -stays})}, high=inflow + ((kept["start"] or 0.0) * stays if before is None else 0.0))
                before = now
        if d.budget < math.inf and aim in ("plan", "served"):
            m.add({v: d.supply[s, p]["cost"] or 0.0 for (s, _, p), v in take.items()}, high=d.budget)
        share = m.var(0, 1, -1, False) if aim == "served" else None
        worst = m.var(0, 1, 1, False) if plan and d.goal == "shortage" else None
        for u in d.users:
            got = {v: a for p in d.periods for v, a in into.get((u, p), {}).items()}
            wanted = sum(d.wants[u, p]["demand"] for p in d.periods if (u, p) in d.wants)
            if share is not None:
                m.add({**got, share: -wanted}, 0)
            elif d.served and aim != "missing":
                m.add(got, d.served * wanted)
            if worst is not None:
                m.add({**got, worst: wanted}, wanted)
                for v, a in got.items():
                    m.cost[v] -= a / d.total
            if plan and d.goal == "value" and u in d.harvest:
                full, rows = d.harvest[u]["harvest"], [(p, d.wants[u, p]) for p in d.periods if (u, p) in d.wants]
                lost = sum(r["response"] for _, r in rows if r["demand"])
                gains = {v: -full * r["response"] / r["demand"] * a for p, r in rows if r["demand"] for v, a in into[u, p].items()}
                worth = m.var(0, full, -1, False)
                if lost <= 1:
                    m.add({worth: 1, **gains}, high=full * (1 - lost))
                else:
                    # A field can fail completely, and then it counts as nothing and not as less.
                    grown = m.var(0, 1, 0, True)
                    m.add({worth: 1, grown: full * (lost - 1), **gains}, high=0)
                    m.add({worth: 1, grown: -full}, high=0)
        found = m.solve("highs", seconds, gap=SMALL if plan and water == 1 else ROUGH)
        return found, {k: found.values[v] for k, v in take.items()} if found.values else {}

    def _candidate(self, d: Data, name: str, take: dict[tuple[str, str, str], float]) -> Candidate:
        rows, spent = [], 0.0
        got = dict.fromkeys(d.wants, 0.0)
        used: dict[tuple[str, str], float] = {}
        for (s, u, p), v in sorted(take.items(), key=lambda t: (d.users.index(t[0][1]), d.periods.index(t[0][2]), d.sources.index(t[0][0]))):
            if (v := round(v, 6)) > 0:
                rows.append({"user": u, "period": p, "source": s, "taken": v, "delivered": round(v * (1 - d.links[s, u]), 6)})
                got[u, p] += rows[-1]["delivered"]
                used[s, p] = used.get((s, p), 0.0) + v
                spent += v * (d.supply[s, p]["cost"] or 0.0)
        users = []
        for u in d.users:
            mine = [(got[k], r) for k, r in d.wants.items() if k[0] == u]
            wanted, has = sum(r["demand"] for _, r in mine), sum(g for g, _ in mine)
            if u in d.harvest:
                worth = d.harvest[u]["harvest"] * max(0.0, 1 - sum((r["response"] or 0) * (1 - g / r["demand"]) for g, r in mine if r["demand"]))
            else:
                worth = sum(g * (r["value"] or 0.0) for g, r in mine)
            users.append({"user": u, "demand": wanted, "delivered": round(has, 6), "short": round(wanted - has, 6), "share": round(has / wanted, 6) if wanted else 1.0, "value": round(worth, 4)})
        water = []
        for s in d.sources:
            kept, held = d.store.get(s), (d.store[s]["start"] or 0.0) if s in d.store else 0.0
            for p in d.periods:
                held *= 1 - (kept["loss_percent"] or 0.0) if kept else 0.0
                comes, goes = d.supply[s, p]["available"], used.get((s, p), 0.0)
                left = held + comes - goes
                held = min(max(left, 0.0), kept["capacity"] if kept else 0.0)
                water.append({"source": s, "period": p, "available": comes, "taken": round(goes, 6), "stored_after": round(held, 6), "unused": round(max(0.0, left - held), 6)})
        worth, short = sum(r["value"] for r in users), sum(r["short"] for r in users)
        totals = {"value": round(worth, 4), "water_cost": round(spent, 4), "net_value": round(worth - spent, 4), "delivered": round(d.total - short, 6), "short": round(short, 6), "lowest_share": min(r["share"] for r in users)}
        metrics: dict[str, Any] = {"net_value": round(worth - spent, 2), "water_cost": round(spent, 2), "share_delivered": round(1 - short / d.total, 4), "lowest_share": round(totals["lowest_share"], 4), "short": round(short, 2)}
        score = spent - worth if d.goal == "value" else 1 - totals["lowest_share"] + short / d.total
        return Candidate(name=name, solution={"goal": d.goal, "deliveries": rows, "users": users, "sources": water, "totals": totals}, metrics=metrics, score=score)

    def baseline(self, d: Data) -> Candidate:
        """Minimums first, then the same cut for everyone in each period, from the cheapest source."""
        take: dict[tuple[str, str, str], float] = {}
        held, money = {s: r["start"] or 0.0 for s, r in d.store.items()}, 0.0
        wanted = {p: sum(r["demand"] for k, r in d.wants.items() if k[1] == p) for p in d.periods}
        for p in d.periods:
            # Each period gets its part of the budget, so that the last ones have some left.
            money += d.budget * wanted[p] / d.total if d.budget < math.inf else math.inf
            missing = {u: d.wants[u, p]["demand"] for u in d.users if (u, p) in d.wants}
            here = sorted(d.sources, key=lambda s: d.supply[s, p]["cost"] or 0.0)
            room = {}
            for s in here:
                r, kept = d.supply[s, p], d.store.get(s)
                if kept:
                    held[s] = held[s] * (1 - (kept["loss_percent"] or 0.0)) + r["available"]
                has = max(0.0, held[s] - (kept["end"] or 0.0)) if kept else r["available"]
                room[s] = has if r["most"] is None else min(has, r["most"])
            for least in (True, False):
                for s in here:
                    needs = {u: max(0.0, missing[u] - (d.wants[u, p]["demand"] - (d.wants[u, p]["minimum"] or 0.0) if least else 0.0)) / (1 - d.links[s, u]) for u in missing if (s, u) in d.links}
                    price, asked = d.supply[s, p]["cost"] or 0.0, sum(needs.values())
                    part = min(1.0, room[s] / asked, money / (asked * price) if price else 1.0) if asked else 0.0
                    for u, n in needs.items():
                        take[s, u, p] = take.get((s, u, p), 0.0) + n * part
                        missing[u] -= n * part * (1 - d.links[s, u])
                    room[s] -= asked * part
                    money = max(0.0, money - asked * part * price)
                    if s in held:
                        held[s] -= asked * part
            held = {s: min(h, d.store[s]["capacity"]) for s, h in held.items()}
        return self._candidate(d, "the same cut for everyone", take)

    def propose(self, d: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        found, take = self._solve(d, seconds * 0.5)
        if found.status == "infeasible":
            self._explain(d, seconds * 0.15)
        if not found.values:
            return []
        best = self._candidate(d, "best use of the water", take)
        best.metrics["proven_optimal"], best.time_limited = found.status == "optimal", found.status != "optimal"
        # How much better a plan may still be, for one that ran out of time.
        best.solution |= {"room": round(max(0.0, best.score - (found.bound or 0.0) - (d.goal == "shortage")), 6) if best.time_limited else 0.0, "scenarios": []}
        for level in LEVELS:
            other, plan = self._solve(d, seconds * 0.1, level)
            m = self._candidate(d, "", plan).solution["totals"] if other.values else None
            done = {"optimal": True, "infeasible": False}.get(other.status)
            best.solution["scenarios"].append({"water": level, "possible": done, **{k: m[k] if m and done else None for k in (("net_value",) if d.goal == "value" else ("short", "lowest_share"))}})
        return [best]

    def _explain(self, d: Data, seconds: float) -> None:
        unit, reasons = d.params.unit, []
        lacking, _ = self._solve(d, seconds, aim="missing")
        proof = [Check(name="infeasible", kind="constraint", passed=True, detail="the optimizer proved that the limits clash")]
        if lacking.objective and lacking.objective > SMALL:
            raise Infeasible([f"The minimum supplies need at least {amount(lacking.objective)} {unit} more than the sources can bring in time. Lower the minimums by that much, or find more water."], proof)
        if lacking.status == "infeasible":
            raise Infeasible(["A source cannot end with the water that storage asks for in `end`, even if nobody takes any."], proof)
        if d.served:
            most, _ = self._solve(d, seconds, aim="served")
            if most.objective is not None:
                reasons.append(f"Within the other limits, every user can get at most {math.floor(-most.objective * 1000) / 10:g}% of its demand, and the limit asks for {d.served:.4g}.")
        least, _ = self._solve(d, seconds, aim="cost")
        if d.budget < math.inf and least.objective is not None:
            reasons.append(f"The cheapest plan that keeps the other limits costs {math.ceil(least.objective * 100) / 100:,.2f}, and the budget is {d.budget:,.2f}.")
        raise Infeasible(reasons or ["The limits clash."], proof)

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, solution)

    def describe(self, d: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, b, s, unit = best.metrics, baseline.metrics, best.solution, d.params.unit
        rows, value = sorted(s["users"], key=lambda r: r["share"]), d.goal == "value"
        what = (lambda r: f"a net value of {r['net_value']:,.0f}") if value else (lambda r: f"{amount(r['short'])} {unit} short in all and {r['lowest_share']:.0%} for whoever gets least")
        findings = [Finding(status="verified", text=f"Cutting everyone by the same share gives {what(b)}, against {what(m)} here.")]
        if m["proven_optimal"]:
            twice = any(c.name == "no better plan" and c.passed for c in best.checks)
            findings.append(Finding(status="verified" if twice else "estimate", text="A second model, written separately, finds no better plan either." if twice else "The optimizer reports that no plan is better."))
        else:
            findings.append(Finding(status="uncertain", text=f"The search ran out of time. A better plan may exist, by at most {amount(s['room'])}" + (" in net value." if value else " in its score.")))
        cut = [r for r in rows if r["share"] < 0.9995]
        if cut:
            findings.append(Finding(status="verified", text="Cut most: " + ", ".join(f"{r['user']} gets {r['share']:.0%} of its demand" for r in cut[:4]) + "."))
        else:
            findings.append(Finding(status="verified", text="Everybody gets all the water they asked for."))
        for r in s["scenarios"]:
            if r["water"] in (0.7, 1.15) and r["possible"] is not None:
                findings.append(Finding(status="estimate", text=f"With {abs(r['water'] - 1):.0%} {'less' if r['water'] < 1 else 'more'} water, " + (f"the best plan has {what(r)}." if r["possible"] else "the limits and minimums could not be kept.")))
        findings.append(Finding(status="assumption", text="The available water is what the file says. Dry years bring less."))
        if value:
            findings.append(Finding(status="assumption", text="Water is worth what the files say" + (", and a harvest falls in a straight line with the water it misses." if d.harvest else ".")))
        if cut and m["water_cost"] > d.budget * (1 - SMALL):
            findings.append(Finding(status="verified", text="The whole budget is spent, so more money would bring more water."))
        unused = sum(r["unused"] for r in s["sources"])
        if cut and unused > 0.001 * d.total:
            findings.append(Finding(status="verified", text=f"{amount(unused)} {unit} go unused because they come at the wrong time or place, or cost more than they bring."))
        return f"Deliver {m['share_delivered']:.0%} of the water that is wanted, with {what(m)}.", findings
