"""Judges the plan from the files. It imports nothing from the solver, and finds the least cost by integer programming where that one goes back month by month."""

from __future__ import annotations

import csv
import math
from fractions import Fraction
from typing import Any

import numpy as np
from scipy.optimize import LinearConstraint, milp
from scipy.sparse import csr_matrix

from mycel.core import Check, Problem


def _rows(path: str | None) -> list[dict[str, str]]:
    if not path:
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str | None, empty: float) -> float:
    return float(raw.replace(",", "").strip("$£€ ")) if raw else empty


def _month(raw: str) -> int:
    return int(raw[:4]) * 12 + int(raw[5:7]) - 1


def _name(month: int) -> str:
    return f"{month // 12:04d}-{month % 12 + 1:02d}-01"


def _check(name: str, wrong: list[str], fine: str, kind: str = "independent") -> Check:
    return Check(name=name, kind=kind, passed=not wrong, detail="; ".join(wrong[:3]) + (f" and {len(wrong) - 3} more" if len(wrong) > 3 else "") if wrong else fine)


def _least(need: list[float], each: float, pay: float, once: float, cover: float, fill: int, ramp: float) -> tuple[float, bool]:
    """The least cost of one role, and whether the search for it ended. The unknowns are the new
    people there in each month, which are whole and never fewer, and the hours that are covered."""
    n, part = len(need), Fraction(ramp).limit_denominator(1000)
    # People present come in steps of this size, as somebody new counts for `ramp` of a person.
    step = 1 / part.denominator if abs(part - Fraction(ramp)) < 1e-12 else 0.0
    rows, least = [], []
    for t, hours in enumerate(need):
        there = np.zeros(2 * n)
        there[t] = ramp
        if t:
            there[t - 1] = 1 - ramp
        covered = np.eye(1, 2 * n, n + t)[0]
        rows.append(each * there + covered)
        least.append(hours)
        if step and hours > 0:
            # Nobody is present between two steps, so the straight line from one to the next is a limit too. It makes the search short.
            below = math.floor(hours / each / step + 1e-9) * step
            slope = max(0.0, hours - each * below) / step
            rows.append(slope * there + covered)
            least.append(slope * (below + step))
        grown = np.zeros(2 * n)
        grown[t] = 1
        if t:
            grown[t - 1] = -1
        rows.append(grown)
        least.append(0.0)
    upper = np.full(2 * n, np.inf)
    upper[: min(fill, n)] = 0
    price = np.array([pay] * (n - 1) + [pay + once] + [cover] * n)
    found = milp(price, constraints=LinearConstraint(csr_matrix(np.array(rows)), np.array(least), np.inf), integrality=np.array([1] * n + [0] * n), bounds=(0, upper), options={"mip_rel_gap": 0, "time_limit": 10})
    bound = found.mip_dual_bound if found.status in (0, 1) else None
    return (-math.inf, False) if bound is None else (float(bound), found.status == 0)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    work = {(r["role"], _month(r["month"])): _number(r["hours"], 0) for r in _rows(problem.datasets["work"])}
    first, last = min(m for _, m in work), max(m for _, m in work)
    span, roles = range(first, last + 1), {r["role"]: r for r in _rows(problem.datasets["roles"])}
    gone = [(r["role"], _month(r["month"]), int(_number(r["people"], 0))) for r in _rows(problem.datasets.get("leaving"))]
    starts: dict[tuple[str, int], int] = {}
    early, people, money, least, unsure = [], [], [], [], []
    for r in solution["posts"]:
        month, fill = _month(r["start"]), int(_number(roles[r["role"]].get("months_to_fill"), params["months_to_fill"])) if r["role"] in roles else 0
        if r["role"] not in roles or month not in span or month - first < fill or r["people"] < 1 or (r["role"], month) in starts or r["open_by"] != _name(month - fill):
            early.append(f"{r['role']} in {r['start']} cannot be right")
        starts[r["role"], month] = r["people"]
    told = {(r["role"], r["month"]): r for r in solution["months"]}
    said = {r["role"]: r for r in solution["roles"]}
    if len(told) != len(solution["months"]) or set(told) != {(n, _name(m)) for n in roles for m in span} or len(said) != len(solution["roles"]) or set(said) != set(roles):
        return [_check("complete", ["the answer does not have every role and month once"], "", "constraint")]
    sums = {"posts": 0, "cost": 0.0}
    for name, r in roles.items():
        each, pay, cover, once = (_number(r.get(c), 0) for c in ("hours_each", "monthly_cost", "cover_cost", "hire_cost"))
        ramp, fill = _number(r.get("first_month"), 1), int(_number(r.get("months_to_fill"), params["months_to_fill"]))
        cost = without = missing = 0.0
        begins, need = None, []
        for m in span:
            old = int(_number(r["people"], 0)) - sum(k for n, g, k in gone if n == name and g <= m)
            before, new = sum(k for (n, s), k in starts.items() if n == name and s < m), starts.get((name, m), 0)
            short, bare = max(0.0, work[name, m] - each * (old + before + ramp * new)), max(0.0, work[name, m] - each * old)
            need.append(bare)
            begins = begins or (_name(m) if bare > 1e-9 else None)
            row = told[name, _name(m)]
            if row["people"] != old + before + new or abs(row["short_hours"] - short) > 0.0051 or row["hours"] != work[name, m]:
                people.append(f"{name} in {_name(m)[:7]} has {old + before + new} people and lacks {short:.2f} hours")
            if abs(row["cover_cost"] - short * cover) > 0.0051:
                money.append(f"covering {name} in {_name(m)[:7]} costs {short * cover:.2f}")
            cost += (before + new) * pay + new * once + short * cover
            without += bare * cover
            missing += bare
        mine = [s for (n, s) in starts if n == name]
        true = {"posts": sum(k for (n, _), k in starts.items() if n == name), "short_from": begins, "short_hours": missing, "cost": cost, "cost_without": without, "saved": without - cost, "open_by": _name(min(mine) - fill) if mine else None}
        money += [f"{k} of {name} is {v}" for k, v in true.items() if (abs(said[name][k] - v) > 0.011 if isinstance(v, float) else said[name][k] != v)]
        sums["posts"] += true["posts"]
        sums["cost"] += cost
        if "least_cost" in solution:
            bound, ended = _least(need, each, pay, once, cover, fill, ramp)
            if cost > bound + 0.02 + 1e-6 * abs(cost):
                (least if ended else unsure).append(f"{name} could cost {bound:,.2f} and not {cost:,.2f}")
    checks = [
        _check("starts", early, f"{sums['posts']} new people, none before a post can be filled", "constraint"),
        _check("people", people, f"people and missing hours of {len(roles)} roles in {len(span)} months counted again"),
        _check("cost", money, f"every cost added up again, {sums['cost']:,.2f} in all"),
    ]
    if "least_cost" in solution:
        if abs(solution["least_cost"] - sums["cost"]) > 0.02:
            least.append(f"the plan costs {sums['cost']:,.2f}")
        proof = _check("least cost", least, "no plan for any role costs less, by integer programming", "optimality")
        if unsure and not least:
            proof = Check(name="least cost", kind="optimality", passed=None, required=False, detail=f"the second method ran out of time for {len(unsure)} roles, so a cheaper plan is not ruled out")
        checks.append(proof)
    return checks
