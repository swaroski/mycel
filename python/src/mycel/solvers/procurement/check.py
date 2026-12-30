"""Judges a purchase from the files. It imports nothing from the solver, and has a model of its own for the second engine."""

from __future__ import annotations

import csv
import math
from typing import Any

from mycel import compute
from mycel.core import Check, Problem
from mycel.skills.constraints import broken as over

SMALL, SECONDS = 300, 10


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str | None, empty: float = 0.0) -> float:
    raw = (raw or "").replace(",", "").strip("$£€ ")
    return float(raw[:-1]) / 100 if raw.endswith("%") else float(raw) if raw else empty


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def check(problem: Problem, solution: dict[str, Any]) -> list[Check]:
    near = lambda a, b, by=6e-3: (a is None) == (b is None) and (a is None or abs(a - b) <= by + 1e-9 * abs(b))  # noqa: E731
    needs = [r for r in _rows(problem.datasets["needs"]) if _number(r["quantity"])]
    need, within = {r["item"]: _number(r["quantity"]) for r in needs}, {r["item"]: _number(r.get("within_days"), math.inf) for r in needs}
    about = {r["supplier"]: r for r in _rows(problem.datasets["suppliers"])} if "suppliers" in problem.datasets else {}
    offers: dict[tuple[str, str], list[dict[str, str]]] = {}
    for r in _rows(problem.datasets["offers"]):
        offers.setdefault((r["supplier"], r["item"]), []).append(r)
    fact = lambda s, i, k, empty: next((_number(r[k]) for r in offers[s, i] if r.get(k)), empty)  # noqa: E731
    extra = lambda s, k: _number(about.get(s, {}).get(k))  # noqa: E731

    wrong, spent, count, bought = [], {}, {}, {i: [] for i in need}
    for o in solution["orders"]:
        s, i, n = o["supplier"], o["item"], o["quantity"]
        if (s, i) not in offers or i not in need or s in [x for x, _, _ in bought[i]]:
            wrong.append(f"{s} makes no offer for {i}, or gets two orders for it")
            continue
        price = max((_number(r.get("from_quantity")), _number(r["price"])) for r in offers[s, i] if _number(r.get("from_quantity")) <= n)[1] if any(_number(r.get("from_quantity")) <= n for r in offers[s, i]) else math.nan
        days = fact(s, i, "lead_days", None)
        if n != int(n) or n < 1 or not near(o["price"], price, 1e-9) or not near(o["cost"], n * price) or o["lead_days"] != days:
            wrong.append(f"{n:g} {i} from {s} cost {price:g} each, {n * price:,.2f} in all")
        if n < fact(s, i, "min_order", 0) or n > fact(s, i, "capacity", math.inf) or (days or 0) > within[i]:
            wrong.append(f"{s} cannot deliver {n:g} {i} in time")
        bought[i].append((s, n, n * price))
        spent[s], count[s] = spent.get(s, 0.0) + n * price, count.get(s, 0) + 1
    wrong += [f"{need[i]:g} {i} are needed, and {sum(n for _, n, _ in b):g} are bought" for i, b in bought.items() if sum(n for _, n, _ in b) < need[i]]
    wrong += [f"the order to {s} is worth {v:,.2f}, less than the {extra(s, 'min_value'):,.2f} it takes" for s, v in spent.items() if v < extra(s, "min_value") - 1e-4]
    checks = [_check("orders", wrong, f"{len(solution['orders'])} orders cover {len(need)} items at the prices, quantities and lead times on offer", "constraint")]
    if not spent or any(not b for b in bought.values()):
        return checks

    goods = sum(spent.values())
    cost = goods + sum(extra(s, "order_cost") for s in spent)
    rated = all(about.get(s, {}).get("reliability") for s in spent) and goods > 0
    reliability = sum(extra(s, "reliability") * v for s, v in spent.items()) / goods if rated else None
    shares = {s: v / goods if goods else 0.0 for s, v in spent.items()}
    values = {
        "share": max(shares.values()), "suppliers": len(spent), "budget": cost, "item_share": max(n / sum(q for _, q, _ in b) for b in bought.values() for _, n, _ in b),
        "surplus": max(sum(n for _, n, _ in b) / need[i] - 1 for i, b in bought.items()), **({"reliability": reliability} if rated else {}),
    }
    checks.append(_check("limits", over(problem, values), f"{len(problem.constraints)} limits hold: {len(spent)} suppliers, at most {values['share']:.1%} of the spending for one, {cost:,.2f} in all", "constraint"))

    t, broken = solution["totals"], []
    totals = {"cost": cost, "goods": goods, "suppliers_used": len(spent), "largest_share": values["share"], "reliability": reliability, "surplus_units": sum(sum(n for _, n, _ in b) - need[i] for i, b in bought.items())}
    broken += [f"{k} is {v:,.4f}" if v is not None else f"{k} is not known" for k, v in totals.items() if not near(t[k], v, 6e-5 if k in ("largest_share", "reliability") else 6e-3)]
    if [r["supplier"] for r in solution["suppliers"]] != sorted(spent) or [r["item"] for r in solution["items"]] != list(need):
        broken.append("a supplier or an item is missing from the overview")
    else:
        broken += [f"{r['supplier']} gets {spent[r['supplier']]:,.2f}" for r in solution["suppliers"] if not (near(r["spend"], spent[r["supplier"]]) and near(r["share"], shares[r["supplier"]], 2e-6) and near(r["order_cost"], extra(r["supplier"], "order_cost")) and r["items"] == count[r["supplier"]])]
        for r in solution["items"]:
            b = bought[r["item"]]
            n = sum(q for _, q, _ in b)
            if r["needed"] != need[r["item"]] or r["bought"] != n or r["suppliers"] != len(b) or not near(r["average_price"], sum(c for *_, c in b) / n, 2e-6):
                broken.append(f"{r['item']} is not as told")
    checks.append(_check("figures", broken, f"costs, shares and quantities added up again, {cost:,.2f} in all"))
    if t.get("proven_optimal") and not any(c.passed is False for c in checks):
        checks.append(_cheaper(problem, need, within, offers, about, cost))
    return checks


def _cheaper(problem: Problem, need: dict, within: dict, offers: dict, about: dict, cost: float) -> Check:
    """Asks a second engine for the cheapest purchase, counted in units above the least of each price step."""
    engine = compute.second("highs", ("scip", "z3"))
    if engine is None or sum(map(len, offers.values())) > SMALL:
        return Check(name="second engine", kind="cross_solver", passed=None, required=False, detail="no second engine is installed" if engine is None else f"the list has more than {SMALL} prices")
    limits, m, parts = {c.name: c.value for c in problem.limits()}, compute.LinearModel(), []
    fixed = {s: m.var(cost=_number(about.get(s, {}).get("order_cost"))) for s in {s for s, _ in offers}}
    for (s, i), rows in offers.items():
        if i not in need or max(_number(r.get("lead_days")) for r in rows) > within[i]:
            continue
        low, high = (f(_number(r.get(k), e) for r in rows) for f, k, e in ((max, "min_order", 0.0), (min, "capacity", math.inf)))
        steps, picks = sorted((_number(r.get("from_quantity")), _number(r["price"])) for r in rows), {}
        for k, (start, price) in enumerate(steps):
            first = max(start, low, 1)
            last = min(high, steps[k + 1][0] - 1 if k + 1 < len(steps) else math.inf, max(first, need[i]))
            if first <= last:
                on, more = m.var(cost=first * price), m.var(high=last - first, cost=price)
                m.add({more: 1, on: first - last}, high=0)
                parts.append((s, i, price, {on: first, more: 1.0}))
                picks[on] = 1.0
        m.add({**picks, fixed[s]: -1.0}, high=0)
    units = lambda keep: {v: n for s, i, _, q in parts if keep(s, i) for v, n in q.items()}  # noqa: E731
    money = lambda weight: {v: n * price * weight(s) for s, i, price, q in parts for v, n in q.items()}  # noqa: E731
    for i, n in need.items():
        whole = units(lambda _, j: j == i)  # noqa: B023
        m.add(whole, low=n, high=n * (1 + limits.get("surplus", math.inf)))
        for s in fixed if "item_share" in limits else ():
            mine = units(lambda t, j: (t, j) == (s, i))  # noqa: B023
            m.add({v: mine.get(v, 0.0) - limits["item_share"] * w for v, w in whole.items()}, high=0)
    for s, x in fixed.items():
        m.add({**money(lambda t: float(t == s)), x: -_number(about.get(s, {}).get("min_value"))}, low=0)  # noqa: B023
        if "share" in limits:
            m.add(money(lambda t: (t == s) - limits["share"]), high=0)  # noqa: B023
    if "reliability" in limits:
        m.add(money(lambda t: _number(about[t]["reliability"]) - limits["reliability"]), low=0)
    if "suppliers" in limits:
        m.add({x: 1.0 for x in fixed.values()}, high=limits["suppliers"])
    found = m.solve(engine, SECONDS, gap=1e-7)
    if found.status != "optimal":
        return Check(name="second engine", kind="cross_solver", passed=None, required=False, detail=f"{engine} did not finish in {SECONDS} seconds")
    same = found.objective >= cost - 0.01 - 1e-6 * cost
    return Check(name="second engine", kind="cross_solver", passed=same, detail=f"{engine} finds nothing cheaper with a model of its own" if same else f"{engine} finds a purchase for {found.objective:,.2f}")
