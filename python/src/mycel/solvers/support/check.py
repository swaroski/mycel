"""Judges a choice of programmes from the files. It imports nothing from the solver."""

from __future__ import annotations

import csv
import math
from typing import Any

import numpy as np

from mycel.core import Check, Problem


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str | None, empty: float = 0.0) -> float:
    raw = (raw or "").replace(",", "")
    return empty if not raw else float(raw[:-1]) / 100 if raw.endswith("%") else float(raw)


def _check(name: str, broken: list[str], fine: str, kind: str = "independent", required: bool = True) -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine, required=required)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    work = {r["programme"]: r for r in _rows(problem.datasets["programmes"])}
    places = {r["place"]: r for r in _rows(problem.datasets["places"])}
    limits = {c.name: c.value for c in problem.limits()}
    ws, ps = list(work), list(places)
    column = lambda rows, k, empty=0.0: np.array([_number(r.get(k), empty) for r in rows.values()])  # noqa: E731
    effect, half, cost, setup = column(work, "effect"), (column(work, "high") - column(work, "low")) / 2, column(work, "cost"), column(work, "setup")
    people, income = column(places, "people"), column(places, "income")
    weight = (float(people @ income) / people.sum() / income) ** params["poverty_weight"]
    most = np.floor(np.outer(column(work, "eligible", 1.0), people) + 1e-9)
    for j, r in enumerate(places.values()):
        for w in filter(None, (x.strip() for x in r.get("without", "").split(";"))):
            most[ws.index(w), j] = 0

    def grid(rows: list[dict[str, Any]]) -> np.ndarray | None:
        out = np.zeros((len(ws), len(ps)))
        for r in rows:
            if r["programme"] not in work or r["place"] not in places or r["people"] <= 0 or r["people"] != int(r["people"]) or out[ws.index(r["programme"]), ps.index(r["place"])]:
                return None
            out[ws.index(r["programme"]), ps.index(r["place"])] = r["people"]
        return out

    def faults(n: np.ndarray) -> list[str]:
        money = n * cost[:, None] + (n > 0) * setup[:, None]
        out = [f"{ws[i]} in {ps[j]} can reach {most[i, j]:g} people" for i, j in zip(*np.nonzero(n > most))]
        out += [f"{ps[j]} has {people[j]:g} people" for j in np.flatnonzero(n.sum(axis=0) > people + 1e-9)]
        slack = 1e-6 * max(1.0, limits["budget"])
        if money.sum() > limits["budget"] + slack:
            out.append(f"it costs {money.sum():,.2f}")
        for name, axis, who in (("programme_share", 1, ws), ("place_share", 0, ps)):
            if name in limits:
                out += [f"{who[k]} takes more than {limits[name]:.0%} of the budget" for k in np.flatnonzero(money.sum(axis=axis) > limits[name] * limits["budget"] + slack)]
        if n.sum() < limits.get("people_reached", 0):
            out.append(f"it reaches {n.sum():g} people")
        return out

    plans = [grid(solution["choices"]), *(grid(a["people"]) for a in solution["alternatives"])]
    if any(p is None for p in plans):
        return [_check("limits", ["a programme or a place is not in the file, or is there twice"], "", "constraint")]
    n = plans[0]
    checks = [_check("limits", faults(n), "the money, the people in each place and all limits hold", "constraint")]
    broken = [f"plan {k}: {bad[0]}" for k, p in enumerate(plans[1:], 1) if (bad := faults(p))]
    if [a["plan"] for a in solution["alternatives"]] != list(range(1, len(plans))):
        broken.append("the other plans are not numbered from 1")
    checks.append(_check("other plans", broken, f"{len(plans) - 1} other plans hold the same limits"))

    money, value = n * cost[:, None] + (n > 0) * setup[:, None], effect[:, None] * weight
    # The same 2,000 draws as the solver's, from the seed of the problem: one per programme, then one per programme and place.
    luck = np.random.default_rng(problem.seed)
    one, two = luck.standard_normal((2000, len(ws))), luck.standard_normal((2000, len(ws), len(ps)))

    def judge(one: np.ndarray, two: np.ndarray) -> dict[str, Any]:
        worlds = (effect + one * half / 1.96)[:, :, None] + two * (np.abs(effect) * params["place_variation"])[:, None]
        each = np.stack([(worlds * weight * p).sum(axis=(1, 2)) for p in plans], axis=1)  # type: ignore[operator]
        top = each.max(axis=1)
        first = (each >= top[:, None] - 1e-9).argmax(axis=1)
        inside = np.array([(p > 0).any(axis=1) & ((p * cost[:, None]).sum(axis=1) + setup > 0) for p in plans])  # type: ignore[union-attr]
        return {
            "works": (worlds > 0).mean(axis=0),
            "in_best": inside[first].mean(axis=0),
            "chance_nearly_best": float((each[:, 0] >= top - np.abs(top) / 10).mean()),
            "expected_loss": float((top - each[:, 0]).mean()),
            "benefit_low": float(np.percentile(each[:, 0], 5)),
            "benefit_high": float(np.percentile(each[:, 0], 95)),
        }

    same = judge(one, two)
    broken = []
    for r in solution["choices"]:
        i, j = ws.index(r["programme"]), ps.index(r["place"])
        mine = {"money": money[i, j], "gain_per_person": effect[i], "weight": weight[j], "benefit": n[i, j] * value[i, j], "chance_it_works": same["works"][i, j]}
        broken += [f"{k} of {r['programme']} in {r['place']} is {v:,.4g}" for k, v in mine.items() if not math.isclose(v, r[k], rel_tol=1e-7, abs_tol=0.0051 if k in ("money", "benefit") else 6e-5)]
    if [r["programme"] for r in solution["programmes"]] != ws:
        broken.append("a programme is missing from the list")
    else:
        for i, r in enumerate(solution["programmes"]):
            if abs(r["money"] - money[i].sum()) > 0.0051 or r["people"] != n[i].sum() or abs(r["chance_in_best_plan"] - same["in_best"][i]) > 6e-5:
                broken.append(f"{r['programme']} gets {money[i].sum():,.0f}, and is in the best plan with a chance of {same['in_best'][i]:.1%}")
    benefit, total = float((n * value).sum()), float(money.sum())
    mine = {"benefit": benefit, "income_gain": float((n.sum(axis=1) * effect).sum()), "people": n.sum(), "money": total, "benefit_per_money": benefit / total if total else 0.0, **{k: v for k, v in same.items() if k not in ("works", "in_best")}}
    broken += [f"{k} is {v:,.6g}, not {solution['totals'][k]:,.6g}" for k, v in mine.items() if not math.isclose(v, solution["totals"][k], rel_tol=1e-7, abs_tol=6e-5 if k in ("benefit_per_money", "chance_nearly_best") else 0.0051)]
    checks.append(_check("figures", broken, "money, benefits and chances worked out again from the files"))

    # Fresh draws from another seed, four times as many.
    fresh = np.random.default_rng([problem.seed, 1])
    new = judge(fresh.standard_normal((8000, len(ws))), fresh.standard_normal((8000, len(ws), len(ps))))
    told, chance = solution["totals"], new["chance_nearly_best"]
    allowed = 0.02 + 4 * math.sqrt(max(chance * (1 - chance), 0.01) * (1 / 2000 + 1 / 8000))
    broken = [f"with other draws the chance is {chance:.1%}, not {told['chance_nearly_best']:.1%}"] if abs(chance - told["chance_nearly_best"]) > allowed else []
    checks.append(_check("chances", broken, f"8,000 other draws put the chance of being best or within 10% of it at {chance:.0%}", "simulation"))

    # A linear program in which setup costs may be paid in part. No plan can give more than it does.
    from scipy.optimize import linprog

    cells = [(i, j) for i in range(len(ws)) for j in range(len(ps)) if most[i, j]]
    price = np.array([cost[i] + setup[i] / most[i, j] for i, j in cells])
    rows, high = [price], [limits["budget"]]
    for j in range(len(ps)):
        rows.append(np.array([float(c[1] == j) for c in cells]))
        high.append(people[j])
    for name, side, count in (("programme_share", 0, len(ws)), ("place_share", 1, len(ps))):
        for k in range(count) if name in limits else []:
            rows.append(price * [c[side] == k for c in cells])
            high.append(limits[name] * limits["budget"])
    if "people_reached" in limits:
        rows.append(-np.ones(len(cells)))
        high.append(-limits["people_reached"])
    scale = np.maximum(1.0, np.abs(np.array(rows)).max(axis=1))
    lp = linprog([-value[c] for c in cells], A_ub=np.array(rows) / scale[:, None], b_ub=np.array(high) / scale, bounds=[(0, most[c]) for c in cells])
    if lp.status == 0:
        gap = (-lp.fun - benefit) / max(1e-9, abs(lp.fun))
        broken = [f"another plan may give {gap:.1%} more"] if gap > 0.05 else []
        checks.append(_check("near the most possible", broken, f"a looser problem solved apart allows {max(gap, 0):.1%} more at most", "cross_solver", required=False))
    return checks
