from __future__ import annotations

import math
from typing import Any

from pydantic import Field

from mycel import compute
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import finance, tables

from .check import check

MOST = 5000
LEVELS = (0.5, 0.75, 0.9, 1.1, 1.25)


class Params(Strict):
    interest_percent: float = Field(0.0, ge=0, le=50, description="What borrowing the money costs a year, or what it would earn elsewhere")


def several(raw: str) -> list[str]:
    return [p.strip() for p in raw.split(";") if p.strip()]


class Data:
    def __init__(self, problem: Problem, params: Params):
        amount, files = tables.positive, problem.datasets
        rows = tables.read(files["measures"], {"measure": tables.text, "cost": amount, "tonnes": amount, "years": amount}, {"yearly": tables.number, "after": several, "group": tables.text, "from": tables.text})
        plan = tables.read(files["plan"], {"year": tables.text}, {"budget": amount, "target": amount}) if "plan" in files else []
        self.years = [r["year"] for r in plan] or ["now"]
        self.names = [r["measure"] for r in rows]
        if len(set(self.names)) != len(rows) or len(set(self.years)) != len(self.years):
            raise NeedsInput("Every measure and every year needs a row of its own, with its own name.")
        self.row = dict(zip(self.names, rows))
        ask = [f"Line {r.line} of measures: the life in `years` must be above 0." for r in rows if r["years"] == 0]
        ask += [f"Line {r.line} of measures: {a} in `after` is not another measure in the file." for r in rows for a in r["after"] or [] if a not in self.row or a == r["measure"]]
        ask += [f"Line {r.line} of measures: the year {r['from']} is not in plan." for r in rows if r["from"] and r["from"] not in self.years]
        for c in problem.limits():
            if c.op != {"tonnes": ">=", "budget": "<="}[c.name] or c.value < 0:
                ask.append("Give the limits as `tonnes >= amount` and `budget <= amount`.")
        limits = {c.name: c.value for c in problem.limits()}
        self.targets = [r["target"] or 0.0 for r in plan] or [0.0]
        self.targets[-1] = max(self.targets[-1], limits.get("tonnes", 0.0))
        self.budgets = [math.inf if r["budget"] is None else r["budget"] for r in plan] or [math.inf]
        self.budget = limits.get("budget", math.inf)
        if not any(self.targets):
            ask.append("Say how many tonnes to save, as `tonnes >= number` or as `target` in plan.")
        if ask:
            raise NeedsInput(ask[:5])
        if len(rows) * len(self.years) > MOST:
            raise TooLarge(f"There are {len(rows) * len(self.years):,} combinations of measure and year, and this solver takes {MOST:,}.")
        self.first = {n: self.years.index(r["from"]) if r["from"] else 0 for n, r in self.row.items()}
        self.yearly = {n: finance.yearly_cost(r["cost"], r["years"], params.interest_percent / 100) + (r["yearly"] or 0.0) for n, r in self.row.items()}


class CarbonOptimizer(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("highs")
        return Data(problem, params)

    @staticmethod
    def _solve(d: Data, seconds: float, targets: list[float], aim: str = "cost", budgets: bool = True, only: int | None = None) -> tuple[compute.Outcome, dict[str, int]]:
        """The cheapest start year of each measure. Other aims want the most `tonnes` in the year
        `only`, or the least money spent `upfront`."""
        m, years = compute.LinearModel(), range(len(d.years))
        price = {"cost": lambda n, t: d.yearly[n] * (len(d.years) - t), "upfront": lambda n, t: d.row[n]["cost"], "tonnes": lambda n, t: -d.row[n]["tonnes"] if only is not None and t <= only else 0.0}[aim]
        x = {(n, t): m.var(0, 1, price(n, t)) for n in d.names for t in years if t >= d.first[n]}
        by = lambda n, t: [x[n, s] for s in range(t + 1) if (n, s) in x]  # noqa: E731
        groups: dict[str, list[str]] = {}
        for n in d.names:
            m.add({v: 1 for v in by(n, years[-1])}, high=1)
            groups.setdefault(d.row[n]["group"] or "", []).append(n)
            for first in d.row[n]["after"] or []:
                for t in years:
                    m.add({**{v: 1 for v in by(n, t)}, **{v: -1 for v in by(first, t)}}, high=0)
        for group, names in groups.items():
            if group and len(names) > 1:
                m.add({v: 1 for n in names for v in by(n, years[-1])}, high=1)
        for t in years:
            if aim != "tonnes" and targets[t]:
                m.add({v: d.row[n]["tonnes"] for n in d.names for v in by(n, t)}, targets[t])
            if budgets and d.budgets[t] < math.inf:
                m.add({x[n, t]: d.row[n]["cost"] for n in d.names if (n, t) in x}, high=d.budgets[t])
        if budgets and d.budget < math.inf:
            m.add({v: d.row[n]["cost"] for (n, _), v in x.items()}, high=d.budget)
        found = m.solve("highs", seconds)
        return found, {n: t for (n, t), v in x.items() if found.values and found.values[v] > 0.5}

    @staticmethod
    def _sums(d: Data, start: dict[str, int]) -> dict[str, float]:
        tonnes, last = sum(d.row[n]["tonnes"] for n in start), sum(d.yearly[n] for n in start)
        return {"total_cost": round(sum(d.yearly[n] * (len(d.years) - t) for n, t in start.items()), 4), "last_year_cost": round(last, 4), "last_year_tonnes": round(tonnes, 6), "upfront": round(sum(d.row[n]["cost"] for n in start), 4)}

    def _candidate(self, d: Data, name: str, start: dict[str, int]) -> Candidate:
        per = {n: d.yearly[n] / r["tonnes"] if r["tonnes"] else None for n, r in d.row.items()}
        rows = [
            {"measure": n, "start": d.years[start[n]] if n in start else None, "tonnes": d.row[n]["tonnes"], "cost": d.row[n]["cost"], "yearly_cost": round(d.yearly[n], 4), "cost_per_tonne": None if per[n] is None else round(per[n], 4)}
            for n in sorted(d.names, key=lambda n: (per[n] is None, per[n] or 0.0))
        ]
        years = [
            {"year": y, "target": d.targets[t], "tonnes": round(sum(d.row[n]["tonnes"] for n, s in start.items() if s <= t), 6), "spent": round(sum(d.row[n]["cost"] for n, s in start.items() if s == t), 4), "yearly_cost": round(sum(d.yearly[n] for n, s in start.items() if s <= t), 4)}
            for t, y in enumerate(d.years)
        ]
        totals = self._sums(d, start)
        metrics: dict[str, Any] = {k: round(v, 2) for k, v in totals.items()}
        metrics["cost_per_tonne"] = round(totals["last_year_cost"] / totals["last_year_tonnes"], 2) if totals["last_year_tonnes"] else None
        return Candidate(name=name, solution={"measures": rows, "years": years, "totals": totals}, metrics=metrics, score=totals["total_cost"])

    def baseline(self, d: Data) -> Candidate:
        """The cheapest tonne first, each year as far as the budget goes, until the target is met."""
        start: dict[str, int] = {}
        ranked = sorted((n for n in d.names if d.row[n]["tonnes"]), key=lambda n: d.yearly[n] / d.row[n]["tonnes"])
        left = d.budget
        for t in range(len(d.years)):
            money, again = d.budgets[t], True
            while again:
                again = False
                for n in ranked:
                    r, wanted = d.row[n], sum(d.row[m]["tonnes"] for m in start) < max(d.targets[t:])
                    taken = {d.row[m]["group"] for m in start} - {None}
                    if n not in start and (wanted or d.yearly[n] < 0) and t >= d.first[n] and r["cost"] <= min(money, left) and r["group"] not in taken and all(a in start for a in r["after"] or []):
                        start[n], money, left, again = t, money - r["cost"], left - r["cost"], True
                        break
        return self._candidate(d, "cheapest tonne first", start)

    def propose(self, d: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        found, start = self._solve(d, seconds * 0.5, d.targets)
        if found.status == "infeasible":
            self._explain(d, seconds * 0.1)
        if not found.values:
            return []
        # From the highest target down, so that a plan found for a higher one also counts for the lower ones.
        plans, curve, done = [], {}, found.status == "optimal"
        for level in sorted({*LEVELS, 1.0}, reverse=True):
            other, plan = (found, start) if level == 1 else self._solve(d, seconds * 0.1, [t * level for t in d.targets])
            plans += [plan] if other.values else []
            curve[level] = ({"optimal": True, "infeasible": False}.get(other.status) if not plans else True, min(plans, key=lambda p: self._sums(d, p)["total_cost"], default={}))
        best = self._candidate(d, "least cost", curve[1.0][1])
        best.metrics["proven_optimal"], best.time_limited = done, not done
        best.solution |= {"proven": done, "curve": []}
        for level in LEVELS:
            possible, plan = curve[level]
            sums = self._sums(d, plan) if possible else {}
            best.solution["curve"].append({"share_of_target": level, "possible": possible, **{k: sums.get(k) for k in ("last_year_tonnes", "total_cost", "upfront")}, "starts": {n: d.years[t] for n, t in plan.items()}})
        return [best]

    def _explain(self, d: Data, seconds: float) -> None:
        reasons, proof = [], [Check(name="infeasible", kind="constraint", passed=True, detail="the optimizer proved that the limits clash")]
        for t, target in enumerate(d.targets):
            most, _ = self._solve(d, seconds / len(d.years), d.targets, "tonnes", only=t)
            if most.status == "optimal" and -(most.objective or 0.0) < target - 1e-9:
                reasons.append(f"By {d.years[t]} the measures can save at most {-(most.objective or 0.0):,.6g} tonnes a year within the budget, and the target is {target:,.6g}.")
        least, _ = self._solve(d, seconds, d.targets, "upfront", budgets=False)
        if least.status == "infeasible":
            reasons.append("Even with no limit on money the measures in the file do not reach the targets. Add measures.")
        elif least.objective is not None:
            reasons.append(f"The targets need at least {least.objective:,.0f} of investment in all.")
        raise Infeasible(reasons[-3:], proof)

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.interest_percent / 100, solution)

    def describe(self, d: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, b, s = best.metrics, baseline.metrics, best.solution
        taken, over = [r for r in s["measures"] if r["start"] is not None], f" over {len(d.years)} years" if len(d.years) > 1 else " a year"
        cost = lambda v: f"costs {v:,.0f}" if v >= 0 else f"saves {-v:,.0f}"  # noqa: E731
        missed = [y for y in baseline.solution["years"] if y["tonnes"] < y["target"] - 1e-9]
        findings = [Finding(status="verified", text=f"Taking the cheapest tonne first {cost(b['total_cost'])}{over}" + (f" and misses the target of {missed[0]['year']}" if missed else "") + f". This plan {cost(m['total_cost'])}.")]
        twice = any(c.kind == "cross_solver" and c.passed for c in best.checks)
        findings.append(Finding(status="verified" if twice else "estimate" if m["proven_optimal"] else "uncertain", text="Two optimizers agree that no other choice is cheaper." if twice else "The optimizer reports that no other choice is cheaper." if m["proven_optimal"] else "The search ran out of time, so a cheaper choice may exist."))
        free = [r["measure"] for r in taken if r["yearly_cost"] < 0]
        if free:
            findings.append(Finding(status="estimate", text=f"{', '.join(free[:5])} {'saves' if len(free) == 1 else 'save'} more money than {'it costs' if len(free) == 1 else 'they cost'}."))
        dear = max((r for r in taken if r["cost_per_tonne"] is not None), key=lambda r: r["cost_per_tonne"], default=None)
        if dear:
            findings.append(Finding(status="verified", text=f"The most expensive tonnes come from {dear['measure']}, at {dear['cost_per_tonne']:,.0f} each."))
        for r in s["curve"]:
            if r["share_of_target"] in (0.9, 1.1) and r["possible"] is not None:
                findings.append(Finding(status="estimate", text=f"With a target 10% {'lower' if r['share_of_target'] < 1 else 'higher'} " + (f"the plan {cost(r['total_cost'])}{over}." if r["possible"] else "no plan fits these measures and budgets.")))
        findings.append(Finding(status="assumption", text="The tonnes are those in the file, and savings of different measures add up."))
        first = ", ".join(f"{r['measure']}{'' if r['start'] == 'now' else ' (' + r['start'] + ')'}" for r in sorted(taken, key=lambda r: d.years.index(r["start"]))[:8])
        return f"Take {first}{f' and {len(taken) - 8} more' if len(taken) > 8 else ''}. That saves {m['last_year_tonnes']:,.6g} tonnes a year in the end and {cost(m['total_cost'])}{over}, {m['cost_per_tonne']:,.0f} per tonne in the last year.", findings
