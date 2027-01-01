"""Judges the figures from the files. It imports nothing from the solver, and adds up fractions row by row."""

from __future__ import annotations

import csv
import datetime as dt
from collections import defaultdict
from fractions import Fraction
from math import comb
from typing import Any

from mycel.core import Check, Problem


def _rows(path: str | None) -> list[dict[str, str]]:
    if not path:
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _n(raw: str | None) -> Fraction:
    return Fraction(raw.replace(",", "").strip("$£€ ")) if raw else Fraction(0)


def _check(name: str, wrong: list[str], fine: str, kind: str = "independent") -> Check:
    return Check(name=name, kind=kind, passed=not wrong, detail="; ".join(wrong[:3]) + (f" and {len(wrong) - 3} more" if len(wrong) > 3 else "") if wrong else fine)


def _same(told: Any, true: Any) -> bool:
    return told is None and true is None or told is not None and true is not None and abs(float(told) - float(true)) < 0.0051 + abs(float(true)) * 1e-9


def _held(key: str, told: list[dict[str, Any]], true: dict[str, dict[str, Any]]) -> list[str]:
    got = {r[key]: r for r in told}
    wrong = [f"{k} is {'left out' if k in true else 'wrongly listed'}" for k in sorted(set(got) ^ set(true))] + (["one is listed twice"] if len(got) != len(told) else [])
    return wrong + [f"{c} of {k} should be {v if isinstance(v, str) else round(float(v), 4) if v is not None else 'empty'}" for k in set(got) & set(true) for c, v in true[k].items() if not (got[k][c] == v if isinstance(v, str) else _same(got[k][c], v))]


def _at_least(hits: int, tries: int, rate: Fraction) -> float:
    """The chance of so many hits or more: one less the chance of fewer, in whole numbers."""
    p = float(rate)
    fewer = sum(comb(tries, k) * rate.numerator**k * (rate.denominator - rate.numerator) ** (tries - k) for k in range(hits)) if tries <= 400 else None
    if fewer is not None:
        return float(1 - Fraction(fewer, rate.denominator**tries))
    # With many units, each term follows from the one before it.
    from math import exp, lgamma, log

    if p <= 0:
        return 0.0
    term = exp(lgamma(tries + 1) - lgamma(hits + 1) - lgamma(tries - hits + 1) + hits * log(p) + (tries - hits) * log(1 - p))
    total = 0.0
    for k in range(hits, tries + 1):
        total += term
        term *= (tries - k) / (k + 1) * p / (1 - p)
        if term < total * 1e-15:
            break
    return total


def check(problem: Problem, params: dict[str, Any], solution: dict[str, Any]) -> list[Check]:
    sales, returns = _rows(problem.datasets["sales"]), _rows(problem.datasets.get("returns"))
    costs = {r["product"]: r for r in _rows(problem.datasets["costs"])}
    days = [dt.date.fromisoformat(r["date"][:10]) for r in sales]
    span = (max(days) - min(days)).days + 1
    year, least = Fraction(365, span), Fraction(str(params["least_loss"]))
    # Each row as (what came in, what it cost), for its product and its customer.
    books: dict[tuple[str, str], list[tuple[Fraction, Fraction]]] = defaultdict(list)
    sold, back, below = defaultdict(Fraction), defaultdict(Fraction), defaultdict(list)
    parts: dict[str, dict[str, Fraction]] = defaultdict(lambda: defaultdict(Fraction))
    for r in sales:
        p, c, q = r["product"], costs[r["product"]], _n(r["quantity"])
        income, spent = q * _n(r["price"]) - _n(r.get("discount")), q * (_n(c["unit_cost"]) + _n(c.get("handling")))
        sold[p] += q
        if income < spent:
            below[p].append(spent - income)
        parts[p]["the discounts"] += _n(r.get("discount"))
        parts[p]["the cost of sending it"] += q * _n(c.get("handling"))
        parts[p]["margin"] += q * (_n(r["price"]) - _n(c["unit_cost"]))
        for key in (("product", p), ("customer", r.get("customer", ""))):
            books[key].append((income, spent))
    for r in returns:
        p, c, q = r["product"], costs[r["product"]], _n(r["quantity"])
        spent = q * _n(c.get("return_cost")) - _n(r.get("resold")) * _n(c["unit_cost"])
        back[p] += q
        parts[p]["the returns"] += _n(r["refund"]) + spent
        for key in (("product", p), ("customer", r.get("customer", ""))):
            books[key].append((-_n(r["refund"]), spent))
    came = {k: (sum(i for i, _ in rows), sum(s for _, s in rows)) for k, rows in books.items()}
    profit = {k: i - s for k, (i, s) in came.items()}

    true = {p: {"sold": sold[p], "returned": back[p], "revenue": came["product", p][0], "cost": came["product", p][1], "profit": profit["product", p], "kept": profit["product", p] / came["product", p][0] if came["product", p][0] > 0 else None} for p in sold}
    wrong = _held("product", solution["products"], true) + ([] if solution["days"] == span else [f"the sales cover {span} days"])
    checks = [_check("products", wrong, f"{len(sales)} sales and {len(returns)} returns of {len(sold)} products added up again")]
    # Once more without products or customers, straight down the files.
    whole = sum(_n(r["quantity"]) * _n(r["price"]) - _n(r.get("discount")) for r in sales) - sum(_n(r["refund"]) for r in returns)
    told = sum(r["revenue"] for r in solution["products"])
    checks.append(_check("total", [] if abs(told - float(whole)) < 0.01 * len(sold) + 0.01 else [f"all products together brought {float(whole):,.2f}"], f"the products come to the {float(whole):,.2f} of the files", "evidence"))

    lost = {p: -profit["product", p] for p in sold if profit["product", p] < 0 and -profit["product", p] >= least}
    wrong = _held("product", solution["losses"], {p: {"revenue": came["product", p][0], "loss": x, "loss_a_year": x * year} for p, x in lost.items()})
    for r in solution["losses"]:
        if (p := r["product"]) not in lost:
            continue
        cures = {w: a for w, a in parts[p].items() if w != "margin" and a > 0 and a >= lost[p]}
        if parts[p]["margin"] <= 0:
            fits = r["because"] == "the price"
        elif cures:
            fits = r["because"] in cures and cures[r["because"]] == max(cures.values())
        else:
            fits = r["because"] == "several costs together"
        if not fits:
            wrong.append(f"{p} does not lose money because of {r['because']}")
    if [r["rank"] for r in sorted(solution["losses"], key=lambda r: (-r["loss"], r["product"]))] != list(range(1, len(solution["losses"]) + 1)):
        wrong.append("the ranks do not follow the losses")
    checks.append(_check("losses", wrong, f"the cause of {len(lost)} losses tried by taking it away"))

    checks.append(_check("below_cost", _held("product", solution["below_cost"], {p: {"lines": Fraction(len(x)), "lost": sum(x), "lost_a_year": sum(x) * year} for p, x in below.items() if profit["product", p] >= 0 and sum(x) >= least}), f"{len(sales)} lines held against their cost"))
    often = {}
    for p in sold:
        rest = sum(sold.values()) - sold[p]
        if back[p] and rest:
            usual, rate = (sum(back.values()) - back[p]) / rest, back[p] / sold[p]
            if rate > Fraction(str(params["often"])) * usual and _at_least(int(back[p]), round(sold[p]), usual) < 0.001 / len(sold):
                often[p] = {"sold": sold[p], "returned": back[p], "rate": rate, "usual_rate": usual, "cost_of_returns": parts[p]["the returns"], "cost_a_year": parts[p]["the returns"] * year}
    checks.append(_check("returned", _held("product", solution["returned"], often), f"the return rate of {len(sold)} products held against chance"))
    wrong = _held("customer", solution["customers"], {c: {"revenue": came[k, c][0], "loss": -x, "loss_a_year": -x * year} for (k, c), x in profit.items() if k == "customer" and c and x < 0 and -x >= least})
    checks.append(_check("customers", wrong, f"{sum(k == 'customer' and bool(c) for k, c in profit)} customers added up again"))
    return checks
