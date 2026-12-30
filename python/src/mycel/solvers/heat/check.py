"""Judges a cooling plan from the files. It imports nothing from the solver and has a model of its own."""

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
    return float(raw) if raw else empty


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def check(problem: Problem, weight: float, solution: dict[str, Any]) -> list[Check]:
    districts, rows = {r["district"]: r for r in _rows(problem.datasets["districts"])}, _rows(problem.datasets["measures"])
    limits = {c.name: c.value for c in problem.limits()}
    heat, people, old = ({n: _n(r[k]) for n, r in districts.items()} for k in ("heat", "people", "vulnerable"))
    near = lambda a, b: math.isclose(a, b, rel_tol=1e-6, abs_tol=0.01)  # noqa: E731

    def option(district: str, measure: str) -> dict[str, str] | None:
        fits = {r.get("district", ""): r for r in rows if r["measure"] == measure}
        return fits.get(district) or fits.get("")

    def judge(units: list[dict[str, Any]], budget: float, w: float) -> tuple[list[str], dict[str, float], dict[str, float]]:
        """The rules a plan breaks, its totals, and the heat left in each district."""
        broken, cost, cooled = [], 0.0, dict.fromkeys(districts, 0.0)
        for u in units:
            o = option(u["district"], u["measure"]) if u["district"] in districts else None
            if o is None or not 0 < u["units"] <= _n(o.get("most"), math.inf) or u["units"] != int(u["units"]):
                broken.append(f"{u['units']} {u['measure']} in {u['district']} is not possible")
                continue
            cost += u["units"] * _n(o["cost"])
            cooled[u["district"]] += u["units"] * _n(o["cooling"])
        if len({(u["district"], u["measure"]) for u in units}) != len(units):
            broken.append("a measure is listed twice in a district")
        left = {n: max(0.0, h - cooled[n]) for n, h in heat.items()}
        if cost > budget * (1 + 1e-9) + 1e-3:
            broken.append(f"it costs {cost:,.2f}, over the budget of {budget:,.2f}")
        if (worst := max(left.values())) > limits.get("hottest", math.inf) + 1e-6:
            broken.append(f"a district stays {worst:.4g} degrees too hot")
        for_old, for_all = (math.fsum((heat[n] - left[n]) * who[n] for n in districts) for who in (old, people))
        return broken, {"relief_vulnerable": for_old, "relief_all": for_all, "relief_weighted": for_all + (w - 1) * for_old, "cost": cost, "hottest_left": worst}, left

    broken, sums, left = judge(solution["plan"], limits["budget"], weight)
    checks = [_check("limits", broken, f"{len(solution['plan'])} measures fit their districts and the budget, for {sums['cost']:,.2f}", "constraint")]
    if broken:
        return checks
    wrong = [f"{k} is {v:,.4f}, not {solution['totals'][k]:,.4f}" for k, v in sums.items() if not near(v, solution["totals"][k])]
    for r in solution["plan"]:
        o = option(r["district"], r["measure"]) or {}
        if not (near(r["cost"], r["units"] * _n(o["cost"])) and near(r["cooling"], r["units"] * _n(o["cooling"]))):
            wrong.append(f"the figures of {r['measure']} in {r['district']} are not as told")
    if [r["district"] for r in solution["districts"]] != list(districts):
        wrong.append("a district is missing")
    for r in solution["districts"]:
        n = r["district"]
        if not (near(r["heat_left"], left[n]) and near(r["heat"], heat[n]) and near(r["people"], people[n]) and near(r["vulnerable"], old[n]) and near(r["cost"], math.fsum(p["cost"] for p in solution["plan"] if p["district"] == n))):
            wrong.append(f"the figures of {n} are not as told")
    checks.append(_check("figures", wrong, f"cost, cooling and relief of {len(districts)} districts worked out again"))
    if "others" not in solution:
        return checks

    broken = [] if [(round(o["budget"] / limits["budget"], 6) if limits["budget"] else 1, o["vulnerable_weight"]) for o in solution["others"]] == [*((b if limits["budget"] else 1, weight) for b in (0.5, 0.75, 1.25, 1.5, 2.0)), (1, 1), (1, 20)] else ["another plan is missing"]
    for o in solution["others"]:
        if not o["possible"]:
            broken += ["a plan that is not possible has figures"] * bool(o["units"] or o["cost"] is not None)
            continue
        bad, s, _ = judge(o["units"], o["budget"], o["vulnerable_weight"])
        broken += bad + [f"{k} with a budget of {o['budget']:,.0f} is {v:,.2f}, not {o[k]:,.2f}" for k, v in s.items() if k in o and not near(v, o[k])]
        if o["vulnerable_weight"] == weight and (s["relief_weighted"] - sums["relief_weighted"]) * (o["budget"] - limits["budget"]) < -1e-3 * max(1.0, limits["budget"]):
            broken.append(f"the plan for {o['budget']:,.0f} does not fit this one")
    checks.append(_check("other plans", broken, f"{len(solution['others'])} plans for other budgets and weights checked by the same rules"))

    # The money goes to the best value first, in parts of units. No plan with whole units can do better.
    offers = []
    for n, h in heat.items():
        mine = [o for m in dict.fromkeys(r["measure"] for r in rows) if (o := option(n, m)) and _n(o["cooling"])]
        for o in sorted(mine, key=lambda o: _n(o["cost"]) / _n(o["cooling"])):
            take = min(h, _n(o.get("most"), math.inf) * _n(o["cooling"]))
            offers.append(((people[n] + (weight - 1) * old[n]) * take, _n(o["cost"]) / _n(o["cooling"]) * take))
            h -= take
    money, bound = limits["budget"], 0.0
    for worth, cost in sorted((o for o in offers if o[1]), key=lambda o: -o[0] / o[1]):
        part = min(1.0, money / cost)
        bound, money = bound + worth * part, money - cost * part
    ours = sums["relief_weighted"]
    checks.append(Check(name="bound", kind="optimality", passed=ours <= bound * (1 + 1e-9) + 1e-3, detail=f"no plan within the budget can bring more than {bound:,.0f} weighted person-degrees, and this one brings {ours:,.0f}"))
    if engine := compute.second("highs", ("scip", "z3")):
        found = _second(engine, districts, rows, option, {n: people[n] + (weight - 1) * old[n] for n in districts}, heat, limits)
        sure = found.status == "optimal"
        gain = -(found.objective or 0.0)
        ok = gain <= ours + 1e-5 * max(1.0, ours) if sure else None
        # A plan from a search that ran out of time does not claim to be the best.
        checks.append(Check(name="second optimizer", kind="cross_solver", passed=ok, required=sure and solution["proven"], detail=f"{engine} finds {gain:,.2f} as the most relief, from a model of its own" if sure else f"{engine} did not finish in {SECONDS} seconds"))
    return checks


def _second(engine: str, districts: dict, rows: list, option: Any, worth: dict[str, float], heat: dict[str, float], limits: dict[str, float]) -> compute.Outcome:
    """The same question as a model of the heat that is left."""
    m, spent, scale = compute.LinearModel(), {}, max(1.0, *worth.values())
    for n in districts:
        left = m.var(0, min(heat[n], limits.get("hottest", math.inf)), worth[n] / scale, False)
        cooled = {left: 1.0}
        for name in dict.fromkeys(r["measure"] for r in rows):
            if (o := option(n, name)) and _n(o["cooling"]):
                v = m.var(0, min(_n(o.get("most"), math.inf), math.ceil(heat[n] / _n(o["cooling"]))))
                cooled[v], spent[v] = _n(o["cooling"]), _n(o["cost"])
        m.add(cooled, heat[n])
    m.add(spent, high=limits["budget"])
    found = m.solve(engine, SECONDS)
    if found.objective is not None:
        found.objective = found.objective * scale - sum(worth[n] * heat[n] for n in districts)
    return found
