from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from mycel import compute
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import constraints, tables

from .check import check

MOST_LANES = 50_000
YES = {"yes": True, "true": True, "1": True, "no": False, "false": False, "0": False, "": False}


class Params(Strict):
    pass


def yes(raw: str) -> bool:
    if raw.lower() not in YES:
        raise ValueError(f"{raw!r} is not yes or no")
    return YES[raw.lower()]


@dataclass
class Shipping:
    units: dict[tuple[int, int], float]
    cost: float
    missing: dict[int, float]
    customers: list[float]
    warehouses: dict[int, float]


class Data:
    def __init__(self, problem: Problem):
        self.houses = tables.read(problem.datasets["warehouses"], {"warehouse": tables.text, "capacity": tables.positive}, {"running_cost": tables.positive, "keep": yes})
        self.customers = tables.read(problem.datasets["customers"], {"customer": tables.text, "demand": tables.positive})
        rows = tables.read(problem.datasets["lanes"], {"warehouse": tables.text, "customer": tables.text, "cost_per_unit": tables.positive}, {"days": tables.positive})
        if len(rows) > MOST_LANES:
            raise TooLarge(f"There are {len(rows)} lanes, and this solver takes {MOST_LANES}. Leave out the ones nobody would use, or join customers that lie together.")
        house, customer = {r["warehouse"]: i for i, r in enumerate(self.houses)}, {r["customer"]: j for j, r in enumerate(self.customers)}
        ask = []
        if len(house) != len(self.houses) or len(customer) != len(self.customers):
            ask.append("Every warehouse and every customer needs its own name.")
        limits = constraints.at_most(problem)
        self.days = limits.get("days")
        self.lanes: dict[tuple[int, int], float] = {}
        seen = set()
        for r in rows:
            if r["warehouse"] not in house or r["customer"] not in customer:
                ask.append(f"lanes line {r.line} names {r['warehouse']} and {r['customer']}, and one of them is not in the other files.")
                continue
            pair = house[r["warehouse"]], customer[r["customer"]]
            if pair in seen:
                ask.append(f"lanes line {r.line}: {r['warehouse']} to {r['customer']} is there twice.")
            seen.add(pair)
            if self.days is not None and r["days"] is None:
                ask.append(f"lanes line {r.line} needs days, because there is a limit on them.")
            elif self.days is None or r["days"] <= self.days:
                self.lanes[pair] = r["cost_per_unit"]
        self.demand = [r["demand"] for r in self.customers]
        if not ask and sum(self.demand) <= 0:
            ask.append("No customer needs anything. Fill in `demand`.")
        if ask:
            raise NeedsInput(ask[:6])
        self.capacity = [r["capacity"] for r in self.houses]
        self.running = [r["running_cost"] or 0.0 for r in self.houses]
        self.keep = [i for i, r in enumerate(self.houses) if r["keep"]]
        self.most = int(min(limits.get("warehouses", len(self.houses)), len(self.houses)))
        if self.most < max(1, len(self.keep)):
            raise NeedsInput(f"{len(self.keep)} warehouses have to stay open, and the limit is {self.most}.")

    def model(self) -> tuple[compute.LinearModel, list[int], dict[tuple[int, int], int]]:
        m = compute.LinearModel()
        runs = [m.var(low=1 if i in self.keep else 0, cost=c) for i, c in enumerate(self.running)]
        # The share of a customer's demand that comes from a warehouse.
        part = {(i, j): m.var(cost=c * self.demand[j], integer=False) for (i, j), c in self.lanes.items()}
        froms: list[dict[int, float]] = [{} for _ in self.houses]
        tos: list[dict[int, float]] = [{} for _ in self.customers]
        for (i, j), v in part.items():
            tos[j][v] = 1
            if self.demand[j]:
                froms[i][v] = self.demand[j]
            m.add({v: 1, runs[i]: -1}, high=0)
        for j, terms in enumerate(tos):
            if self.demand[j]:
                m.add(terms, low=1, high=1)
        for i, terms in enumerate(froms):
            m.add({**terms, runs[i]: -self.capacity[i]}, high=0)
        m.add({v: 1 for v in runs}, high=self.most)
        return m, runs, part

    def ship(self, open_: list[int], spare: bool = False) -> Shipping | None:
        """The cheapest shipping from these warehouses, with the prices that prove
        it. With `spare`, whatever cannot be supplied is left out."""
        import numpy as np
        from scipy.optimize import linprog
        from scipy.sparse import csr_matrix

        at = {i: k for k, i in enumerate(open_)}
        used = [(i, j) for i, j in self.lanes if i in at]
        n, extra = len(used), len(self.demand) if spare else 0
        # Dear enough that leaving a unit out is never a way to save.
        dear = 1000 * (1 + max(self.lanes.values(), default=0))
        cost = np.array([self.lanes[p] for p in used] + [dear] * extra)
        supply = csr_matrix((np.ones(n + extra), ([j for _, j in used] + list(range(extra)), range(n + extra))), shape=(len(self.demand), n + extra))
        room = csr_matrix((np.ones(n), ([at[i] for i, _ in used], range(n))), shape=(len(open_), n + extra))
        if not n + extra:
            return None
        found = linprog(cost, A_ub=room, b_ub=[self.capacity[i] for i in open_], A_eq=supply, b_eq=self.demand, method="highs-ds")
        if found.status != 0:
            return None
        units = {p: round(float(v), 9) for p, v in zip(used, found.x[:n]) if v > 1e-9}
        missing = {j: round(float(v), 9) for j, v in enumerate(found.x[n:]) if v > 1e-9}
        return Shipping(units, sum(self.lanes[p] * v for p, v in units.items()), missing, [float(v) for v in found.eqlin.marginals], {i: max(0.0, -float(v)) for i, v in zip(open_, found.ineqlin.marginals)})


class DistributionPlanner(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("highs")
        return Data(problem)

    def _candidate(self, d: Data, name: str, open_: list[int], plan: Shipping) -> Candidate:
        running = sum(d.running[i] for i in open_)
        sent = {i: sum(v for (k, _), v in plan.units.items() if k == i) for i in open_}
        failures = []
        for i in open_:
            left = d.ship([k for k in open_ if k != i], spare=True)
            assert left is not None
            failures.append({
                "warehouse": d.houses[i]["warehouse"], "units_missing": round(sum(left.missing.values()), 6), "customers_short": [d.customers[j]["customer"] for j in left.missing],
                "extra_cost": round(left.cost - plan.cost, 2) if not left.missing else None,
            })
        solution = {
            "open": [{"warehouse": d.houses[i]["warehouse"], "capacity": d.capacity[i], "shipped": round(sent[i], 6), "use": round(sent[i] / d.capacity[i], 4) if d.capacity[i] else None, "running_cost": d.running[i]} for i in open_],
            "shipments": [{"warehouse": d.houses[i]["warehouse"], "customer": d.customers[j]["customer"], "units": v, "cost": round(v * d.lanes[i, j], 2)} for (i, j), v in sorted(plan.units.items())],
            "failures": failures, "totals": {"shipping": plan.cost, "running": running},
            "prices": {"customers": {c["customer"]: p for c, p in zip(d.customers, plan.customers)}, "warehouses": {d.houses[i]["warehouse"]: p for i, p in plan.warehouses.items()}},
        }
        room = sum(d.capacity[i] for i in open_)
        metrics = {
            "cost": round(plan.cost + running, 2), "shipping_cost": round(plan.cost, 2), "running_cost": round(running, 2), "warehouses_open": len(open_),
            "utilization": round(sum(sent.values()) / room, 4) if room else 0.0, "worst_failure_missing": max((f["units_missing"] for f in failures), default=0.0),
        }
        return Candidate(name=name, solution=solution, metrics=metrics, score=plan.cost + running)

    def baseline(self, d: Data) -> Candidate:
        """Keeps the largest warehouses, as many as the limit allows, and ships from them as cheaply as possible."""
        open_ = sorted({*d.keep, *[i for i in sorted(range(len(d.capacity)), key=lambda i: -d.capacity[i]) if i not in d.keep][: d.most - len(d.keep)]})
        plan = d.ship(open_, spare=True)
        assert plan is not None
        found = self._candidate(d, "the largest warehouses" if d.most < len(d.houses) else "every warehouse open", open_, plan)
        found.metrics["units_missing"] = round(sum(plan.missing.values()), 6)
        return found

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        m, runs, _ = data.model()
        found = m.solve("highs", seconds * 0.7, gap=1e-9)
        if found.status == "infeasible":
            self._explain(data, m, seconds * 0.3)
        if found.objective is None:
            return []
        open_ = [i for i, v in enumerate(runs) if found.values[v] > 0.5]
        plan = data.ship(open_)
        if plan is None:
            return []
        # A warehouse that costs nothing to run can be open and ship nothing.
        open_ = [i for i in open_ if i in data.keep or any(k == i for k, _ in plan.units)]
        plan = data.ship(open_)
        assert plan is not None
        best = self._candidate(data, "lowest cost", open_, plan)
        best.time_limited = found.status != "optimal"
        best.metrics |= {"gap": round(max(0.0, best.score - (found.bound if found.bound is not None else -math.inf)) / max(1.0, best.score), 6), "proven_optimal": found.status == "optimal"}
        return [best]

    def _explain(self, d: Data, m: compute.LinearModel, seconds: float) -> None:
        name = lambda js: ", ".join(d.customers[j]["customer"] for j in js[:5]) + (f" and {len(js) - 5} more" if len(js) > 5 else "")  # noqa: E731
        cut = [j for j, need in enumerate(d.demand) if need and not any((i, j) in d.lanes for i in range(len(d.houses)))]
        total, room = sum(d.demand), sum(sorted((c for i, c in enumerate(d.capacity) if i not in d.keep), reverse=True)[: d.most - len(d.keep)]) + sum(d.capacity[i] for i in d.keep)
        if cut:
            reasons = [f"No warehouse can reach {name(cut)}" + (f" within {d.days:g} days." if d.days is not None else ".")]
        elif room < total:
            reasons = [f"{total:,.6g} units are needed, and {'the largest ' + str(d.most) if d.most < len(d.houses) else 'all'} warehouses can ship {room:,.6g}."]
        else:
            left = d.ship(list(range(len(d.houses))), spare=True)
            short = sorted(left.missing) if left else []
            reasons = [f"Even with every warehouse open, {sum(left.missing.values()):,.6g} units are missing for {name(short)}, because the warehouses that reach them are full." if left and short else f"No {d.most} warehouses together can supply everybody."]
        other = compute.second("highs", ("scip", "z3"))
        passed, detail = compute.confirm(m, other, seconds) if other else (None, "no second engine is installed, so only highs says so")
        raise Infeasible(reasons, [Check(name="infeasible", kind="cross_solver", passed=passed, detail=detail)])

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, s = best.metrics, best.solution
        text = f"Running {m['warehouses_open']} of {len(data.houses)} warehouses supplies everybody for {m['cost']:,.2f}: {m['shipping_cost']:,.2f} for shipping and {m['running_cost']:,.2f} to run them."
        if not baseline.metrics["units_missing"]:
            text += f" With {baseline.name} it would be {baseline.metrics['cost']:,.2f}."
        proof = "No other choice of warehouses costs less." if m["proven_optimal"] else f"The search stopped on its time limit. The best choice may cost up to {m['gap']:.1%} less."
        findings = [Finding(status="estimate" if m["proven_optimal"] else "uncertain", text=proof + (" One engine says so, and the shipping from the chosen ones is proven by the checker." if m["proven_optimal"] else ""))]
        worst = max(s["failures"], key=lambda f: (f["units_missing"], f["extra_cost"] or 0))
        if worst["units_missing"]:
            findings.append(Finding(status="estimate", text=f"If {worst['warehouse']} fails, {worst['units_missing']:,.6g} units cannot be supplied, and {len(worst['customers_short'])} customers get too little."))
        else:
            findings.append(Finding(status="estimate", text=f"Any one warehouse can fail and everybody still gets supplied. The dearest case is {worst['warehouse']}, at {worst['extra_cost']:,.2f} more for shipping."))
        findings.append(Finding(status="assumption", text="Demand, capacities and prices are taken as given, and hold for the whole period."))
        return text, findings
