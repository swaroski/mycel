from __future__ import annotations

import math
import random
from typing import Any

from pydantic import Field

from mycel import compute
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import constraints, tables

from .check import check

MOST_JOBS, MOST_STARTS = 500, 60_000
ROUNDS = 3000  # of taking jobs out and putting them back
EXACT = 25_000  # combinations with single servers up to which the whole problem goes to the optimizer


class Params(Strict):
    slot: float = Field(1.0, gt=0, le=24, description="The length of a slot in hours. Jobs start on a slot, and a server is paid for every slot it is on")


def some(raw: str) -> int:
    value = tables.whole(raw)
    if value < 1:
        raise ValueError(f"{raw!r} is below 1")
    return value


def above(raw: str) -> float:
    value = tables.number(raw)
    if value <= 0:
        raise ValueError(f"{raw!r} is not above 0")
    return value


class Data:
    def __init__(self, problem: Problem, params: Params):
        from . import model

        self.slot, self.seed = params.slot, problem.seed
        self.budget = constraints.at_most(problem).get("budget", math.inf)
        self.rows = tables.read(problem.datasets["jobs"], {"job": tables.text, "gpus": some, "memory": tables.positive, "hours": above, "deadline": above}, {"earliest": tables.positive})
        self.types = tables.read(problem.datasets["servers"], {"server": tables.text, "gpus": some, "memory": tables.positive, "price": tables.positive}, {"count": tables.whole, "speed": above})
        for role, column, rows in (("jobs", "job", self.rows), ("servers", "server", self.types)):
            seen = set()
            for r in rows:
                if r[column] in seen:
                    raise NeedsInput(f"Line {r.line} of {role} has {r[column]} a second time. Every {column} needs its own name.")
                seen.add(r[column])
        if len(self.rows) > MOST_JOBS:
            raise TooLarge(f"There are {len(self.rows)} jobs, and this solver takes {MOST_JOBS}. Plan the ones with near deadlines first.")
        if wrong := next((r for r in self.types if r["count"] is not None and r["count"] < 0), None):
            raise NeedsInput(f"Line {wrong.line} of servers has a negative count.")
        slots = lambda hours: math.ceil(hours / self.slot - 1e-9)  # noqa: E731
        self.kinds = [model.Kind(r["server"], r["gpus"], r["price"] * self.slot, len(self.rows) if r["count"] is None else min(r["count"], len(self.rows))) for r in self.types]
        self.jobs, stuck = [], []
        for r in self.rows:
            fits = [s["gpus"] >= r["gpus"] and s["memory"] >= r["memory"] and k.count > 0 for s, k in zip(self.types, self.kinds)]
            took = tuple(slots(r["hours"] / (s["speed"] or 1.0)) if ok else 0 for s, ok in zip(self.types, fits))
            job = model.Job(r["job"], r["gpus"], slots(r["earliest"] or 0.0), math.floor(r["deadline"] / self.slot + 1e-9), took)
            self.jobs.append(job)
            if not any(fits):
                stuck.append(f"{job.name} needs {r['gpus']} GPUs with {r['memory']:g} GB on one server, and no server has that.")
            elif not any(model.starts(job, k) for k in range(len(self.kinds))):
                least = (job.earliest + min(d for d in took if d)) * self.slot
                stuck.append(f"{job.name} cannot end before hour {least:g} on any server, and its deadline is hour {r['deadline']:g}.")
        if stuck:
            raise Infeasible(stuck[:5] + ([f"{len(stuck) - 5} more jobs have such problems."] if len(stuck) > 5 else []), [Check(name="infeasible", kind="constraint", passed=True, detail="read from the files")])
        count = sum(len(model.starts(j, k)) for j in self.jobs for k in range(len(self.kinds)))
        if count > MOST_STARTS:
            raise TooLarge(f"That is {count:,} combinations of job, server and starting time, and this solver takes {MOST_STARTS:,}. Set `slot` to {math.ceil(self.slot * count / MOST_STARTS)} hours or more.")


class GpuPlanner(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("highs")
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, plan: Any, bound: float | None = None) -> Candidate:
        jobs, h = [], data.slot
        order = {(k, s): None for k, s, _ in sorted(plan.at.values())}
        number, seen = {}, [0] * len(data.kinds)
        for k, s in order:  # numbers without holes
            seen[k] += 1
            number[k, s] = seen[k]
        for i, (k, s, t) in sorted(plan.at.items(), key=lambda p: (p[1][2], p[0])):
            r = data.rows[i]
            jobs.append({"job": r["job"], "server": data.kinds[k].name, "number": number[k, s], "gpus": r["gpus"], "start": t * h, "end": t * h + r["hours"] / (data.types[k]["speed"] or 1.0), "deadline": r["deadline"]})
        servers = []
        for (k, s), n in number.items():
            on = int((plan.used[k][s] > 0).sum())
            servers.append({"server": data.kinds[k].name, "number": n, "hours": on * h, "cost": on * data.kinds[k].price, "used": float(plan.used[k][s].sum()) / (on * data.kinds[k].gpus)})
        cost, hours = math.fsum(s["cost"] for s in servers), math.fsum(s["hours"] for s in servers)
        solution = {"method": name, "jobs": jobs, "servers": servers, "totals": {"cost": cost, "server_hours": hours}}
        paid = sum(int((u > 0).sum()) * k.gpus for k, us in zip(data.kinds, plan.used) for u in us)
        metrics: dict[str, Any] = {"cost": round(cost, 2), "server_hours": round(hours, 2), "gpu_use": round(sum(int(u.sum()) for us in plan.used for u in us) / max(1, paid), 4), "tightest": round(min((j["deadline"] - j["end"] for j in jobs), default=0.0), 2)}
        if bound is not None:
            proven = cost - bound <= 1e-6 * max(1.0, cost)
            metrics |= {"least_possible": round(min(bound, cost), 2), "proven_optimal": proven}
        return Candidate(name=name, solution=solution, metrics=metrics, score=cost, time_limited=bound is not None and not metrics["proven_optimal"])

    def baseline(self, data: Data) -> Candidate:
        from . import model

        return self._candidate(data, "most urgent first", model.greedy(data.jobs, data.kinds)[0])

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        from . import model

        whole, of = model.joint(data.jobs, data.kinds)
        found = whole.solve(seconds=seconds * 0.4)
        if found.status == "infeasible":
            self._explain(data, seconds * 0.4)
        first, left = model.greedy(data.jobs, data.kinds)
        plans = [] if left else [first.rebuild(random.Random(data.seed), ROUNDS, seconds * 0.2).improve()]
        if found.values:
            chosen = [of[x] for x in of for _ in range(int(found.values[x]))]
            if plan := model.spread(data.jobs, data.kinds, chosen):
                plans.append(plan.improve())
        bound = found.bound if found.bound is not None and math.isfinite(found.bound) else 0.0
        near = lambda: plans and min(p.cost for p in plans) - bound <= 1e-6 * max(1.0, bound)  # noqa: E731
        if not near() and (found.status == "optimal" or not plans):
            most = [min(k.count, max(2, 1 + max((len(p.used[i]) for p in plans), default=k.count))) for i, k in enumerate(data.kinds)]
            every = [k.count for k in data.kinds]
            size = lambda servers: sum(n * len(model.starts(j, k)) for j in data.jobs for k, n in enumerate(servers))  # noqa: E731
            best = min((p.cost for p in plans), default=math.inf)
            if size(every) <= EXACT:
                most = every
            if size(most) <= EXACT:
                status, plan = model.exact(data.jobs, data.kinds, most, best - 1e-6 * max(1.0, best), seconds * 0.3)
                plans += [plan.improve()] if plan else []
                if most == every and status in ("optimal", "infeasible"):
                    if not plans:
                        raise Infeasible(["The jobs do not fit on the servers before their deadlines, because the free GPUs are spread over several servers."], [Check(name="infeasible", kind="cross_solver", passed=None, detail="HiGHS proved it with every server by itself")])
                    bound = min(p.cost for p in plans)
        if not plans:
            return []
        plan = min(plans, key=lambda p: p.cost)
        if bound > data.budget * (1 + 1e-9):
            raise Infeasible([f"The jobs cannot be done in time for less than {bound:,.2f}, and the budget is {data.budget:,.2f}. The cheapest plan found costs {plan.cost:,.2f}."], [Check(name="infeasible", kind="optimality", passed=True, detail="the least cost was proven without the budget")])
        if plan.cost > data.budget * (1 + 1e-9):
            raise TooLarge(f"There was not enough time to tell whether the budget of {data.budget:,.2f} is enough. The cheapest plan found costs {plan.cost:,.2f}, and none can cost less than {bound:,.2f}.")
        return [self._candidate(data, "least rent", plan, bound)]

    def _explain(self, data: Data, seconds: float) -> None:
        """Says how much later the deadlines would have to be."""
        from dataclasses import replace

        from . import model

        def fits(more: int) -> bool:
            later = [replace(j, deadline=j.deadline + more) for j in data.jobs]
            return not model.greedy(later, data.kinds)[1] or bool(model.joint(later, data.kinds, cost=False)[0].solve(seconds=seconds / 10, gap=1.0).values)

        reasons, low, high = ["The servers do not have enough GPU hours before the deadlines."], 0, 1
        while not fits(high) and high < 4096:
            low, high = high, high * 2
        while high - low > 1:
            middle = (low + high) // 2
            low, high = (low, middle) if fits(middle) else (middle, high)
        reasons.append(f"Every deadline about {high * data.slot:g} hours later would do, or more servers.")
        other = compute.second("highs")
        passed, detail = compute.confirm(model.joint(data.jobs, data.kinds, cost=False)[0], other, seconds / 2) if other else (None, "HiGHS proved it. No second engine is installed")
        raise Infeasible(reasons, [Check(name="infeasible", kind="cross_solver", passed=passed, detail=detail)])

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.slot, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, b, s, findings = best.metrics, baseline.metrics, best.solution, []
        missed = len(data.jobs) - len(baseline.solution["jobs"])
        findings.append(Finding(status="verified", text=f"Starting the most urgent job first, at once and where it adds least, {f'leaves {missed} jobs without a place in time' if missed else 'costs ' + format(b['cost'], ',.2f')}, against {m['cost']:,.2f} here."))
        findings.append(Finding(status="estimate", text="The optimizer reports that no plan is cheaper." if m["proven_optimal"] else f"The optimizer reports that no plan can cost less than {m['least_possible']:,.2f}, so a cheaper one may exist."))
        findings.append(Finding(status="verified", text=f"{m['gpu_use']:.0%} of the GPU hours paid for are used."))
        last = min(s["jobs"], key=lambda j: j["deadline"] - j["end"])
        findings.append(Finding(status="verified", text=f"{last['job']} has the least room: it ends at hour {last['end']:g}, and its deadline is hour {last['deadline']:g}."))
        findings.append(Finding(status="assumption", text="Jobs take the hours in the file, and servers can be had at the hour the plan wants them."))
        kinds: dict[str, int] = {}
        for r in s["servers"]:
            kinds[r["server"]] = kinds.get(r["server"], 0) + 1
        return f"Run the {len(s['jobs'])} jobs on {', '.join(f'{n} {k}' for k, n in kinds.items())} for {m['cost']:,.2f}. Every deadline is met.", findings
