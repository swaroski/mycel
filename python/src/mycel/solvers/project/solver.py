from __future__ import annotations

import datetime as dt
from statistics import median
from typing import Any, Literal

from pydantic import Field

from mycel import compute
from mycel.answer import ALONE, names, same
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict
from mycel.skills import tables

from . import model
from .check import check_instance, check_plan
from .model import Plan, Project


class Params(Strict):
    priority: Literal["fastest", "cheapest"] = Field("fastest", description="Which of the two plans to recommend")
    start: dt.date | None = Field(None, description="First day of the project, as YYYY-MM-DD, to get dates")
    weekends: bool = Field(False, description="Whether people work on Saturdays and Sundays")
    overhead_per_day: float = Field(0, ge=0, description="What each day the project runs costs on top, such as site hire")
    simulations: int = Field(2000, ge=100, le=20_000, description="How many times to simulate the plan, when tasks have min_days and max_days")


# No plan from elsewhere is read further ahead than this many working days.
MOST_DAYS = 4000


class Data:
    def __init__(self, project: Project, params: Params, seed: int):
        self.project, self.params, self.seed = project, params, seed
        self.chain, self.tail = model.critical_path(project)


class ProjectPlanner(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("cpsat")
        data = Data(model.read(problem, params.start, params.weekends, params.overhead_per_day), params, problem.seed)
        p, reasons = data.project, []
        for t in p.tasks:
            reasons += [f"{t.name} needs {n} of {r}, and there are {p.capacity[r]}." for r, n in t.needs.items() if n > p.capacity[r]]
        if p.deadline is not None and data.chain > p.deadline:
            reasons.append(f"The longest chain of dependent tasks takes {data.chain} days even with endless crews, and the deadline is day {p.deadline}.")
        least = sum(min(w.cents + w.days * sum(n * p.day_cents[r] for r, n in t.needs.items()) for w in t.ways) for t in p.tasks) + p.overhead * data.chain
        if p.budget is not None and least > p.budget:
            reasons.append(f"The cheapest offer for every task comes to {least / 100:,.2f}, and the budget is {p.budget / 100:,.2f}.")
        if reasons:
            raise Infeasible(reasons, [Check(name="infeasible", kind="constraint", passed=True, detail="follows from adding up the inputs")], {"longest_chain_days": data.chain, "lowest_cost": least / 100})
        return data

    def _slip(self, p: Project, starts: list[int], ways: list[int], i: int) -> int:
        """How many days a task can move later while every other one stays where it is."""
        days, end = p.tasks[i].ways[ways[i]].days, model.finish(p, starts, ways)
        latest = min([end, *(starts[j] for j, t in enumerate(p.tasks) if i in t.after)]) - days
        others = [(starts[j], starts[j] + t.ways[ways[j]].days, t.needs) for j, t in enumerate(p.tasks) if j != i]
        slip = 0
        while starts[i] + slip < latest:
            day = starts[i] + slip + days  # the one new day it would occupy
            if days and any(n + sum(u.get(r, 0) for a, b, u in others if a <= day < b) > p.capacity[r] for r, n in p.tasks[i].needs.items()):
                break
            slip += 1
        return slip

    def _candidate(self, data: Data, name: str, plan: Plan) -> Candidate:
        p, params = data.project, data.params
        end, cents = model.finish(p, plan.starts, plan.ways), model.cost(p, plan.starts, plan.ways)
        rows = []
        for i in sorted(range(len(p.tasks)), key=lambda i: (plan.starts[i], i)):
            t, w = p.tasks[i], p.tasks[i].ways[plan.ways[i]]
            first, last = plan.starts[i] + 1, plan.starts[i] + max(w.days, 1)
            row = {"task": t.name, "first_day": first, "last_day": last, "days": w.days}
            if not p.benchmark:
                if params.start:
                    row |= {k: model.workday(params.start, d - 1, params.weekends).isoformat() for k, d in (("starts", first), ("ends", last))}
                row |= {"supplier": w.supplier, "amount": w.cents / 100, "can_slip_days": self._slip(p, plan.starts, plan.ways, i)}
            rows.append(row)
        total: dict[str, Any] = {"finish_days": end}
        if not p.benchmark:
            total["cost"] = cents / 100
            if params.start:
                total["finish_date"] = model.workday(params.start, max(end, 1) - 1, params.weekends).isoformat()
        solution = {"tasks": rows, "totals": total}
        metrics: dict[str, Any] = {**total, "critical_path_days": data.chain}
        if any(model.varies(t) for t in p.tasks):
            runs = model.simulate(p, plan.starts, plan.ways, params.simulations, data.seed)
            ends, costs = sorted(e for e, _ in runs), sorted(c / 100 for _, c in runs)
            at = lambda of, share, digits: round(of[min(len(of) - 1, int(share * len(of)))], digits)  # noqa: E731
            metrics |= {"finish_days_p50": at(ends, 0.5, 1), "finish_days_p80": at(ends, 0.8, 1), "finish_days_p95": at(ends, 0.95, 1), "cost_p50": at(costs, 0.5, 2), "cost_p80": at(costs, 0.8, 2)}
            solution["simulated"] = [{"chance": c, "finish_days": at(ends, c, 1), "cost": at(costs, c, 2)} for c in (0.1, 0.25, 0.5, 0.75, 0.8, 0.9, 0.95)]
            solution["overruns"] = model.overruns(p, plan.starts, plan.ways)
            if p.deadline is not None:
                metrics["chance_of_deadline"] = round(sum(e <= p.deadline for e in ends) / len(ends), 3)
            if p.budget is not None:
                metrics["chance_of_budget"] = round(sum(c <= p.budget / 100 for c in costs) / len(costs), 3)
        score = (cents, end) if params.priority == "cheapest" else (end, cents)
        return Candidate(name=name, solution=solution, metrics=metrics, score=score[0] * 1e10 + score[1])

    answer = ({"task": tables.text}, {"first_day": tables.whole, "last_day": tables.whole, "starts": tables.date, "ends": tables.date, "supplier": tables.text})

    def outside(self, data: Data, rows: list[tables.Row]) -> tuple[Candidate, list[Check]]:
        p, params = data.project, data.params
        if p.benchmark:
            raise NeedsInput(ALONE)
        index, strange, plan, last = {same(t.name): i for i, t in enumerate(p.tasks)}, [], {}, {}
        dates = {model.workday(params.start, d, params.weekends): d + 1 for d in range(MOST_DAYS)} if params.start and any(r.values.get("starts") or r.values.get("ends") for r in rows) else {}

        def day(r: tables.Row, number: str, date: str) -> int | None:
            return r.values.get(number) if r.values.get(number) is not None else dates.get(r.values.get(date))

        for r in rows:
            i, first = index.get(same(r["task"])), day(r, "first_day", "starts")
            if i is None:
                strange.append(f"{r['task']} is not a task")
                continue
            if first is None or not 1 <= first <= MOST_DAYS:
                strange.append(f"{r['task']} needs a first_day from 1, or with a start date a working day under starts")
                continue
            ways = p.tasks[i].ways
            named = [w for w, x in enumerate(ways) if same(x.supplier) == same(r.values.get("supplier"))]
            if len(ways) == 1 and not (ways[0].supplier and r.values.get("supplier")):
                named = [0]  # nothing to choose, so words such as "none" are fine
            if not named:
                strange.append(f"{r['task']} needs a supplier with an offer: {', '.join(dict.fromkeys(x.supplier for x in ways))}")
                continue
            until = day(r, "last_day", "ends")
            # One supplier may have several offers; the length tells which is meant.
            way = next((w for w in named if until is not None and max(ways[w].days, 1) == until - first + 1), named[0])
            if i in plan:
                strange.append(f"{r['task']} is planned twice")
            plan[i] = (first - 1, way)
            last[p.tasks[i].name] = until
        strange += [f"{t.name} is missing" for i, t in enumerate(p.tasks) if i not in plan and not any(s.startswith(t.name + " ") for s in strange)]
        if len(plan) < len(p.tasks):
            return Candidate(name="the answer", solution={}), [names(strange)]
        c = self._candidate(data, "the answer", model.Plan("feasible", *(list(v) for v in zip(*(plan[i] for i in range(len(p.tasks)))))))
        for row in c.solution["tasks"]:
            until = last[row["task"]]
            if until is not None and until != row["last_day"]:
                row |= {"last_day": until, "days": until - row["first_day"] + 1}
                if params.start:
                    row["ends"] = model.workday(params.start, until - 1, params.weekends).isoformat()
        return c, [names(strange)]

    def baseline(self, data: Data) -> Candidate:
        ways = [min(range(len(t.ways)), key=lambda w: (t.ways[w].cents, t.ways[w].days)) for t in data.project.tasks]
        return self._candidate(data, "longest chain first, with the cheapest offers", Plan("feasible", model.by_rule(data.project, ways), ways))

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        p, out = data.project, []
        priced = p.overhead or any(w.cents for t in p.tasks for w in t.ways) or any(p.day_cents.values())
        aims = ["fastest", "cheapest"] if priced else ["fastest"]
        for aim in aims:
            plan = model.schedule(p, aim == "cheapest", seconds / len(aims), data.seed)
            if plan.status == "infeasible":
                self._explain(data, seconds)
            if plan.starts:
                c = self._candidate(data, aim, plan)
                mine = c.metrics["cost"] * 100 if aim == "cheapest" else c.metrics["finish_days"]
                proven = plan.status == "optimal"
                c.metrics |= {"proven_optimal": proven, "gap": 0.0 if proven else round(max(0.0, 1 - plan.bound / mine), 4) if mine else 0.0}
                c.time_limited = plan.raced
                out.append(c)
        return out

    def _explain(self, data: Data, seconds: float) -> None:
        p, reasons, solution = data.project, [], {}
        for aim, cheapest, words in (("earliest_finish_days", False, "finish on day {} at the earliest"), ("lowest_cost", True, "cost at least {:,.2f}")):
            limit = p.deadline if not cheapest else p.budget
            if limit is None:
                continue
            free = Project(p.tasks, p.capacity, p.day_cents, p.overhead, p.deadline if cheapest else None, None if cheapest else p.budget)
            plan = model.schedule(free, cheapest, seconds / 3, data.seed)
            if plan.starts:
                got = model.cost(p, plan.starts, plan.ways) / 100 if cheapest else model.finish(p, plan.starts, plan.ways)
                solution[aim] = got
                other = "deadline" if cheapest else "budget"
                kept = f" within the {other}" if (p.deadline if cheapest else p.budget) is not None else ""
                reasons.append(f"Without the {'budget' if cheapest else 'deadline'}, the project can {words.format(got)}{kept}" + ("." if plan.status == "optimal" else ", as far as the search got."))
        if not reasons:
            reasons.append("The deadline and the budget cannot both be kept, and dropping either one alone does not help.")
        other = compute.second("cpsat")
        passed, detail = compute.confirm(model.by_day(p), other, seconds, data.seed) if other else (None, "CP-SAT proved it; no second engine is installed")
        raise Infeasible(reasons, [Check(name="infeasible", kind="cross_solver", passed=passed, detail=detail)], solution)

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        if "rcp" in problem.datasets:
            return check_instance(problem.datasets["rcp"], solution)
        return check_plan(problem, params.start, params.weekends, params.overhead_per_day, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, b, p = best.metrics, baseline.metrics, data.project
        chain = f"The longest chain of dependent tasks takes {data.chain} days, so no plan can finish earlier" + (", and this one does not." if m["finish_days"] > data.chain else ". This one finishes with it.")
        findings = [Finding(status="verified", text=chain)]
        goal = "cheaper" if best.name == "cheapest" else "faster"
        if best.name == "cheapest" or m["finish_days"] > data.chain:
            findings.append(Finding(status="estimate", text=f"The optimizer reports that no {goal} plan exists.") if m.get("proven_optimal") else Finding(status="uncertain", text=f"The search stopped on its time limit. A {goal} plan may exist, by up to {m.get('gap', 0):.1%}."))
        if p.benchmark:
            return f"The plan finishes on day {m['finish_days']}; starting the longest chain first finishes on day {b['finish_days']}.", findings
        fits = all(limit is None or value <= limit for limit, value in ((p.deadline, b["finish_days"]), (p.budget, b["cost"] * 100)))
        findings.append(Finding(status="verified", text=f"Starting the longest chain first, with the cheapest offers, finishes on day {b['finish_days']} at {b['cost']:,.2f}" + ("." if fits else ", which breaks a limit.")))
        if "finish_days_p80" in m:
            chance = f" The deadline is met in {m['chance_of_deadline']:.1%} of them." if "chance_of_deadline" in m else ""
            findings.append(Finding(status="estimate", text=f"In {data.params.simulations:,} simulations with the given shortest and longest lengths, half finish by day {m['finish_days_p50']:g} and 80% by day {m['finish_days_p80']:g}.{chance}"))
            if m["cost_p80"] != m["cost_p50"] or m["cost_p50"] != m["cost"]:
                kept = f" The budget is kept in {m['chance_of_budget']:.1%} of them." if "chance_of_budget" in m else ""
                findings.append(Finding(status="estimate", text=f"Half of the simulations cost no more than {m['cost_p50']:,.2f}, and 80% no more than {m['cost_p80']:,.2f}.{kept}"))
            if (worst := best.solution["overruns"]) and worst[0]["extra_cost"] > 0:
                w = worst[0]
                findings.append(Finding(status="estimate", text=f"{w['task']} can overrun the most: at its longest it adds {w['extra_cost']:,.2f} and moves the finish by {w['later_finish_days']:g} days."))
            findings.append(Finding(status="assumption", text="The simulated delays are independent of each other, and every length between the shortest and the longest is possible."))
        else:
            findings.append(Finding(status="assumption", text="Every task takes exactly as long as given. With min_days and max_days, the risk of finishing late can be simulated."))
        for t in p.tasks:
            middle = median(w.cents for w in t.ways)
            for w in t.ways:
                if len(t.ways) > 2 and middle and not 0.6 <= w.cents / middle <= 1.6:
                    findings.append(Finding(status="uncertain", text=f"The offer of {w.supplier} for {t.name}, {w.cents / 100:,.2f}, is far from the middle offer of {middle / 100:,.2f}. Check that it covers the same work."))
        date = f" ({m['finish_date']})" if "finish_date" in m else ""
        return f"The {best.name} plan finishes on working day {m['finish_days']}{date} at a cost of {m['cost']:,.2f}.", findings
