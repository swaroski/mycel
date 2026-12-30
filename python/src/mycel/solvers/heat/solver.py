from __future__ import annotations

import math
from typing import Any

from pydantic import Field

from mycel import compute
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import constraints, tables

from .check import check

MOST = 5000
BUDGETS = (0.5, 0.75, 1.25, 1.5, 2.0)
WEIGHTS = (1.0, 20.0)


class Params(Strict):
    vulnerable_weight: float = Field(3.0, ge=1, le=1000, description="How many times as much a degree less counts for a vulnerable person as for anyone else. A choice to make, not a fact")


class Data:
    def __init__(self, problem: Problem, params: Params):
        amount = tables.positive
        self.weight = params.vulnerable_weight
        self.districts = tables.read(problem.datasets["districts"], {"district": tables.text, "people": amount, "vulnerable": amount, "heat": amount})
        rows = tables.read(problem.datasets["measures"], {"measure": tables.text, "cost": amount, "cooling": amount}, {"district": tables.text, "most": tables.whole})
        names = [r["district"] for r in self.districts]
        ask = [f"Line {r.line} of districts has more vulnerable people than people." for r in self.districts if r["vulnerable"] > r["people"]]
        ask += [f"Line {r.line} of measures names {r['district']}, which is not in districts." for r in rows if r["district"] and r["district"] not in names]
        ask += [f"Line {r.line} of measures: `most` is below 0." for r in rows if (r["most"] or 0) < 0]
        ask += [f"Line {r.line} of measures costs nothing. Give its cost, or count it in `heat`." for r in rows if r["cost"] == 0]
        if len(set(names)) != len(names) or len({(r["measure"], r["district"]) for r in rows}) != len(rows):
            ask.append("Every district needs its own name, and every measure one row for all districts or one per district.")
        limits = constraints.at_most(problem)
        if "budget" not in limits:
            ask.append("Say what may be spent, as `budget <= amount`.")
        if ask:
            raise NeedsInput(ask[:5])
        self.budget, self.hottest = limits["budget"], limits.get("hottest", math.inf)
        self.options: dict[tuple[str, str], tuple[float, float, int]] = {}
        for d in self.districts:
            for r in sorted(rows, key=lambda r: r["district"] is not None):
                if r["district"] in (None, d["district"]):
                    # More units than it takes to cool the district are of no use.
                    enough = math.ceil(d["heat"] / r["cooling"] - 1e-9) if r["cooling"] else 0
                    self.options[d["district"], r["measure"]] = r["cost"], r["cooling"], enough if r["most"] is None else min(enough, r["most"])
        self.options = {k: v for k, v in self.options.items() if v[2]}
        if len(self.options) > MOST:
            raise TooLarge(f"There are {len(self.options):,} combinations of district and measure, and this solver takes {MOST:,}. Join districts or measures.")
        if not self.options:
            raise NeedsInput("No measure cools any district that is too hot. Check `heat`, `cooling` and `most`.")


class UrbanHeatAnalyzer(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("highs")
        return Data(problem, params)

    @staticmethod
    def _solve(d: Data, seconds: float, budget: float, weight: float, aim: str = "relief") -> tuple[compute.Outcome, dict[tuple[str, str], int]]:
        """The units of each measure in each district. Other aims want the least heat left in the
        `hottest` district, or the least `cost` that keeps the limit on it."""
        m, tiny = compute.LinearModel(), 1e-6 / max(1.0, budget)
        x = {k: m.var(0, most, {"relief": cost * tiny, "cost": cost, "hottest": 0}[aim]) for k, (cost, _, most) in d.options.items()}
        worst = m.var(0, math.inf, 1, False) if aim == "hottest" else None
        everyone = sum(r["people"] + (weight - 1) * r["vulnerable"] for r in d.districts) or 1.0
        for r in d.districts:
            cooled = {v: d.options[k][1] for k, v in x.items() if k[0] == r["district"]}
            if worst is not None:
                m.add({**cooled, worst: 1}, r["heat"])
            elif d.hottest < r["heat"]:
                m.add(cooled, r["heat"] - d.hottest)
            if aim == "relief":
                # Shares of all relief that is possible keep the numbers small.
                felt = m.var(0, r["heat"], -(r["people"] + (weight - 1) * r["vulnerable"]) / everyone, False)
                m.add({**cooled, felt: -1}, 0)
        if aim != "cost":
            m.add({v: d.options[k][0] for k, v in x.items()}, high=budget)
        found = m.solve("highs", seconds)
        return found, {k: int(found.values[v]) for k, v in x.items() if found.values and found.values[v] > 0.5}

    @staticmethod
    def _sums(d: Data, plan: dict[tuple[str, str], int], weight: float) -> dict[str, float]:
        cooled: dict[str, float] = {}
        for k, n in plan.items():
            cooled[k[0]] = cooled.get(k[0], 0.0) + n * d.options[k][1]
        felt = {r["district"]: min(r["heat"], cooled.get(r["district"], 0.0)) for r in d.districts}
        old, all_ = (sum(felt[r["district"]] * r[k] for r in d.districts) for k in ("vulnerable", "people"))
        return {"relief_vulnerable": round(old, 4), "relief_all": round(all_, 4), "relief_weighted": round(all_ + (weight - 1) * old, 4), "cost": round(sum(n * d.options[k][0] for k, n in plan.items()), 4), "hottest_left": round(max(r["heat"] - felt[r["district"]] for r in d.districts), 6)}

    def _candidate(self, d: Data, name: str, plan: dict[tuple[str, str], int]) -> Candidate:
        rows = [{"district": k[0], "measure": k[1], "units": n, "cost": round(n * d.options[k][0], 4), "cooling": round(n * d.options[k][1], 6)} for k, n in plan.items()]
        districts = []
        for r in d.districts:
            mine = [p for p in rows if p["district"] == r["district"]]
            districts.append({"district": r["district"], "people": r["people"], "vulnerable": r["vulnerable"], "heat": r["heat"], "heat_left": round(max(0.0, r["heat"] - sum(p["cooling"] for p in mine)), 6), "cost": round(sum(p["cost"] for p in mine), 4)})
        totals = self._sums(d, plan, d.weight)
        metrics: dict[str, Any] = {k: round(totals[k], 2) for k in ("relief_vulnerable", "relief_all", "cost", "hottest_left")}
        return Candidate(name=name, solution={"plan": rows, "districts": districts, "totals": totals}, metrics=metrics, score=-totals["relief_weighted"])

    def baseline(self, d: Data) -> Candidate:
        """The hottest district first, with its cheapest degree, until the money is spent."""
        plan: dict[tuple[str, str], int] = {}
        left = d.budget
        for r in sorted(d.districts, key=lambda r: -r["heat"]):
            heat = r["heat"]
            for k in sorted((k for k in d.options if k[0] == r["district"]), key=lambda k: d.options[k][0] / d.options[k][1]):
                cost, cooling, most = d.options[k]
                n = max(0, min(most, math.ceil(heat / cooling - 1e-9), int(left / cost + 1e-9)))
                if n:
                    plan[k], heat, left = n, heat - n * cooling, left - n * cost
        return self._candidate(d, "hottest district first", plan)

    def propose(self, d: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        found, plan = self._solve(d, seconds * 0.4, d.budget, d.weight)
        if found.status == "infeasible":
            self._explain(d, seconds * 0.2)
        if not found.values:
            return []
        tries = [(b, d.weight) for b in BUDGETS] + [(1.0, w) for w in WEIGHTS]
        others = [self._solve(d, seconds * 0.5 / len(tries), d.budget * b, w) for b, w in tries]
        # A plan found for one budget or weight may also be the best for another.
        plans = [plan, *(p for f, p in others if f.values)]
        fit = lambda b, w: max((p for p in plans if self._sums(d, p, w)["cost"] <= d.budget * b + 1e-6), key=lambda p: self._sums(d, p, w)["relief_weighted"], default=None)  # noqa: E731
        best = self._candidate(d, "most relief", fit(1.0, d.weight) or plan)
        best.metrics["proven_optimal"], best.time_limited = found.status == "optimal", found.status != "optimal"
        best.solution |= {"proven": found.status == "optimal", "others": []}
        for (b, w), (f, _) in zip(tries, others):
            p = fit(b, w)
            sums = self._sums(d, p, w) if p is not None else {}
            best.solution["others"].append({"budget": round(d.budget * b, 4), "vulnerable_weight": w, "possible": True if sums else {"infeasible": False}.get(f.status), **{k: sums.get(k) for k in ("relief_vulnerable", "relief_all", "cost", "hottest_left")}, "units": [{"district": k[0], "measure": k[1], "units": n} for k, n in (p or {}).items()]})
        return [best]

    def _explain(self, d: Data, seconds: float) -> None:
        proof = [Check(name="infeasible", kind="constraint", passed=True, detail="the optimizer proved that the limits clash")]
        least, _ = self._solve(d, seconds, d.budget, d.weight, "hottest")
        cost, _ = self._solve(d, seconds, d.budget, d.weight, "cost")
        reasons = [f"With this budget the hottest district keeps at least {math.ceil(least.objective * 1000 - 1e-6) / 1000:g} degrees, and the limit is {d.hottest:g}."] if least.status == "optimal" and least.objective is not None else []
        if cost.status == "infeasible":
            reasons.append("No amount of money is enough, because too few units fit. Add measures or raise `most`.")
        elif cost.objective is not None:
            reasons.append(f"Keeping it takes a budget of {'at least ' if cost.status == 'optimal' else 'about '}{cost.objective:,.0f}.")
        raise Infeasible(reasons, proof)

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.vulnerable_weight, solution)

    def describe(self, d: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, b, s = best.metrics, baseline.metrics, best.solution
        findings = [Finding(status="verified", text=f"Cooling the hottest district first brings vulnerable people {b['relief_vulnerable']:,.0f} person-degrees of relief, against {m['relief_vulnerable']:,.0f} here. For everybody it is {b['relief_all']:,.0f} against {m['relief_all']:,.0f}.")]
        twice = any(c.kind == "cross_solver" and c.passed for c in best.checks)
        findings.append(Finding(status="verified" if twice else "estimate" if s["proven"] else "uncertain", text="Two optimizers agree that no plan within the limits brings more." if twice else "The optimizer reports that no plan brings more." if s["proven"] else "The search ran out of time, so a better plan may exist."))
        last = max(s["districts"], key=lambda r: r["heat_left"])
        findings.append(Finding(status="estimate", text=f"{last['district']} stays hottest, {last['heat_left']:.2g} degrees too hot with {last['vulnerable']:,.0f} vulnerable people."))
        none = [r for r in s["districts"] if not r["cost"] and r["heat"]]
        if none:
            findings.append(Finding(status="verified", text=f"{', '.join(r['district'] for r in none[:5])} {'gets' if len(none) == 1 else 'get'} nothing. A lower limit on `hottest` would keep districts from being left behind."))
        same = [{(u["district"], u["measure"]): u["units"] for u in o["units"]} for o in s["others"] if o["budget"] == round(d.budget, 4)]
        mine = {(r["district"], r["measure"]): r["units"] for r in s["plan"]}
        steady = sorted({k[0] for k, n in mine.items() if all(p.get(k, 0) >= n for p in same)})
        findings.append(Finding(status="assumption", text=f"A vulnerable person counts {d.weight:g} times as much as anyone else. " + ("The plan is the same with a weight of 1 or 20." if all(p == mine for p in same) else f"Whether the weight is 1 or 20, measures in {', '.join(steady[:6])} stay in the plan." if steady else "With a weight of 1 or 20 the plan is a different one.")))
        more = next((o for o in s["others"] if o["budget"] > d.budget and o["possible"]), None)
        if more:
            findings.append(Finding(status="estimate", text=f"A budget of {more['budget']:,.0f} would bring vulnerable people {more['relief_vulnerable']:,.0f} person-degrees."))
        findings.append(Finding(status="assumption", text="The cooling of each measure is the one in the file, and units add up."))
        top = sorted(s["plan"], key=lambda r: -r["cost"])[:5]
        what = ", ".join(f"{r['units']} x {r['measure']} in {r['district']}" for r in top) + (f" and {len(s['plan']) - 5} more" if len(s["plan"]) > 5 else "")
        return (f"Spend {m['cost']:,.0f}: {what}. That takes {m['relief_vulnerable'] / max(1.0, sum(r['vulnerable'] for r in d.districts)):.2g} degrees off for a vulnerable person on average." if s["plan"] else "The budget is too small for any measure."), findings
