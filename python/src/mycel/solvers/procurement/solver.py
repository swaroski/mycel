from __future__ import annotations

import math
from typing import Any

from mycel import compute
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import tables

from .check import check
from .model import Offer, cheapest, model_of

MAX_OFFERS, SHORT = 5000, 300
NAME = "cheapest offer for each item"
KNOWN = {"share": "<=", "item_share": "<=", "suppliers": "<=", "budget": "<=", "surplus": "<=", "reliability": ">="}
# The value at which each limit no longer limits anything. Those of suppliers and budget are found by solving.
LOOSE = {"share": 1.0, "item_share": 1.0, "surplus": 100.0, "reliability": 0.0}


def share(raw: str) -> float:
    value = tables.number(raw.rstrip("% ")) / (100 if raw.endswith("%") else 1)
    if not 0 <= value <= 1:
        raise ValueError(f"{raw!r} is not a share from 0 to 1, or a percentage")
    return value


class Data:
    def __init__(self, problem: Problem):
        limits = problem.limits()
        ask = [f"{c.name} takes {KNOWN[c.name]}, not {c.op}." for c in limits if c.op != KNOWN[c.name]] + [f"{c.name} cannot be below 0." for c in limits if c.value < 0]
        self.limits = {c.name: c.value for c in limits}
        needs = tables.read(problem.datasets["needs"], {"item": tables.text, "quantity": tables.whole}, {"within_days": tables.whole})
        self.need = {r["item"]: r["quantity"] for r in needs if r["quantity"] > 0}
        ask += [f"Line {r.line} of needs: the quantity of {r['item']} is negative." for r in needs if r["quantity"] < 0]
        if len({r["item"] for r in needs}) < len(needs):
            ask.append("Every item may be in needs only once. Add its quantities up.")
        self.within = {r["item"]: r["within_days"] for r in needs}
        offers = tables.read(problem.datasets["offers"], {"supplier": tables.text, "item": tables.text, "price": tables.positive}, {k: tables.whole for k in ("from_quantity", "min_order", "capacity", "lead_days")})
        if len(offers) > MAX_OFFERS:
            raise TooLarge(f"There are {len(offers):,} prices, and this solver takes {MAX_OFFERS:,}. Leave out offers that cannot win, or split the items over several runs.")
        about = tables.read(problem.datasets["suppliers"], {"supplier": tables.text}, {"reliability": share, "order_cost": tables.positive, "min_value": tables.positive}) if "suppliers" in problem.datasets else []
        self.about = {r["supplier"]: r for r in about}
        if len(self.about) < len(about):
            ask.append("Every supplier may be in suppliers only once.")
        priced: dict[tuple[str, str], list[tables.Row]] = {}
        for r in offers:
            if any((r[k] or 0) < 0 for k in ("from_quantity", "min_order", "capacity", "lead_days")):
                ask.append(f"Line {r.line} of offers has a number below 0.")
            priced.setdefault((r["supplier"], r["item"]), []).append(r)
        if about and (strange := sorted({s for s, _ in priced} - self.about.keys())):
            ask.append(f"{', '.join(strange[:5])} made offers and is not in suppliers. Add a row for each.")
        if "reliability" in self.limits and (blank := sorted({s for s, _ in priced if s not in self.about or self.about[s]["reliability"] is None})):
            ask.append(f"A limit on reliability needs the reliability of every supplier. It is missing for {', '.join(blank[:5])}.")
        self.offers: list[Offer] = []
        self.late: dict[str, list[str]] = {}
        for (supplier, item), rows in priced.items():
            if item not in self.need:
                continue
            rows.sort(key=lambda r: r["from_quantity"] or 0)
            starts = [r["from_quantity"] or 0 for r in rows]
            if len(set(starts)) < len(starts):
                ask.append(f"{supplier} has two prices for {item} from the same quantity (line {rows[1].line} of offers).")
            first = {k: next((r[k] for r in rows if r[k] is not None), None) for k in ("min_order", "capacity", "lead_days")}
            if any(r[k] not in (None, first[k]) for r in rows for k in first):
                ask.append(f"The prices of {supplier} for {item} differ in min_order, capacity or lead_days (line {rows[0].line} of offers). They have to be the same in each.")
            if self.within[item] is not None and (first["lead_days"] or 0) > self.within[item]:
                self.late.setdefault(item, []).append(f"{supplier} needs {first['lead_days']} days")
                continue
            for r, start, end in zip(rows, starts, [*starts[1:], math.inf]):
                least = max(start, first["min_order"] or 0, 1)
                # Nobody orders more than is needed, unless it takes that to reach a price or the least order.
                most = min(end - 1, math.inf if first["capacity"] is None else first["capacity"], max(least, self.need[item]))
                if least <= most:
                    self.offers.append(Offer(supplier, item, r["price"], int(least), int(most), first["lead_days"]))
        if not self.need:
            ask.append("Nothing is needed. Give a quantity above 0 for at least one item.")
        if ask:
            raise NeedsInput(ask[:6])
        self.names = sorted({o.supplier for o in self.offers})
        self.without: dict[str, float | None] = {}
        self.price_of: dict[str, float] = {}

    def of(self, supplier: str, key: str) -> float:
        row = self.about.get(supplier)
        return (row[key] if row else None) or 0.0


class ProcurementOptimizer(Solver):
    Params = Strict

    def prepare(self, problem: Problem, params: Strict) -> Data:
        compute.require("highs")
        return Data(problem)

    def _candidate(self, data: Data, name: str, bought: dict[tuple[str, str], int]) -> Candidate:
        orders = []
        for (supplier, item), n in sorted(bought.items()):
            o = next(o for o in data.offers if (o.supplier, o.item) == (supplier, item) and o.least <= n <= o.most)
            orders.append({"supplier": supplier, "item": item, "quantity": n, "price": o.price, "cost": round(n * o.price, 4), "lead_days": o.days})
        goods = sum(r["cost"] for r in orders)
        suppliers, items = [], []
        for s in sorted({r["supplier"] for r in orders}):
            spent = sum(r["cost"] for r in orders if r["supplier"] == s)
            suppliers.append({"supplier": s, "spend": round(spent, 4), "share": round(spent / goods, 6) if goods else 0.0, "order_cost": data.of(s, "order_cost"), "items": sum(r["supplier"] == s for r in orders)})
        for item, n in data.need.items():
            mine = [r for r in orders if r["item"] == item]
            total = sum(r["quantity"] for r in mine)
            items.append({"item": item, "needed": n, "bought": total, "average_price": round(sum(r["cost"] for r in mine) / total, 6) if total else None, "suppliers": len(mine)})
        rated = goods and all(s["supplier"] in data.about and data.about[s["supplier"]]["reliability"] is not None for s in suppliers)
        metrics = {
            "cost": round(goods + sum(s["order_cost"] for s in suppliers), 2), "goods": round(goods, 2), "suppliers_used": len(suppliers), "largest_share": round(max((s["share"] for s in suppliers), default=0.0), 4),
            "reliability": round(sum(data.of(s["supplier"], "reliability") * s["spend"] for s in suppliers) / goods, 4) if rated else None, "surplus_units": sum(i["bought"] - i["needed"] for i in items),
        }
        return Candidate(name=name, solution={"orders": orders, "suppliers": suppliers, "items": items, "totals": metrics}, metrics=metrics, score=metrics["cost"])

    def baseline(self, data: Data) -> Candidate:
        """Item by item from whoever is cheapest for that quantity, and the rest from the next one. Then it moves orders to
        other suppliers, the cheapest move first, until the limits on share and reliability hold. By hand that is only done for a short list."""
        bought: dict[tuple[str, str], int] = {}
        for item, left in data.need.items():
            while left > 0:
                rest = [(o.price * max(o.least, min(left, o.most)) / min(left, o.most), o.supplier, max(o.least, min(left, o.most))) for o in data.offers if o.item == item and (o.supplier, item) not in bought]
                if not rest:
                    break
                _, supplier, n = min(rest)
                bought[supplier, item] = n
                left -= n
        plan = self._candidate(data, NAME, bought)
        for _ in range(len(data.need) if len(data.offers) <= SHORT else 0):
            if not (now := self._over(data, plan)):
                break
            moves = []
            for (supplier, item), n in bought.items():
                for o in data.offers:
                    if o.item == item and (o.supplier, item) not in bought and o.most >= n:
                        moved = {k: v for k, v in bought.items() if k != (supplier, item)} | {(o.supplier, item): max(n, o.least)}
                        other = self._candidate(data, NAME, moved)
                        if self._over(data, other) < now - 1e-9:
                            moves.append((other.score, len(moves), moved, other))
            if not moves:
                break
            *_, bought, plan = min(moves)
        return plan

    def _over(self, data: Data, plan: Candidate) -> float:
        """How far a purchase breaks the limits on share and reliability."""
        m, limits = plan.metrics, data.limits
        return max(0.0, m["largest_share"] - limits.get("share", 1)) + max(0.0, limits.get("reliability", 0) - (m["reliability"] or 0))

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        if attempt:
            return []
        self._short(data)
        small = len(data.offers) <= SHORT
        status, bought, bound = cheapest(data, data.limits, seconds * 0.6, small)
        if status == "infeasible":
            self._explain(data, seconds * 0.4)
        if not bought:
            return []
        best = self._candidate(data, "least cost for the whole list", bought)
        # The cost is rounded to cents, and the bound is not.
        gap = max(0.0, best.metrics["cost"] - 0.005 - bound) / max(best.metrics["cost"], 0.01)
        best.time_limited, proven = status != "optimal", gap < 1e-6
        best.solution["totals"]["proven_optimal"] = proven
        best.metrics |= {"proven_optimal": proven, "gap": round(gap, 6)}
        # What each limit costs, and what it would take to do without each supplier.
        used, each = [s["supplier"] for s in best.solution["suppliers"]], seconds * 0.4 / (len(data.limits) + 10)
        for limit in data.limits:
            m, money, _ = model_of(data, {k: v for k, v in data.limits.items() if k != limit})
            less = m.solve("highs", each, gap=1e-4)
            if less.status == "optimal":
                data.price_of[limit] = best.metrics["cost"] - less.objective * money
        for s in used[:10]:
            m, money, _ = model_of(replace_offers(data, s), data.limits)
            less = m.solve("highs", each, gap=1e-4)
            if less.status in ("optimal", "infeasible"):
                data.without[s] = less.objective and less.objective * money
        return [best]

    def _short(self, data: Data) -> None:
        reasons = []
        for item, n in data.need.items():
            most: dict[str, int] = {}
            for o in data.offers:
                if o.item == item:
                    most[o.supplier] = max(most.get(o.supplier, 0), o.most)
            if sum(most.values()) < n:
                late = f" Too late for the {data.within[item]} days allowed: {', '.join(data.late[item][:4])}." if item in data.late else ""
                reasons.append((f"{n:,} of {item} are needed, and all suppliers together offer {sum(most.values()):,}." if most else f"Nobody offers {item}" + (" in time." if late else ".")) + late)
        if reasons:
            raise Infeasible(reasons[:5], [Check(name="infeasible", kind="constraint", passed=True, detail="read from the offers")])

    def _explain(self, data: Data, seconds: float) -> None:
        limits, reasons, each = data.limits, [], seconds / 40
        possible = lambda changed: model_of(data, changed)[0].solve("highs", each, gap=1.0).status in ("optimal", "feasible")  # noqa: E731
        for name, value in limits.items():
            rest = {k: v for k, v in limits.items() if k != name}
            if not possible(rest):
                continue
            if name in ("suppliers", "budget"):
                m, money, _ = model_of(data, rest, fewest=name == "suppliers")
                least = m.solve("highs", each)
                if least.status == "optimal":
                    reasons.append(f"{name} would have to be at least {math.ceil(least.objective * (1 if name == 'suppliers' else money) - 1e-6):,}, and the limit is {value:,.0f}.")
                continue
            good, bad = round(LOOSE[name] * 100), value * 100
            while abs(good - bad) > 1:
                middle = math.floor((good + bad) / 2) if good > bad else math.ceil((good + bad) / 2)
                if middle in (good, bad):
                    break
                good, bad = (middle, bad) if possible({**rest, name: middle / 100}) else (good, middle)
            reasons.append(f"{name} would have to be {good}% or {'less' if name == 'reliability' else 'more'}, and the limit is {value:.4g}.".replace(f"{value:.4g}.", f"{100 * value:.4g}%."))
        other = compute.second("highs", ("scip", "z3"))
        passed, detail = compute.confirm(model_of(data, limits)[0], other, seconds / 4) if other else (None, "HiGHS proved it, and no second engine is installed")
        text = [f"With the other limits as they are, {r}" for r in reasons] or ["No single limit is to blame. Loosen two or more, or look at the least order values."]
        raise Infeasible(["No split of the orders meets every limit.", *text], [Check(name="infeasible", kind="cross_solver", passed=passed, detail=detail)])

    def check(self, problem: Problem, params: Strict, solution: dict[str, Any]) -> list[Check]:
        return check(problem, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, b, s, findings = best.metrics, baseline.metrics, best.solution, []
        broken = self._over(data, baseline) > 1e-6
        findings.append(Finding(status="verified", text=f"Taking the cheapest offer for each item{' and moving orders to keep the limits' if len(data.offers) <= SHORT else ''} costs {b['cost']:,.2f}" + (", and breaks the limits." if broken else f". This is {b['cost'] - m['cost']:,.2f} less.")))
        findings.append(Finding(status="estimate", text="The optimizer proved that no cheaper split meets the limits." if m["proven_optimal"] else f"No split within the limits can cost more than {m['gap']:.3%} less, going by the bound of the optimizer."))
        for limit, cost in sorted(data.price_of.items(), key=lambda p: -p[1]):
            if cost > max(0.005, 2e-4 * m["cost"]):
                findings.append(Finding(status="estimate", text=f"The limit on {limit.replace('_', ' ')} costs {cost:,.2f}. Without it, the same list could be bought for that much less."))
        gone = [s_ for s_, cost in data.without.items() if cost is None]
        if gone:
            findings.append(Finding(status="estimate", text=f"Without {' or '.join(gone[:4])}, the list cannot be bought within the limits. Look for another source."))
        if dear := sorted(((c - m["cost"], s_) for s_, c in data.without.items() if c is not None), reverse=True):
            findings.append(Finding(status="estimate", text="If a supplier drops out before the order, the list costs more: " + ", ".join(f"{max(0.0, c):,.2f} without {s_}" for c, s_ in dear[:4]) + "."))
        single = [i["item"] for i in s["items"] if i["suppliers"] == 1]
        if single and "item_share" not in data.limits:
            findings.append(Finding(status="verified", text=f"{len(single)} of {len(s['items'])} items come from one supplier only. A limit on item_share would split them."))
        if m["surplus_units"]:
            extra = [f"{i['bought'] - i['needed']:,} {i['item']}" for i in s["items"] if i["bought"] > i["needed"]]
            findings.append(Finding(status="verified", text=f"It buys more than needed where that is cheaper or a least order demands it: {', '.join(extra[:5])}. To avoid that, add the limit surplus <= 0%."))
        findings.append(Finding(status="assumption", text="A price for a larger quantity holds for all units of the order, and prices, capacity and lead times are as quoted."))
        if m["reliability"] is not None:
            findings.append(Finding(status="estimate", text=f"Weighted by spending, the suppliers chosen are {m['reliability']:.1%} reliable, going by your figures."))
        return f"Buy {len(s['items'])} items from {m['suppliers_used']} suppliers for {m['cost']:,.2f}. No supplier gets more than {m['largest_share']:.1%} of the spending.", findings


def replace_offers(data: Data, gone: str) -> Data:
    """The same purchase without one supplier."""
    import copy

    other = copy.copy(data)
    other.offers = [o for o in data.offers if o.supplier != gone]
    other.names = [s for s in data.names if s != gone]
    return other
