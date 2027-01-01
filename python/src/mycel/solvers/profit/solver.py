from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import Decimal
from math import exp, lgamma, log
from typing import Any

from pydantic import Field

from mycel.core import Candidate, Check, Finding, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from .check import check

MAX_ROWS = 1_000_000
ZERO = Decimal(0)


class Params(Strict):
    least_loss: float = Field(1, ge=0, description="A smaller loss than this is not reported")
    often: float = Field(2, ge=1, le=20, description="How many times the usual share has to come back before a product is reported")


def count(raw: str) -> Decimal:
    value = tables.decimal(raw)
    if value <= 0:
        raise ValueError("has to be more than 0. Put returned units in the file of returns")
    return value


def cost(raw: str) -> Decimal:
    value = tables.decimal(raw)
    if value < 0:
        raise ValueError("cannot be negative")
    return value


def chance(hits: int, tries: int, rate: float) -> float:
    """How likely at least so many hits are when each has this rate."""
    if hits <= 0 or rate >= 1:
        return 1.0
    if rate <= 0:
        return 0.0
    return min(1.0, sum(exp(lgamma(tries + 1) - lgamma(k + 1) - lgamma(tries - k + 1) + k * log(rate) + (tries - k) * log(1 - rate)) for k in range(hits, tries + 1)))


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.params, files, text, date = params, problem.datasets, tables.text, tables.date
        self.sales = tables.read(files["sales"], {"date": date, "product": text, "quantity": count, "price": cost}, {"discount": cost, "customer": text})
        self.costs = {}
        ask = []
        for r in tables.read(files["costs"], {"product": text, "unit_cost": cost}, {"handling": cost, "return_cost": cost}):
            if r["product"] in self.costs:
                ask.append(f"costs line {r.line}: {r['product']} is there twice. Which cost is right?")
            self.costs[r["product"]] = (r["unit_cost"], r["handling"] or ZERO, r["return_cost"] or ZERO)
        self.returns = tables.read(files["returns"], {"date": date, "product": text, "quantity": count, "refund": cost}, {"resold": cost, "customer": text}) if "returns" in files else []
        if (n := len(self.sales) + len(self.returns)) > MAX_ROWS:
            raise TooLarge(f"There are {n:,} rows, and this solver takes {MAX_ROWS:,}.")
        sold: dict[str, Decimal] = defaultdict(Decimal)
        for r in self.sales:
            sold[r["product"]] += r["quantity"]
            if (r["discount"] or ZERO) > r["quantity"] * r["price"]:
                ask.append(f"sales line {r.line}: the discount is larger than the price of the line. Is it a percentage? It has to be an amount.")
        if missing := sorted(set(sold) - set(self.costs)):
            ask.append(f"costs has no row for {', '.join(missing[:5])}{f' and {len(missing) - 5} more' if len(missing) > 5 else ''}.")
        back: dict[str, Decimal] = defaultdict(Decimal)
        for r in self.returns:
            back[r["product"]] += r["quantity"]
            if (r["resold"] or ZERO) > r["quantity"]:
                ask.append(f"returns line {r.line}: more units were resold than came back.")
        ask += [f"{p} came back {back[p]:g} times and was sold {sold[p]:g} times. Do both files cover the same months?" for p in sorted(back) if back[p] > sold[p]]
        if ask:
            raise NeedsInput(ask[:5])
        self.days = max((max(r["date"] for r in self.sales) - min(r["date"] for r in self.sales)).days + 1, 1)


class Sum:
    """What the rows of one product or customer come to, part by part."""

    def __init__(self) -> None:
        self.sold = self.back = self.listed = self.discount = self.refund = self.goods = self.handling = self.returning = ZERO

    @property
    def revenue(self) -> Decimal:
        return self.listed - self.discount - self.refund

    @property
    def cost(self) -> Decimal:
        return self.goods + self.handling + self.returning

    @property
    def profit(self) -> Decimal:
        return self.revenue - self.cost


class ProfitFinder(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _candidate(self, data: Data, name: str, whole: bool) -> Candidate:
        sums: dict[str, Sum] = defaultdict(Sum)
        people: dict[str, Sum] = defaultdict(Sum)
        below: dict[str, list[Any]] = defaultdict(lambda: [0, ZERO])
        for r in data.sales:
            unit, handling, _ = data.costs[r["product"]]
            n, off = r["quantity"], (r["discount"] or ZERO) if whole else ZERO
            for s in (sums[r["product"]], people[r["customer"]] if r["customer"] else Sum()):
                s.sold += n
                s.listed += n * r["price"]
                s.discount += off
                s.goods += n * unit
                s.handling += n * handling if whole else ZERO
            left = n * (r["price"] - unit - handling) - off
            if whole and left < 0:
                below[r["product"]][0] += 1
                below[r["product"]][1] -= left
        for r in data.returns if whole else []:
            unit, _, extra = data.costs[r["product"]]
            for s in (sums[r["product"]], people[r["customer"]] if r["customer"] else Sum()):
                s.back += r["quantity"]
                s.refund += r["refund"]
                s.goods -= (r["resold"] or ZERO) * unit
                s.returning += r["quantity"] * extra
        year = Decimal(365) / data.days
        least = Decimal(str(data.params.least_loss))
        money = lambda x: round(float(x), 2)  # noqa: E731
        products = [{"product": p, "sold": float(s.sold), "returned": float(s.back), "revenue": money(s.revenue), "cost": money(s.cost), "profit": money(s.profit), "kept": round(float(s.profit / s.revenue), 4) if s.revenue > 0 else None} for p, s in sums.items()]
        products.sort(key=lambda r: (r["profit"], r["product"]))
        losses = []
        for p, s in sums.items():
            if s.profit < 0 and -s.profit >= least:
                lost_to_returns = s.refund + s.returning - (s.sold * data.costs[p][0] - s.goods)
                # The first part that turns the loss around when it is taken away, the largest one first.
                parts = sorted(((s.discount, "the discounts"), (lost_to_returns, "the returns"), (s.handling, "the cost of sending it")), key=lambda x: -x[0])
                if s.listed <= s.goods + sum(r["resold"] or ZERO for r in data.returns if r["product"] == p) * data.costs[p][0]:
                    why = "the price"
                else:
                    why = next((w for a, w in parts if a > 0 and s.profit + a >= 0), "several costs together")
                losses.append({"product": p, "revenue": money(s.revenue), "loss": money(-s.profit), "loss_a_year": money(-s.profit * year), "because": why})
        losses.sort(key=lambda r: (-r["loss"], r["product"]))
        for n, r in enumerate(losses):
            r["rank"] = n + 1
        cheap = [{"product": p, "lines": n, "lost": money(lost), "lost_a_year": money(lost * year)} for p, (n, lost) in below.items() if sums[p].profit >= 0 and lost >= least]
        returned = []
        for p, s in sums.items():
            others = sum((x.sold for q, x in sums.items() if q != p), ZERO)
            if s.back > 0 and others:
                usual, rate = float(sum((x.back for q, x in sums.items() if q != p), ZERO) / others), float(s.back / s.sold)
                # One chance in a thousand, shared among all the products that are looked at.
                if rate > data.params.often * usual and chance(int(s.back), round(s.sold), usual) < 0.001 / len(sums):
                    price = s.refund + s.returning - (s.sold * data.costs[p][0] - s.goods)
                    returned.append({"product": p, "sold": float(s.sold), "returned": float(s.back), "rate": round(rate, 4), "usual_rate": round(usual, 4), "cost_of_returns": money(price), "cost_a_year": money(price * year)})
        customers = [{"customer": c, "revenue": money(s.revenue), "loss": money(-s.profit), "loss_a_year": money(-s.profit * year)} for c, s in people.items() if s.profit < 0 and -s.profit >= least]
        cheap.sort(key=lambda r: (-r["lost"], r["product"]))
        returned.sort(key=lambda r: (-r["cost_of_returns"], r["product"]))
        customers.sort(key=lambda r: (-r["loss"], r["customer"]))
        profit, revenue = sum((s.profit for s in sums.values()), ZERO), sum((s.revenue for s in sums.values()), ZERO)
        metrics = {
            "profit": money(profit), "revenue": money(revenue), "kept": round(float(profit / revenue), 4) if revenue > 0 else 0.0, "losing_products": len(losses), "lost": round(sum(r["loss"] for r in losses), 2),
            "below_cost": len(cheap), "comes_back_often": len(returned), "losing_customers": len(customers),
        }
        return Candidate(name=name, solution={"days": data.days, "products": products, "losses": losses, "below_cost": cheap, "returned": returned, "customers": customers}, metrics=metrics)

    def baseline(self, data: Data) -> Candidate:
        return self._candidate(data, "list price less unit cost", False)

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        return [] if attempt else [self._candidate(data, "what was left of every line", True)]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, m, out = best.solution, best.metrics, []
        for r in s["losses"][:4]:
            out.append(Finding(status="verified", text=f"{r['product']} brought {r['revenue']:,.2f} and lost {r['loss']:,.2f}. Without {r['because']} it would not have." if r["because"] not in ("the price", "several costs together") else f"{r['product']} brought {r['revenue']:,.2f} and lost {r['loss']:,.2f}, because of {r['because']}."))
        for r in s["below_cost"][:2]:
            out.append(Finding(status="verified", text=f"{r['product']} makes a profit, and {r['lines']} lines of it were sold below cost. That lost {r['lost']:,.2f}."))
        for r in s["returned"][:2]:
            out.append(Finding(status="verified", text=f"{r['rate']:.0%} of {r['product']} came back, and {r['usual_rate']:.0%} of everything else. Those returns cost {r['cost_of_returns']:,.2f}."))
        for r in s["customers"][:2]:
            out.append(Finding(status="verified", text=f"{r['customer']} cost {r['loss']:,.2f} more than they brought."))
        out.append(Finding(status="uncertain", text="This is before rent, wages and advertising, and a product that loses money may still bring customers."))
        return f"{m['losing_products']} of {len(s['products'])} products lost {m['lost']:,.2f} in {data.days} days. All of them together left {m['profit']:,.2f}, which is {m['kept']:.0%} of the revenue.", out
