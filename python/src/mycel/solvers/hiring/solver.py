from __future__ import annotations

import datetime as dt
import math
from typing import Any

import numpy as np
from pydantic import Field

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from .check import check

MAX_MONTHS, MAX_ROLES, MAX_NEW = 60, 300, 400


class Params(Strict):
    months_to_fill: int = Field(3, ge=0, le=24, description="Months until somebody starts, for roles that do not say it")


def above_zero(raw: str) -> float:
    if (value := tables.number(raw)) <= 0:
        raise ValueError(f"{raw!r} is not above 0")
    return value


def count(raw: str) -> int:
    if (value := tables.whole(raw)) < 0:
        raise ValueError(f"{raw!r} is negative")
    return value


def share(raw: str) -> float:
    if not 0 <= (value := tables.number(raw)) <= 1:
        raise ValueError(f"{raw!r} is not a share between 0 and 1")
    return value


def first(raw: str) -> dt.date:
    return tables.date(raw if len(raw) > 7 else f"{raw}-01").replace(day=1)


def add(month: dt.date, n: int) -> dt.date:
    at = month.year * 12 + month.month - 1 + n
    return dt.date(at // 12, at % 12 + 1, 1)


class Role:
    def __init__(self, row: tables.Row, hours: list[float], gone: list[int], fill: int):
        self.name, self.each, self.pay, self.cover = row["role"], row["hours_each"], row["monthly_cost"], row["cover_cost"]
        self.once, self.ramp = row["hire_cost"] or 0.0, 1.0 if row["first_month"] is None else row["first_month"]
        self.fill = fill if row["months_to_fill"] is None else row["months_to_fill"]
        self.hours, self.here = np.array(hours), np.array([row["people"] - g for g in gone])
        self.gap = np.maximum(0.0, self.hours - self.here * self.each)

    def short(self, new: list[int]) -> np.ndarray:
        """Hours nobody is there for, when this many people start in each month."""
        new = np.array(new)
        return np.maximum(0.0, self.hours - (self.here + np.cumsum(new) - new * (1 - self.ramp)) * self.each)

    def cost(self, new: list[int]) -> float:
        return float(np.cumsum(new).sum() * self.pay + sum(new) * self.once + self.short(new).sum() * self.cover)


class Data:
    def __init__(self, problem: Problem, params: Params):
        text, files = tables.text, problem.datasets
        work = tables.read(files["work"], {"role": text, "month": first, "hours": tables.positive})
        roles = tables.read(files["roles"], {"role": text, "people": count, "hours_each": above_zero, "monthly_cost": tables.positive, "cover_cost": tables.positive}, {"hire_cost": tables.positive, "months_to_fill": count, "first_month": share})
        leaving = tables.read(files["leaving"], {"role": text, "month": first, "people": count}) if "leaving" in files else []
        start, last = min(r["month"] for r in work), max(r["month"] for r in work)
        n = (last.year - start.year) * 12 + last.month - start.month + 1
        if n > MAX_MONTHS or len(roles) > MAX_ROLES:
            raise TooLarge(f"There are {n} months and {len(roles)} roles, and this solver takes {MAX_MONTHS} and {MAX_ROLES}.")
        self.months = [add(start, k) for k in range(n)]
        names, hours, ask = [r["role"] for r in roles], {}, []
        for r in work:
            if (r["role"], r["month"]) in hours:
                ask.append(f"work line {r.line}: {r['role']} has two rows for {r['month']:%Y-%m}. Add them up.")
            hours[r["role"], r["month"]] = r["hours"]
        ask += [f"{n} is twice in roles." for n in dict.fromkeys(names) if names.count(n) > 1]
        ask += [f"{n} has work or people who leave, and no row in roles." for n in sorted({r["role"] for r in [*work, *leaving]} - set(names))]
        for name in dict.fromkeys(names):
            if missing := [m for m in self.months if (name, m) not in hours]:
                ask.append(f"{name} has no hours of work for {missing[0]:%Y-%m}. Write 0 if there is none.")
        if ask:
            raise NeedsInput(ask[:5])
        self.roles = []
        for r in roles:
            gone = [sum(x["people"] for x in leaving if x["role"] == r["role"] and x["month"] <= m) for m in self.months]
            if gone[-1] > r["people"]:
                raise NeedsInput([f"{gone[-1]} people leave {r['role']}, and only {r['people']} are there."])
            role = Role(r, [hours[r["role"], m] for m in self.months], gone, params.months_to_fill)
            if most(role) > MAX_NEW:
                raise TooLarge(f"{role.name} may need more than {MAX_NEW} new people. Check its hours, or split the role.")
            self.roles.append(role)


def most(role: Role) -> int:
    """More new people than this never pay, as nobody is missing any more."""
    return math.ceil(float(role.gap.max()) / (role.each * (role.ramp or 1.0)) - 1e-9)


def cheapest(role: Role, months: int) -> list[int]:
    """Goes back from the last month. `later[h]` is the least cost from here on with h new people already there."""
    top, cost, steps = most(role), np.zeros(most(role) + 1), []
    people = np.arange(top + 1)
    for t in reversed(range(months)):
        had, now = people[:, None], people[None, :]
        new = now - had
        short = np.maximum(0.0, role.hours[t] - (role.here[t] + had + new * role.ramp) * role.each)
        total = now * role.pay + new * role.once + short * role.cover + cost[None, :]
        total = np.where((new < 0) | ((t < role.fill) & (new > 0)), np.inf, total)
        # The first of equal ones, so that nobody is hired who saves nothing.
        pick = (total <= total.min(1, keepdims=True) + 1e-7).argmax(1)
        steps.append(pick)
        cost = total[people, pick]
    at, plan = 0, []
    for pick in reversed(steps):
        plan.append(int(pick[at]) - at)
        at = int(pick[at])
    return plan


def late(role: Role, months: int) -> list[int]:
    plan = [0] * months
    for t in range(months):
        missing = math.ceil(role.gap[t] / role.each - 1e-9) - sum(plan)
        if missing > 0 and t + role.fill < months:
            plan[t + role.fill] += missing
    return plan


class HiringPlanner(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, plan: Any) -> Candidate:
        out: dict[str, list] = {"posts": [], "months": [], "roles": []}
        for role in data.roles:
            new = plan(role, len(data.months))
            short, there = role.short(new), role.here + np.cumsum(new)
            posts = [{"role": role.name, "start": str(m), "people": k, "open_by": str(add(m, -role.fill))} for m, k in zip(data.months, new, strict=True) if k]
            out["posts"] += posts
            out["months"] += [{"role": role.name, "month": str(m), "hours": float(h), "people": int(p), "short_hours": round(float(s), 2), "cover_cost": round(float(s) * role.cover, 2)} for m, h, p, s in zip(data.months, role.hours, there, short, strict=True)]
            cost, without = role.cost(new), role.cost([0] * len(new))
            gap = next((str(m) for m, g in zip(data.months, role.gap, strict=True) if g > 1e-9), None)
            out["roles"].append({"role": role.name, "posts": sum(new), "short_from": gap, "short_hours": round(float(role.gap.sum()), 2), "cost": round(cost, 2), "cost_without": round(without, 2), "saved": round(without - cost, 2), "open_by": posts[0]["open_by"] if posts else None})
        rows = out["roles"]
        metrics = {"posts": sum(r["posts"] for r in rows), **{k: round(sum(r[k] for r in rows), 2) for k in ("cost", "cost_without", "saved")}, "short_hours": round(sum(r["short_hours"] for r in out["months"]), 2)}
        return Candidate(name=name, solution=out, metrics=metrics, score=metrics["cost"])

    def baseline(self, data: Data) -> Candidate:
        return self._candidate(data, "hire when it is short", late)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        best = self._candidate(data, "the cheapest plan", cheapest)
        best.solution["least_cost"] = best.metrics["cost"]
        return [best]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, m, out = best.solution, best.metrics, []
        for r in s["posts"][:6]:
            out.append(Finding(status="verified", text=f"{r['role']}: {r['people']} {'person' if r['people'] == 1 else 'people'} to start in {r['start'][:7]}, so open {'the post' if r['people'] == 1 else 'the posts'} by {r['open_by']}."))
        if rest := [r for r in s["roles"] if r["short_hours"] and not r["posts"]]:
            out.append(Finding(status="verified", text=f"{', '.join(r['role'] for r in rest[:5])}: hours are missing, and having them covered is cheaper than a new post."))
        if baseline.metrics["cost"] > m["cost"]:
            out.append(Finding(status="verified", text=f"Opening posts only once hours are missing would cost {baseline.metrics['cost'] - m['cost']:,.0f} more."))
        out.append(Finding(status="assumption", text="The hours of work are taken as certain, and new people stay until the plan ends. Try the plan with less work before you hire."))
        if not m["posts"]:
            return f"Open no post. Covering {m['short_hours']:,.0f} missing hours costs {m['cost']:,.0f} in {len(data.months)} months, and new people would cost more." if m["short_hours"] else "The people you have cover all the work.", out
        return f"Open {m['posts']} {'post' if m['posts'] == 1 else 'posts'}. Over {len(data.months)} months that costs {m['cost']:,.0f}, and having all missing hours covered costs {m['cost_without']:,.0f}.", out
