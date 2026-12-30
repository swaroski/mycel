"""Judges a relief plan from the files. It imports nothing from the solver."""

from __future__ import annotations

import csv
import math
from typing import Any

from mycel.core import Check, Problem

NONE = math.inf


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str | None, other: float = 0.0) -> float:
    return float(raw.replace(",", "")) if raw else other


def _check(name: str, broken: list[str], fine: str, kind: str = "constraint") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    last, load = params["periods"], params["load"]
    limits = {c.name: c.value for c in problem.limits()}
    roads = {}
    for r in _rows(problem.datasets["roads"]):
        opens = r.get("opens", "").lower()
        roads[frozenset((r["from"], r["to"]))] = _number(r["hours"]), _number(r.get("tons_per_period"), NONE), NONE if opens in ("never", "closed") else _number(opens, 1)
    stock: dict[tuple[str, str], list[tuple[float, float]]] = {}  # what comes in, with its period
    need: dict[tuple[str, str], list[tuple[float, float]]] = {}
    weight: dict[tuple[str, str], float] = {}
    for r in _rows(problem.datasets["depots"]):
        stock.setdefault((r["depot"], r["item"]), []).append((_number(r.get("period"), 1), _number(r["tons"])))
    for r in _rows(problem.datasets["needs"]):
        if _number(r["tons"]):
            need.setdefault((r["place"], r["item"]), []).append((_number(r.get("period"), 1), _number(r["tons"])))
        weight[r["place"], r["item"]] = _number(r.get("priority"), 1)
    near = lambda a, b: math.isclose(a, b, abs_tol=2e-3, rel_tol=1e-5)  # noqa: E731

    # Every truck driven along its route.
    broken, off, on, hours = [], [], {}, [0.0] * (last + 1)
    sent = {k: [0.0] * (last + 1) for k in stock}
    got = {k: [0.0] * (last + 1) for k in need}
    for d in solution["deliveries"]:
        way, t, tons = d["route"].split(" > "), d["period"], d["tons"]
        legs = [frozenset(p) for p in zip(way, way[1:])]
        if (d["depot"], d["item"]) not in stock or (d["place"], d["item"]) not in need or way[0] != d["depot"] or way[-1] != d["place"] or not 1 <= t <= last or tons < 0:
            broken.append(f"{d['route']} does not lead from a depot with {d['item']} to a place that needs it")
            continue
        for leg in legs:
            if leg not in roads or roads[leg][2] > t:
                broken.append(f"the road {' to '.join(sorted(leg))} is not open in period {t}")
            on[leg, t] = on.get((leg, t), 0.0) + tons
        long = sum(roads[leg][0] for leg in legs if leg in roads)
        if not near(long, d["hours_one_way"]) or not near(2 * long * tons / load, d["truck_hours"]):
            off.append(f"{d['route']} takes {long:g} hours")
        hours[t] += 2 * long * tons / load
        sent[d["depot"], d["item"]][t] += tons
        got[d["place"], d["item"]][t] += tons
    broken += [f"{tons:g} tons use the road {' to '.join(sorted(leg))} in period {t}" for (leg, t), tons in on.items() if leg in roads and tons > roads[leg][1] + 2e-3]
    upto = lambda rows, t: sum(n for p, n in rows if p <= t)  # noqa: E731
    broken += [f"{d} sends more {i} than it has by period {t}" for (d, i), row in sent.items() for t in range(1, last + 1) if sum(row[: t + 1]) > upto(stock[d, i], t) + 2e-3]
    broken += [f"{p} gets more {i} than it needs by period {t}" for (p, i), row in got.items() for t in range(1, last + 1) if sum(row[: t + 1]) > upto(need[p, i], t) + 2e-3]
    checks = [_check("roads and stock", broken, f"{len(solution['deliveries'])} deliveries use open roads, stock that is there and no more than is needed")]

    share = {k: sum(row) / upto(need[k], last) for k, row in got.items()}
    broken = [f"{' '.join(k)} gets {v:.1%}" for k, v in share.items() if v < limits.get("lowest_share", 0) - 1e-4]
    broken += [f"period {t} takes {h:.4g} truck hours" for t, h in enumerate(hours) if h > limits.get("truck_hours", NONE) + 0.01]
    checks.append(_check("limits", broken, f"at least {min(share.values()):.0%} for every place, and at most {max(hours):,.4g} truck hours in a period"))

    wait = {k: sum(upto(need[k], t) - sum(got[k][: t + 1]) for t in range(1, last + 1)) for k in need}
    if [(p["place"], p["item"]) for p in solution["places"]] != list(need) or [p["period"] for p in solution["periods"]] != list(range(1, last + 1)):
        off.append("a place or a period is missing")
    for p in solution["places"]:
        k = p["place"], p["item"]
        if k in need and not (near(p["priority"], weight[k]) and near(p["needed"], upto(need[k], last)) and near(p["delivered"], sum(got[k])) and near(p["share"], share[k]) and near(p["ton_periods_waiting"], wait[k])):
            off.append(f"{' '.join(k)} gets {sum(got[k]):g} tons, {share[k]:.1%}")
    off += [f"period {t['period']} takes {hours[t['period']]:g} truck hours" for t in solution["periods"] if 1 <= t["period"] <= last and not near(t["truck_hours"], hours[t["period"]])]
    total = {"needed": sum(upto(v, last) for v in need.values()), "delivered": sum(map(sum, got.values())), "waiting": sum(wait.values()), "weighted_waiting": sum(weight[k] * v for k, v in wait.items()), "lowest_share": min(share.values()), "truck_hours": sum(hours)}
    off += [f"{k} is {v:,.6g}, not {solution['totals'][k]:,.6g}" for k, v in total.items() if not near(v, solution["totals"][k])]
    checks.append(_check("figures", off, "tons, shares, hours and waiting added up again", "independent"))
    if "prices" not in solution:
        return checks

    # With a price on stock, trucks, roads and shares, every ton chooses its cheapest way by itself.
    # What all of them then pay, less what the prices bring in, is a floor under every plan.
    price: dict[tuple, float] = {}
    for p in solution["prices"]:
        price[p["what"], p["place"], p["to"], p["item"], p["period"]] = p["price"]
    bound, small = 0.0, 1e-4
    for (what, a, b, i, t), v in price.items():
        room = {"stock": lambda: upto(stock[a, i], t), "hours": lambda: limits["truck_hours"], "road": lambda: roads[frozenset((a, b))][1], "least": lambda: -limits["lowest_share"] * upto(need[a, i], last)}[what]()
        bound -= v * room
    names = {n for leg in roads for n in leg}
    for i in {i for _, i in need}:
        reach = []
        for t in range(1, last + 1):
            far = {n: sum(price.get(("stock", n, "", i, u), 0.0) for u in range(t, last + 1)) if (n, i) in stock else NONE for n in names}
            for _ in names:  # Bellman and Ford, until nothing gets cheaper
                changed = False
                for leg, (long, _, opens) in roads.items():
                    if opens > t:
                        continue
                    a, b = sorted(leg)
                    cost = (small + price.get(("hours", "", "", "", t), 0.0)) * 2 * long / load + price.get(("road", a, b, "", t), 0.0) + price.get(("road", b, a, "", t), 0.0)
                    for x, y in ((a, b), (b, a)):
                        if far[x] + cost < far[y] - 1e-15:
                            far[y], changed = far[x] + cost, True
                if not changed:
                    break
            reach.append(far)
        for (p, item), rows in need.items():
            if item == i:
                for start, tons in rows:
                    ways = [weight[p, i] * (t - start) + reach[t - 1][p] - price.get(("least", p, "", i, 0), 0.0) for t in range(int(start), last + 1)]
                    bound += tons * min(weight[p, i] * (last - start + 1), *ways)
    cost = total["weighted_waiting"] + small * total["truck_hours"]
    slack = 1e-4 * max(1.0, cost)
    ok = min(price.values(), default=0.0) >= 0 and near(solution["bound"], bound) and cost <= bound + slack
    checks.append(_check("no better plan", [] if ok else [f"the prices prove {bound:,.6g}, and the plan costs {cost:,.6g}"], f"no plan can wait less than {bound:,.6g}, and this one waits {cost:,.6g}", "optimality"))
    return checks
