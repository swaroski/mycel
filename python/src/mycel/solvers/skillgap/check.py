"""Judges the plan from the files. It imports nothing from the solver, and finds the best choice by integer programming where that one moves people along chains."""

from __future__ import annotations

import csv
import datetime as dt
import math
from collections import Counter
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


def _check(name: str, wrong: list[str], fine: str, kind: str = "independent") -> Check:
    return Check(name=name, kind=kind, passed=not wrong, detail="; ".join(wrong[:3]) + (f" and {len(wrong) - 3} more" if len(wrong) > 3 else "") if wrong else fine)


def _best(pairs: list[tuple[str, str]], gap: dict[str, int], price: dict[str, float], each: int, budget: float | None) -> tuple[int, float]:
    """The most places that can be filled, and the least that costs."""
    if not pairs:
        return 0, 0.0
    groups = [[("p", n), ("s", s)] for n, s in pairs]
    rows = {g: i for i, g in enumerate(dict.fromkeys(g for two in groups for g in two))}
    a = csr_matrix((np.ones(2 * len(pairs)), ([rows[g] for two in groups for g in two], np.repeat(np.arange(len(pairs)), 2))), shape=(len(rows), len(pairs)))
    cost = np.array([price[s] for _, s in pairs])
    limits = [LinearConstraint(a, -np.inf, [each if kind == "p" else gap[x] for kind, x in rows])]
    if budget is not None:
        limits.append(LinearConstraint(cost[None, :], -np.inf, budget + 1e-9))
    whole = {"integrality": np.ones(len(pairs)), "bounds": (0, 1)}
    most = milp(-np.ones(len(pairs)), constraints=limits, **whole)
    count = round(-most.fun)
    least = milp(cost, constraints=[*limits, LinearConstraint(np.ones((1, len(pairs))), count, count)], **whole)
    return count, float(least.fun)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    money = lambda raw: float(raw.replace(",", "").strip("$£€ ")) if raw else None  # noqa: E731
    day, needed = dt.date.fromisoformat(solution["today"]), _rows(problem.datasets["needed"])
    price, held = {r["skill"]: money(r.get("cost")) for r in needed}, _rows(problem.datasets["skills"])
    wishes = {(r["name"], r["skill"]) for r in _rows(problem.datasets.get("willing"))}
    dates: dict[tuple[str, str], list[str]] = {}
    for r in held:
        dates.setdefault((r["name"], r["skill"]), []).append(r.get("valid_until", "")[:10])
    # ISO dates sort as text, and an empty one never runs out.
    valid = {k for k, all_ in dates.items() if "" in all_ or max(all_) >= str(day)}
    given = Counter(r["skill"] for r in solution["training"])
    counted, gap, alone = [], {}, []
    if [r["skill"] for r in solution["skills"]] != [r["skill"] for r in needed]:
        return [_check("complete", ["the answer does not have every skill once"], "", "constraint")]
    for n, r in zip(needed, solution["skills"], strict=True):
        who = [p for p, s in valid if s == n["skill"]]
        gap[n["skill"]] = missing = max(0, int(float(n["people"].replace(",", ""))) - len(who))
        each = price[n["skill"]]
        true = (int(float(n["people"].replace(",", ""))), len(who), missing, given[n["skill"]], missing - given[n["skill"]])
        if (r["needed"], r["have"], r["gap"], r["trained"], r["left"]) != true or (r["cost"] is None) != (each is None) or each is not None and abs(r["cost"] - each * given[n["skill"]]) > 0.0051:
            counted.append(f"{n['skill']} should have {true}")
        alone += [{"skill": n["skill"], "name": who[0]}] if len(who) == 1 and not missing else []
    counted += [] if solution["alone"] == alone else [f"{len(alone)} skills hang on one person"]
    pairs = [(r["name"], r["skill"]) for r in solution["training"]]
    wrong = [f"{n} never asked to learn {s}" for n, s in pairs if (n, s) not in wishes]
    wrong += [f"{n} has {s} already" for n, s in pairs if (n, s) in valid]
    wrong += [f"{n} learns {k} things" for n, k in Counter(n for n, _ in pairs).items() if k > params["each"]]
    wrong += [f"{s} is taught to more people than are missing" for s, k in given.items() if k > gap.get(s, 0)]
    wrong += ["somebody learns the same thing twice"] if len(set(pairs)) != len(pairs) else []
    wrong += [f"{r['skill']} costs {price.get(r['skill'])}" for r in solution["training"] if r["cost"] != price.get(r["skill"])]
    spent = math.fsum(price.get(s) or 0.0 for _, s in pairs)
    if params["budget"] is not None and spent > params["budget"] + 1e-6:
        wrong.append(f"the training costs {spent:,.2f}, over the budget")
    soon = {}
    for (n, s), all_ in dates.items():
        if s in price and (n, s) in valid and "" not in all_ and (left := (dt.date.fromisoformat(max(all_)) - day).days) <= params["soon_days"]:
            soon[n, s] = (max(all_), left)
    told = {(r["name"], r["skill"]): (r["valid_until"], r["days_left"]) for r in solution["expiring"]}
    dated = [f"{' '.join(k)}: {soon.get(k, 'not soon')}" for k in sorted(set(soon) | set(told)) if soon.get(k) != told.get(k)] + (["one is listed twice"] if len(told) != len(solution["expiring"]) else [])
    checks = [
        _check("today", [] if params["today"] is None or str(params["today"]) == str(day) else [f"the day asked for is {params['today']}"], f"looked at from {day}", "constraint"),
        _check("skills", counted, f"{len(valid)} valid skills of {len({n for n, _ in dates})} people counted again"),
        _check("training", wrong, f"{len(pairs)} trainings, each wanted, needed and within the limits", "constraint"),
        _check("certificates", dated, f"the dates of {sum('' not in a for a in dates.values())} certificates looked at again"),
    ]
    if "best" in solution:
        count, cost = _best([w for w in sorted(wishes) if w not in valid and gap.get(w[1])], gap, {s: p or 0.0 for s, p in price.items()}, params["each"], params["budget"])
        fine = len(pairs) == count and abs(spent - cost) < 0.01 and solution["best"]["closed"] == count and abs(solution["best"]["training_cost"] - cost) < 0.01
        checks.append(_check("best choice", [] if fine else [f"{count} gaps can be closed for {cost:,.2f}"], f"no choice closes more than {count} gaps, or as many for less, by integer programming", "optimality"))
    return checks
