"""Judges a plan for cutting emissions from the files. It imports nothing from the solver and has a model of its own."""

from __future__ import annotations

import csv
import math
from typing import Any

from mycel import compute
from mycel.core import Check, Problem

SECONDS = 20


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _n(raw: str | None, empty: float = 0.0) -> float:
    raw = (raw or "").replace(",", "").strip("$£€ ")
    return -float(raw[1:-1].strip("$£€ ")) if raw.startswith("(") else float(raw) if raw else empty


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


class Facts:
    def __init__(self, problem: Problem, interest: float):
        self.row = {r["measure"]: r for r in _rows(problem.datasets["measures"])}
        plan = _rows(problem.datasets["plan"]) if "plan" in problem.datasets else [{"year": "now"}]
        limits = {c.name: c.value for c in problem.limits()}
        self.years, self.budgets, self.targets = [r["year"] for r in plan], [_n(r.get("budget"), math.inf) for r in plan], [_n(r.get("target")) for r in plan]
        self.targets[-1], self.budget = max(self.targets[-1], limits.get("tonnes", 0.0)), limits.get("budget", math.inf)
        self.tonnes, self.cost = {n: _n(r["tonnes"]) for n, r in self.row.items()}, {n: _n(r["cost"]) for n, r in self.row.items()}
        # Equal payments over the life whose worth today is the price.
        spread = lambda c, y: c / sum((1 + interest) ** -k for k in range(1, int(y) + 1)) if interest and y == int(y) else c * interest / (1 - (1 + interest) ** -y) if interest else c / y  # noqa: E731
        self.yearly = {n: spread(self.cost[n], _n(r["years"])) + _n(r.get("yearly")) for n, r in self.row.items()}
        self.after = {n: [a.strip() for a in r.get("after", "").split(";") if a.strip()] for n, r in self.row.items()}

    def total(self, plan: dict[str, int]) -> float:
        return math.fsum(self.yearly[n] * (len(self.years) - t) for n, t in plan.items())

    def broken(self, plan: dict[str, int], share: float = 1.0) -> list[str]:
        """The rules a plan breaks, with the targets times a share."""
        out, groups = [], {}
        for n, t in plan.items():
            r = self.row[n]
            out += [f"{n} starts before {a}" for a in self.after[n] if plan.get(a, math.inf) > t]
            if r.get("from") and self.years.index(r["from"]) > t:
                out.append(f"{n} cannot start before {r['from']}")
            if r.get("group") and groups.setdefault(r["group"], n) != n:
                out.append(f"{n} and {groups[r['group']]} exclude each other")
        for t, y in enumerate(self.years):
            saved, spent = math.fsum(self.tonnes[n] for n, s in plan.items() if s <= t), math.fsum(self.cost[n] for n, s in plan.items() if s == t)
            if saved < self.targets[t] * share - 1e-6 * max(1.0, self.targets[t]):
                out.append(f"{saved:,.6g} tonnes in {y} miss the target of {self.targets[t] * share:,.6g}")
            if spent > self.budgets[t] + 1e-6 * max(1.0, spent):
                out.append(f"{spent:,.2f} is spent in {y}, over the budget")
        if (spent := math.fsum(self.cost[n] for n in plan)) > self.budget + 1e-6 * max(1.0, spent):
            out.append(f"{spent:,.2f} is spent in all, over the budget")
        return out

    def second(self, engine: str) -> compute.Outcome:
        """The same question as a model of whether each measure is running in each year."""
        m, last = compute.LinearModel(), len(self.years) - 1
        on = {n: [m.var(0, 0 if r.get("from") and self.years.index(r["from"]) > t else 1, self.yearly[n]) for t in range(last + 1)] for n, r in self.row.items()}
        for n, v in on.items():
            for t in range(last):
                m.add({v[t + 1]: 1, v[t]: -1}, 0)
            for a in self.after[n]:
                for t in range(last + 1):
                    m.add({on[a][t]: 1, v[t]: -1}, 0)
        for group in {r["group"] for r in self.row.values() if r.get("group")}:
            m.add({on[n][last]: 1 for n, r in self.row.items() if r.get("group") == group}, high=1)
        for t in range(last + 1):
            m.add({v[t]: self.tonnes[n] for n, v in on.items()}, self.targets[t])
            if self.budgets[t] < math.inf:
                m.add({v[t]: self.cost[n] for n, v in on.items()} | ({v[t - 1]: -self.cost[n] for n, v in on.items()} if t else {}), high=self.budgets[t])
        if self.budget < math.inf:
            m.add({v[last]: self.cost[n] for n, v in on.items()}, high=self.budget)
        return m.solve(engine, SECONDS)


def check(problem: Problem, interest: float, solution: dict[str, Any]) -> list[Check]:
    f = Facts(problem, interest)
    near = lambda a, b: math.isclose(a, b, rel_tol=1e-6, abs_tol=0.01)  # noqa: E731
    rows = {r["measure"]: r for r in solution["measures"]}
    if rows.keys() != f.row.keys() or len(rows) != len(solution["measures"]) or any(r["start"] not in [None, *f.years] for r in rows.values()):
        return [_check("measures", ["the list of measures or a start year does not fit the files"], "", "constraint")]
    plan = {n: f.years.index(r["start"]) for n, r in rows.items() if r["start"] is not None}
    checks = [_check("rules", f.broken(plan), f"{len(plan)} measures keep every target, budget, group and order in {len(f.years)} years", "constraint")]

    broken = []
    for n, r in rows.items():
        per = f.yearly[n] / f.tonnes[n] if f.tonnes[n] else None
        if not (near(r["cost"], f.cost[n]) and near(r["tonnes"], f.tonnes[n]) and near(r["yearly_cost"], f.yearly[n])) or (per is None) != (r["cost_per_tonne"] is None) or per is not None and not near(per, r["cost_per_tonne"]):
            broken.append(f"the figures of {n} are not as told")
    if [y["year"] for y in solution["years"]] != f.years:
        broken.append("a year is missing")
    for t, y in enumerate(solution["years"][: len(f.years)]):
        true = {"target": f.targets[t], "tonnes": math.fsum(f.tonnes[n] for n, s in plan.items() if s <= t), "spent": math.fsum(f.cost[n] for n, s in plan.items() if s == t), "yearly_cost": math.fsum(f.yearly[n] for n, s in plan.items() if s <= t)}
        broken += [f"{k} in {y['year']} is {v:,.2f}, not {y[k]:,.2f}" for k, v in true.items() if not near(v, y[k])]

    def sums(p: dict[str, int]) -> dict[str, float]:
        return {"total_cost": f.total(p), "last_year_cost": math.fsum(f.yearly[n] for n in p), "last_year_tonnes": math.fsum(f.tonnes[n] for n in p), "upfront": math.fsum(f.cost[n] for n in p)}

    broken += [f"{k} is {v:,.2f}, not {solution['totals'][k]:,.2f}" for k, v in sums(plan).items() if not near(v, solution["totals"][k])]
    checks.append(_check("figures", broken, f"{len(rows)} measures and {len(f.years)} years worked out again, {f.total(plan):,.2f} in all"))
    if "curve" not in solution:
        return checks

    broken, before = [], -math.inf
    for r in solution["curve"]:
        if not r["possible"]:
            before = math.inf if r["possible"] is False else before
            broken += [f"a target times {r['share_of_target']} has figures and no plan"] * bool(r["starts"] or r["total_cost"] is not None)
            continue
        p = {n: f.years.index(y) for n, y in r["starts"].items()}
        broken += f.broken(p, r["share_of_target"]) + [f"{k} for a target times {r['share_of_target']} is {v:,.2f}, not {r[k]:,.2f}" for k, v in sums(p).items() if k in r and not near(v, r[k])]
        # A higher target can never be cheaper.
        now = f.total(p)
        if now < before - 0.01 or (now - f.total(plan)) * (r["share_of_target"] - 1) < -0.01:
            broken.append(f"the plan for a target times {r['share_of_target']} does not fit the others")
        before = now
    if [r["share_of_target"] for r in solution["curve"]] != [0.5, 0.75, 0.9, 1.1, 1.25]:
        broken.append("a point of the curve is missing")
    checks.append(_check("curve", broken, f"{len(solution['curve'])} other targets checked by the same rules"))

    ours, better = f.total(plan), []
    others = [{**{m: t for m, t in plan.items() if m not in (n, out)}, **({} if s is None else {n: s})} for n in f.row for s in [None, *range(len(f.years))] for out in (None, *plan) if out != n]
    if len(others) * len(plan) < 3_000_000:
        better = [p for p in others if f.total(p) < ours - 0.01 - 1e-6 * abs(ours) and not f.broken(p)]
    detail = f"changing one or two measures would cost {f.total(better[0]):,.2f}" if better else f"none of {len(others):,} plans with one or two measures changed is cheaper"
    # A plan from a search that ran out of time does not claim to be the cheapest.
    checks.append(Check(name="no cheaper neighbor", kind="optimality", passed=not better, required=solution["proven"], detail=detail))
    if engine := compute.second("highs", ("scip", "z3")):
        found = f.second(engine)
        sure = found.status == "optimal"
        ok = found.objective >= ours - 0.01 - 1e-6 * abs(ours) if sure else None
        checks.append(Check(name="second optimizer", kind="cross_solver", passed=ok, required=sure, detail=f"{engine} finds {found.objective:,.2f} as the least cost, from a model of its own" if sure else f"{engine} did not finish in {SECONDS} seconds"))
    return checks
