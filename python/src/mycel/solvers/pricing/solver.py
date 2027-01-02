from __future__ import annotations

import math
from typing import Any

import numpy as np
from pydantic import Field

from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from . import model
from .check import check

MAX_ITEMS, MAX_ROWS, PRICES, RECENT = 2000, 300_000, 400, 8
WHY = {"hardly varied": "their price hardly ever changed", "too short": f"they have fewer than {model.LEAST} periods with sales", "unclear": "their sales do not follow the price clearly enough"}


class Params(Strict):
    price_step: float = Field(0.05, gt=0, description="Prices are whole multiples of this")
    periods: int = Field(4, ge=1, le=104, description="For how many periods the prices will hold. A period is what one row of the history covers, and the stock has to last that long")
    sure: float = Field(0.95, ge=0.8, le=0.99, description="How sure to be that a price has an effect before using it")


def above_zero(raw: str) -> float:
    if (value := tables.number(raw)) <= 0:
        raise ValueError(f"{raw!r} is not above 0")
    return value


def label(item: str, group: str) -> str:
    return f"{item}, {group}" if group else item


class Item:
    def __init__(self, row: tables.Row, sales: list[tables.Row]):
        sales.sort(key=lambda r: r["date"])
        self.name, self.cost, self.stock = row["item"], row["cost"], row["stock"]
        self.least, self.most = row["min_price"] or 0.0, row["max_price"] or math.inf
        self.day = np.array([r["date"].toordinal() for r in sales], float)
        self.price, self.units = np.array([r["price"] for r in sales]), np.array([r["units"] for r in sales])
        self.now = float(self.price[-1])


class Data:
    def __init__(self, problem: Problem, params: Params):
        self.params = params
        limits = {c.name: c for c in problem.limits()}
        ask = [f"{n} takes {op}, not {limits[n].op}." for n, op in (("margin", ">="), ("change", "<="), ("changes", "<=")) if n in limits and limits[n].op != op]
        ask += ["margin is a share of the price, so it is below 1 (or 100%)."] if "margin" in limits and limits["margin"].value >= 1 else []
        ask += [f"{n} cannot be below 0." for n in ("change", "changes") if n in limits and limits[n].value < 0]
        self.margin = limits["margin"].value if "margin" in limits else 0.0
        self.change = limits["change"].value if "change" in limits else math.inf
        self.changes = int(limits["changes"].value) if "changes" in limits else MAX_ITEMS
        rows = tables.read(problem.datasets["history"], {"date": tables.date, "item": tables.text, "price": above_zero, "units": tables.positive}, {"group": tables.text})
        items = tables.read(problem.datasets["items"], {"item": tables.text, "cost": tables.positive}, {"stock": tables.positive, "min_price": tables.positive, "max_price": above_zero})
        if len(items) > MAX_ITEMS or len(rows) > MAX_ROWS:
            raise TooLarge(f"There are {len(items):,} items and {len(rows):,} rows of history, and this solver takes {MAX_ITEMS:,} and {MAX_ROWS:,}. Split them over several runs.")
        known = {r["item"] for r in items}
        ask += [f"{n} has sales and no cost. Add it to items." for n in dict.fromkeys(r["item"] for r in rows) if n not in known]
        if any(r["group"] for r in rows):
            # Each group of customers pays a price of its own, so each item is priced once per group.
            ask += [f"history line {r.line}: which group of customers is this?" for r in rows if not r["group"]]
            ask += ["Stock is shared between groups of customers, and this solver cannot divide it. Leave out the column stock, or the column group."] if any(r["stock"] is not None for r in items) else []
            if ask:
                raise NeedsInput(ask[:5])
            groups = {n: sorted({r["group"] for r in rows if r["item"] == n}) for n in known}
            rows = [tables.Row(r.line, {**r.values, "item": label(r["item"], r["group"])}, r.raw) for r in rows]
            items = [tables.Row(r.line, {**r.values, "item": label(r["item"], g)}, r.raw) for r in items for g in groups[r["item"]] or [""]]
            if len(items) > MAX_ITEMS:
                raise TooLarge(f"Items and groups make {len(items):,} prices, and this solver takes {MAX_ITEMS:,}.")
        sales: dict[str, list[tables.Row]] = {}
        seen: dict[tuple, int] = {}
        for r in rows:
            if (key := (r["item"], r["date"])) in seen:
                ask.append(f"Lines {seen[key]} and {r.line} of the history are both about {r['item']} on {r['date']}. Give one row per item and period, with the average price.")
            seen[key] = r.line
            sales.setdefault(r["item"], []).append(r)
        names = [r["item"] for r in items]
        ask += [f"{n} is twice in items." for n in dict.fromkeys(names) if names.count(n) > 1]
        ask += [f"{n} is in items and has no history. Take it out, or add its sales." for n in names if n not in sales]
        if ask:
            raise NeedsInput(ask[:5])
        self.items = [Item(r, sales[r["item"]]) for r in items]
        self.effects = [model.effect(i.day, i.price, i.units, params.sure) for i in self.items]
        self.allowed, reasons = [], []
        for i in self.items:
            low, high = max(i.now * (1 - self.change), i.cost / (1 - self.margin), i.least), min(i.now * (1 + self.change), i.most)
            self.allowed.append(self._prices(i, low, high))
            if not self.allowed[-1]:
                need = math.ceil(max(i.cost / (1 - self.margin), i.least, params.price_step) / params.price_step - 1e-9) * params.price_step
                if need > i.most or need < i.now:
                    reasons.append(f"{i.name}: no multiple of {params.price_step:g} lies between {low:,.2f} and {high:,.2f}.")
                else:
                    reasons.append(f"{i.name} costs {i.cost:,.2f} and sells at {i.now:,.2f}. It would have to go to {need:,.2f}, so change would have to be at least {math.ceil(1000 * (need / i.now - 1)) / 10:g}%.")
        moved = [i.name for i, a in zip(self.items, self.allowed) if a and i.now not in a]
        if len(moved) > self.changes:
            reasons.append(f"{len(moved)} items have to change their price to meet the other limits, so changes would have to be at least {len(moved)}.")
        if reasons:
            raise Infeasible(reasons[:5], [Check(name="infeasible", kind="constraint", passed=True, detail="read from the costs, prices and limits")])

    def _prices(self, i: Item, low: float, high: float) -> list[float]:
        """Today's price and the multiples of the step within the limits, at most about 400 of them."""
        step = self.params.price_step
        first, last = math.ceil(low / step - 1e-9), math.floor(min(high, max(i.price.max(), low + step, i.now)) / step + 1e-9)
        found = {round(k * step, 6) for k in range(max(1, first), last + 1, max(1, (last - first) // PRICES + 1))}
        return sorted(found | ({i.now} if low - 1e-9 <= i.now <= high + 1e-9 else set()))


class PricingOptimizer(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        return Data(problem, params)

    def _sold(self, data: Data, k: int, price: float, value: float) -> float:
        i = data.items[k]
        units = model.level(i.price, i.units, i.now, value, RECENT) * (price / i.now) ** value * data.params.periods
        return min(units, i.stock) if i.stock is not None else units

    def _profit(self, data: Data, k: int, price: float, value: float) -> float:
        return (price - data.items[k].cost) * self._sold(data, k, price, value)

    def _candidate(self, data: Data, name: str, prices: list[float]) -> Candidate:
        rows, learned = [], []
        for k, (i, e, p) in enumerate(zip(data.items, data.effects, prices)):
            known = e.state == "known"
            gain = lambda v: self._profit(data, k, p, v) - self._profit(data, k, i.now, v)  # noqa: B023, E731
            value = e.value if known else 0.0
            # What a price that has to move does to sales nobody knows, so its profit is left as it is.
            at = p if known else i.now
            rows.append({
                "item": i.name, "price_now": i.now, "price": p, "units": round(self._sold(data, k, at, value), 4) if at == p else None, "profit": round(self._profit(data, k, at, value), 4), "profit_now": round(self._profit(data, k, i.now, value), 4),
                "gain_low": round(min(gain(e.low), gain(e.high)), 4) if known else None, "gain_high": round(max(gain(e.low), gain(e.high)), 4) if known else None,
            })
            told = known or e.state == "unclear" and e.low < e.high
            learned.append({
                "item": i.name, "effect": e.state, "elasticity": round(e.value, 4) if told else None, "low": round(e.low, 4) if told else None, "high": round(e.high, 4) if told else None,
                "lowest_price": float(i.price.min()), "highest_price": float(i.price.max()), "periods": len(i.day), "periods_to_test": None if known or e.state == "too short" else math.ceil((e.noise / 0.05) ** 2),
            })
        total, now = sum(r["profit"] for r in rows), sum(r["profit_now"] for r in rows)
        metrics = {
            "profit": round(total, 2), "profit_now": round(now, 2), "worst_case_gain": round(sum(r["gain_low"] or 0.0 for r in rows), 2),
            "prices_changed": sum(r["price"] != r["price_now"] for r in rows), "effects_known": sum(r["effect"] == "known" for r in learned),
        }
        return Candidate(name=name, solution={"prices": rows, "effects": learned, "test": self._test(data), "totals": metrics}, metrics=metrics, score=-total)

    def _test(self, data: Data) -> dict[str, Any]:
        """Learns from the first three quarters of each history and foretells the sales of the last one from its prices."""
        out = {"figures": 0, "sold": 0.0, "with_price": 0.0, "without_price": 0.0}
        for i in data.items:
            cut = len(i.day) * 3 // 4
            e = model.effect(i.day[:cut], i.price[:cut], i.units[:cut], data.params.sure)
            if e.state == "known":
                p, u, later = i.price[:cut], i.units[:cut], i.units[cut:]
                out["figures"] += len(later)
                out["sold"] += float(later.sum())
                out["with_price"] += float(np.abs(later - np.array([model.level(p, u, x, e.value, RECENT) for x in i.price[cut:]])).sum())
                out["without_price"] += float(np.abs(later - u[-RECENT:].mean()).sum())
        return {k: round(v, 4) for k, v in out.items()}

    def _still(self, data: Data) -> list[float]:
        return [min(a, key=lambda p: (abs(p - i.now), p)) for i, a in zip(data.items, data.allowed)]

    def baseline(self, data: Data) -> Candidate:
        return self._candidate(data, "today's prices", self._still(data))

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        prices, gains = self._still(data), []
        for k, (i, e) in enumerate(zip(data.items, data.effects)):
            if e.state != "known":
                continue
            # Only prices between the lowest and the highest one that customers have seen.
            tried = [p for p in data.allowed[k] if i.price.min() - 1e-9 <= p <= i.price.max() + 1e-9] or [prices[k]]
            best = min(tried, key=lambda p: (-round(self._profit(data, k, p, e.value), 6), abs(p - i.now)))
            # An item that has to move anyway uses up none of the changes left.
            gains.append((self._profit(data, k, best, e.value) - self._profit(data, k, prices[k], e.value), k, best, prices[k] != i.now))
        left = data.changes - sum(p != i.now for p, i in zip(prices, data.items))
        for gain, k, best, moved in sorted(gains, key=lambda g: (-g[0], g[1])):
            if gain > 1e-6 and (moved or left > 0):
                prices[k] = best
                left -= not moved
        found = self._candidate(data, "most profit", prices)
        found.solution["most_profit"] = found.metrics["profit"]
        return [found]

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.model_dump(), solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, s, findings, n = best.metrics, best.solution, [], data.params.periods
        effects = {r["item"]: r for r in s["effects"]}
        moved = sorted((r for r in s["prices"] if r["price"] != r["price_now"]), key=lambda r: r["profit_now"] - r["profit"])
        for r in moved[:6]:
            e = effects[r["item"]]
            if e["effect"] != "known":
                findings.append(Finding(status="uncertain", text=f"{r['item']}: {r['price_now']:,.2f} to {r['price']:,.2f}, only to meet the limits. What this does to its sales is not known, and its profit is counted as unchanged."))
                continue
            findings.append(Finding(
                status="estimate" if r["gain_low"] > 0 else "uncertain",
                text=f"{r['item']}: {r['price_now']:,.2f} to {r['price']:,.2f}. Raising the price by 1% changes sales by {e['elasticity']:.1f}% ({e['low']:.1f} to {e['high']:.1f}). Profit over {n} periods changes by {r['profit'] - r['profit_now']:+,.0f} ({r['gain_low']:+,.0f} to {r['gain_high']:+,.0f})." + ("" if r["gain_low"] > 0 else " It may lose money, so watch it."),
            ))
        for state, why in WHY.items():
            if names := [r["item"] for r in s["effects"] if r["effect"] == state]:
                wait = [effects[x]["periods_to_test"] for x in names if effects[x]["periods_to_test"]]
                findings.append(Finding(status="uncertain", text=f"No effect of the price is claimed for {', '.join(names[:5])}{f' and {len(names) - 5} more' if len(names) > 5 else ''}, because {why}." + (f" Moving the price up and down by 10% for about {min(wait)}{f' to {max(wait)}' if max(wait) > min(wait) else ''} periods would tell." if wait else "")))
        t = s["test"]
        if t["sold"]:
            better = t["with_price"] < t["without_price"]
            findings.append(Finding(status="verified" if better else "uncertain", text=f"Learned from the first three quarters of the history, the effects foretold the last quarter with an error of {t['with_price'] / t['sold']:.1%}. Ignoring the price, it is {t['without_price'] / t['sold']:.1%}." + ("" if better else " So the effects did not hold up there.")))
        if edge := [r["item"] for r in moved if effects[r["item"]]["effect"] == "known" and r["price"] in (effects[r["item"]]["lowest_price"], effects[r["item"]]["highest_price"])]:
            findings.append(Finding(status="uncertain", text=f"{', '.join(edge[:5])}: at the edge of the prices tried so far. A price beyond it may earn more, and nothing in the history can tell."))
        if beyond := [r["item"] for r in moved if not effects[r["item"]]["lowest_price"] - 1e-9 <= r["price"] <= effects[r["item"]]["highest_price"] + 1e-9]:
            findings.append(Finding(status="uncertain", text=f"{', '.join(beyond[:5])}: the limits demand a price that was never tried, so its sales there are a guess."))
        findings.append(Finding(status="assumption", text="Sales went up or down because of the price, a steady trend and the time of year. Promotions, or a competitor's move at the same time, would be taken for the effect of the price."))
        findings.append(Finding(status="assumption", text="Each item sells by itself. If a cheaper item draws buyers from another one, the gain is smaller."))
        if not m["effects_known"]:
            return f"The history does not show what prices do to sales for any of the {len(s['prices'])} items, so no price is recommended." + (f" {len(moved)} change only to meet the limits." if moved else ""), findings
        if not moved:
            return f"Keep today's prices. No change within the limits is expected to earn more than {m['profit_now']:,.0f} over {n} periods.", findings
        return f"Change {len(moved)} of {len(s['prices'])} prices. Expected profit over {n} periods is {m['profit']:,.0f}, against {m['profit_now']:,.0f} at today's prices.", findings
