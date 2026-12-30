"""Judges a water plan from the files. It imports nothing from the solver and has a model of its own."""

from __future__ import annotations

import csv
import math
from typing import Any

from mycel.core import Check, Problem

SECONDS = 20

def _rows(path: str | None) -> list[dict[str, str]]:
    if path is None:
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _n(row: dict[str, str], column: str, empty: float = 0.0) -> float:
    raw = row.get(column, "").replace(",", "").strip("$£€% ")
    return float(raw) if raw else empty


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def _best(f: dict[str, Any], goal: str, water: float) -> tuple[float | None, bool]:
    """The best net value, or the least shortage score, that any plan can have, and whether the search
    was finished. None if no plan keeps the limits."""
    import numpy as np
    from scipy.optimize import Bounds, LinearConstraint, milp
    from scipy.sparse import coo_matrix

    demands, periods, sources = f["demands"], f["periods"], f["sources"]
    flows = [(i, s) for i, r in enumerate(demands) for s in sources if (s, r["user"]) in f["loss"]]
    n, users = len(flows), f["users"]
    stock = {k: n + i for i, k in enumerate((s, p) for s in f["store"] for p in periods)}
    crop = {u: n + len(stock) + i for i, u in enumerate(f["harvest"])}
    alive = {u: n + len(stock) + len(crop) + i for i, u in enumerate(f["harvest"])}
    worst = n + len(stock) + 2 * len(crop)
    size, cells, low, high = worst + 1, [], [], []

    def rule(terms: list[tuple[int, float]], lo: float, hi: float) -> None:
        cells.extend((len(low), j, a) for j, a in terms)
        low.append(lo)
        high.append(hi)

    cost, floor, top, whole = np.zeros(size), np.zeros(size), np.full(size, np.inf), np.zeros(size)
    top[worst] = 1
    reach = [1 - f["loss"][s, demands[i]["user"]] for i, s in flows]
    price = [_n(f["supply"].get((s, demands[i]["period"]), {}), "cost") for i, s in flows]
    everything = sum(_n(r, "demand") for r in demands)
    by_row, by_user, by_source = {}, {}, {}
    for j, (i, s) in enumerate(flows):
        r = demands[i]
        by_row.setdefault(i, []).append((j, reach[j]))
        by_user.setdefault(r["user"], []).append((j, reach[j]))
        by_source.setdefault((s, r["period"]), []).append((j, 1.0))
        cost[j] = price[j] - (0 if r["user"] in crop else _n(r, "value") * reach[j]) if goal == "value" else -reach[j] / everything
    for i, r in enumerate(demands):
        rule(by_row.get(i, []), _n(r, "minimum"), _n(r, "demand"))
    for s in sources:
        for t, p in enumerate(periods):
            row = f["supply"].get((s, p), {})
            comes, taken = _n(row, "available") * water, by_source.get((s, p), [])
            rule(taken, -np.inf, _n(row, "most", np.inf))
            if s in f["store"]:
                keep = 1 - _n(f["store"][s], "loss_percent") / 100
                before = [(stock[s, periods[t - 1]], -keep)] if t else []
                rule([*taken, (stock[s, p], 1.0), *before], -np.inf, comes + (0 if t else _n(f["store"][s], "start") * keep))
                top[stock[s, p]] = _n(f["store"][s], "capacity")
                floor[stock[s, p]] = _n(f["store"][s], "end") if t == len(periods) - 1 else 0
            else:
                rule(taken, -np.inf, comes)
    rule(list(enumerate(price)), -np.inf, f["limits"].get("budget", np.inf))
    for u in users:
        wanted = sum(_n(r, "demand") for r in demands if r["user"] == u)
        rule(by_user.get(u, []), f["limits"].get("served", 0.0) * wanted, np.inf)
        if goal == "shortage":
            rule([*by_user.get(u, []), (worst, wanted)], wanted, np.inf)
    if goal == "shortage":
        cost[worst] = 1
    for u, full in f["harvest"].items():
        mine = [(i, r) for i, r in enumerate(demands) if r["user"] == u and _n(r, "demand")]
        gain = [(j, -full * _n(r, "response") / _n(r, "demand") * a) for i, r in mine for j, a in by_row.get(i, [])]
        # The harvest is at most what the water allows, or nothing at all.
        rule([(crop[u], 1.0), (alive[u], -full * (1 - sum(_n(r, "response") for _, r in mine))), *gain], -np.inf, 0)
        rule([(crop[u], 1.0), (alive[u], -full)], -np.inf, 0)
        cost[crop[u]], top[crop[u]], top[alive[u]], whole[alive[u]] = -1 if goal == "value" else 0, full, 1, 1
    a, b, v = zip(*cells)
    rules = LinearConstraint(coo_matrix((v, (a, b)), shape=(len(low), size)).tocsr(), low, high)
    found = milp(cost, integrality=whole, bounds=Bounds(floor, top), constraints=rules, options={"time_limit": SECONDS, "mip_rel_gap": 1e-6 if water == 1 else 1e-4})
    if found.x is None:
        return None, found.status == 2
    bound = found.fun if found.mip_dual_bound is None else found.mip_dual_bound
    return -bound if goal == "value" else bound + 1, found.status == 0


def check(problem: Problem, solution: dict[str, Any]) -> list[Check]:
    files, limits = problem.datasets, {c.name: c.value for c in problem.limits()}
    demands, supply = _rows(files["demands"]), {(r["source"], r["period"]): r for r in _rows(files["sources"])}
    store, harvest = {r["source"]: r for r in _rows(files.get("storage"))}, {r["user"]: _n(r, "harvest") for r in _rows(files.get("harvests"))}
    periods, sources, users = (list(dict.fromkeys(k)) for k in ((p for _, p in supply), (s for s, _ in supply), (r["user"] for r in demands)))
    loss = {(r["source"], r["user"]): _n(r, "loss_percent") / 100 for r in _rows(files["links"])} if "links" in files else {(s, u): 0.0 for s in sources for u in users}
    slack = 1e-6 * max(1.0, *(_n(r, "demand") for r in demands)) * 10
    near = lambda a, b: math.isclose(a, b, rel_tol=1e-6, abs_tol=max(slack, 0.01))  # noqa: E731

    broken, got, taken, spent = [], {}, {}, 0.0
    known = {(r["user"], r["period"]) for r in demands}
    for r in solution["deliveries"]:
        key, link = (r["user"], r["period"]), (r["source"], r["user"])
        if key not in known or link not in loss or (r["source"], r["period"]) not in supply or r["taken"] < 0:
            broken.append(f"{r['source']} cannot serve {r['user']} in {r['period']}")
            continue
        if abs(r["taken"] * (1 - loss[link]) - r["delivered"]) > slack:
            broken.append(f"{r['taken']} from {r['source']} brings {r['user']} {r['taken'] * (1 - loss[link]):.6g}, not {r['delivered']}")
        got[key] = got.get(key, 0.0) + r["taken"] * (1 - loss[link])
        taken[r["source"], r["period"]] = taken.get((r["source"], r["period"]), 0.0) + r["taken"]
        spent += r["taken"] * _n(supply[r["source"], r["period"]], "cost")
    checks = [_check("deliveries", broken, f"{len(solution['deliveries'])} deliveries, each over a link that exists", "constraint")]
    if broken:
        return checks

    broken, told = [], {(r["source"], r["period"]): r for r in solution["sources"]}
    if len(told) != len(solution["sources"]) or told.keys() != {(s, p) for s in sources for p in periods}:
        return [*checks, _check("sources", ["a source or a period is missing from the account"], "")]
    for s in sources:
        kept, has = store.get(s), _n(store.get(s, {}), "start")
        for p in periods:
            row, t, used = supply.get((s, p), {}), told[s, p], taken.get((s, p), 0.0)
            has = has * (1 - _n(kept, "loss_percent") / 100) if kept else 0.0
            left = has + _n(row, "available") - used
            if left < -slack or used > _n(row, "most", math.inf) + slack:
                broken.append(f"{s} cannot give {used:.6g} in {p}")
            has = min(max(left, 0.0), _n(kept, "capacity") if kept else 0.0)
            if any(abs(a - b) > slack for a, b in ((used, t["taken"]), (has, t["stored_after"]), (max(left, 0.0) - has, t["unused"]), (_n(row, "available"), t["available"]))):
                broken.append(f"the account of {s} in {p} is not as told")
        if kept and has < _n(kept, "end") - slack:
            broken.append(f"{s} ends with {has:.6g}, below the {_n(kept, 'end'):.6g} that must be left")
    checks.append(_check("sources", broken, f"the water of {len(sources)} sources followed through {len(periods)} periods", "constraint"))

    broken, value = [], 0.0
    rows, shares = {r["user"]: r for r in solution["users"]}, {}
    for r in demands:
        has = got.get((r["user"], r["period"]), 0.0)
        if not _n(r, "minimum") - slack <= has <= _n(r, "demand") + slack:
            broken.append(f"{r['user']} gets {has:.6g} in {r['period']}, outside {_n(r, 'minimum'):g} to {_n(r, 'demand'):g}")
    wrong = [] if rows.keys() == set(users) and len(rows) == len(solution["users"]) else ["the list of users is not complete"]
    for u in rows.keys() & set(users):
        mine = [(got.get((u, r["period"]), 0.0), r) for r in demands if r["user"] == u]
        wanted, has = sum(_n(r, "demand") for _, r in mine), sum(g for g, _ in mine)
        worth = harvest[u] * max(0.0, 1 - sum(_n(r, "response") * (1 - g / _n(r, "demand")) for g, r in mine if _n(r, "demand"))) if u in harvest else sum(g * _n(r, "value") for g, r in mine)
        value, shares[u], t = value + worth, has / wanted if wanted else 1.0, rows[u]
        if not (near(wanted, t["demand"]) and near(has, t["delivered"]) and near(wanted - has, t["short"]) and abs(shares[u] - t["share"]) < 1e-5 and near(worth, t["value"])):
            wrong.append(f"{u} gets {has:.6g} of {wanted:.6g} worth {worth:.6g}, not as told")
    if spent > limits.get("budget", math.inf) * (1 + 1e-6) + 0.01:
        broken.append(f"the water costs {spent:,.2f}, over the budget")
    if min(shares.values(), default=1.0) < limits.get("served", 0.0) - 1e-5:
        broken.append(f"someone gets only {min(shares.values()):.2%} of the demand")
    checks.append(_check("limits", broken, f"every demand, minimum and limit is kept, for {spent:,.2f}", "constraint"))
    t, wanted, has = solution["totals"], sum(_n(r, "demand") for r in demands), sum(got.values())
    lowest = min(shares.values(), default=1.0)
    wrong += [f"{k} is {true:,.6g}, not {t[k]:,.6g}" for k, true in {"value": value, "water_cost": spent, "net_value": value - spent, "delivered": has, "short": wanted - has}.items() if not near(true, t[k])]
    if abs(lowest - t["lowest_share"]) > 1e-5:
        wrong.append(f"the lowest share is {lowest:.4f}, not {t['lowest_share']}")
    checks.append(_check("value", wrong, f"{has:,.6g} delivered, worth {value:,.2f}, added up again for {len(users)} users"))
    if "scenarios" not in solution:
        return checks

    goal = "value" if problem.parameters.get("goal") == "value" or not problem.parameters.get("goal") and (harvest or any(r.get("value") for r in demands)) else "shortage"
    facts = {"demands": demands, "periods": periods, "sources": sources, "users": users, "supply": supply, "store": store, "harvest": harvest if goal == "value" else {}, "loss": loss, "limits": limits}
    ours = value - spent if goal == "value" else 1 - lowest + (wanted - has) / wanted
    (best, done), slip = _best(facts, goal, 1.0), (1e-5 * max(1.0, abs(ours)) if goal == "value" else 1e-4) + solution["room"]
    ok = None if best is None or not done else (best <= ours + slip if goal == "value" else best >= ours - slip)
    detail = f"the second model finds that no plan can {'bring more than' if goal == 'value' else 'score below'} {best:,.6g}, and this one has {ours:,.6g}" if best is not None else "the second model found no plan"
    checks.append(Check(name="no better plan", kind="optimality", passed=ok, detail=detail + ("" if done else ", but it ran out of time"), required=done))
    broken, unsure = [] if [r["water"] for r in solution["scenarios"]] == [0.5, 0.7, 0.85, 1.15] else ["a scenario is missing"], 0
    for r in solution["scenarios"]:
        best, done = _best(facts, goal, r["water"]) if r["possible"] is not None else (None, False)
        if not done:
            unsure += 1
        elif (best is not None) != r["possible"] or best is None and any(r.get(k) is not None for k in ("net_value", "short", "lowest_share")):
            broken.append(f"with {r['water']:.0%} of the water the second model says otherwise")
        elif best is not None:
            mine = r["net_value"] if goal == "value" else 1 - r["lowest_share"] + r["short"] / wanted
            if abs(best - mine) > max(1e-4, 3e-4 * abs(best)):
                broken.append(f"with {r['water']:.0%} of the water the best is {best:,.6g}, not {mine:,.6g}")
    checks.append(_check("scenarios", broken, f"{len(solution['scenarios']) - unsure} of {len(solution['scenarios'])} amounts of water solved again with the second model", "cross_solver"))
    return checks
