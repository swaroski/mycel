from __future__ import annotations

import datetime as dt
from statistics import NormalDist, median_high
from typing import Any

import numpy as np
from pydantic import Field

from mycel import compute
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict

from . import model
from .check import check
from .model import HORIZON, Choice, Stock

# How far above the target planning may aim when planning at the target fell short
# before, as a share of what is left to 100%, and the safety factors tried.
STEPS = (0.0, 0.25, 0.5, 0.7, 0.85, 0.95)
FACTORS = (0.5, 0.8, 1.1, 1.4, 1.65, 2.0, 2.5, 3.0, 4.0)
OPTIMIZED, FACTOR = "optimized per product", "one safety factor"


class Params(Strict):
    holding_rate: float = Field(0.25, gt=0, le=2, description="Yearly cost of holding stock, as a share of its value")
    order_cost: float = Field(25.0, ge=0, description="Cost of placing one order, for products without their own")
    until: dt.date | None = Field(None, description="Leave out sales after this date, to see how the method would have done at an earlier time")


class Data:
    def __init__(self, stock: Stock, params: Params, problem: Problem):
        self.stock, self.rate, self.seed = stock, params.holding_rate, problem.seed
        limits = {c.name: c for c in problem.limits()}
        ask = [f"{n} takes {op}, not {limits[n].op}." for n, op in (("service_level", ">="), ("item_service_level", ">="), ("inventory_budget", "<="), ("monthly_budget", "<=")) if n in limits and limits[n].op != op]
        ask += [f"{n} is a share, so it is above 0 and below 1 (or 100%)." for n in ("service_level", "item_service_level") if n in limits and not 0 < limits[n].value < 1]
        if ask:
            raise NeedsInput(ask)
        self.target = limits["service_level"].value if "service_level" in limits else 0.95
        self.given_target = "service_level" in limits
        self.floor = limits["item_service_level"].value if "item_service_level" in limits else max(0.0, self.target - 0.1)
        self.given_floor = "item_service_level" in limits
        self.budget = limits["inventory_budget"].value if "inventory_budget" in limits else None
        # What a quarter may cost, since plans are priced by the quarter.
        self.quarterly = limits["monthly_budget"].value * 12 * HORIZON / 52 if "monthly_budget" in limits else None
        self.weeks = stock.demand.shape[1]
        self._options: dict[int, list[Choice]] = {}

    def options(self, upto: int) -> list[Choice]:
        if upto not in self._options:
            self._options[upto] = model.choices(self.stock, upto, self.rate, self.seed)
        return self._options[upto]


def plan(data: Data, method: str, knob: float, upto: int, budget: float | None, seconds: float, quarterly: float | None = None) -> tuple[list[int], list[int]] | None:
    """Levels decided at week `upto`. None when they break a budget or the floor."""
    options = data.options(upto)
    if method == OPTIMIZED:
        picked = model.optimize(options, data.target + (1 - data.target) * knob, data.floor, budget, seconds)
        if picked and quarterly is not None and sum(float(o.cost[j]) for o, j in zip(options, picked.index)) > quarterly:
            return None
        return picked and model.levels(options, picked.index)
    # Past quarters set the factor; it is raised until the forecast agrees that it is enough.
    asked = sum(o.asked for o in options)
    for factor in [f for f in FACTORS if f >= knob]:
        point, level = model.textbook(data.stock, upto, data.rate, factor)
        met = sum(float(model.simulate(o.item, np.array([p]), np.array([l]), o.future, data.rate)["met"][0]) for o, p, l in zip(options, point, level))
        if met >= data.target * asked:
            break
    if budget is not None and sum(l * i.unit_cost for l, i in zip(level, data.stock.items)) > budget:
        return None
    if quarterly is not None and sum(float(model.simulate(o.item, np.array([p]), np.array([l]), o.future, data.rate)["cost"][0]) for o, p, l in zip(options, point, level)) > quarterly:
        return None
    if data.given_floor:
        for o, p, l in zip(options, point, level):
            if o.asked and float(model.simulate(o.item, np.array([p]), np.array([l]), o.future, data.rate)["met"][0]) < data.floor * o.asked:
                return None
    return point, level


def rehearse(data: Data, upto: int, seconds: float) -> list[dict[str, Any]]:
    """What each method would have done in the quarters before week `upto`, at
    the lowest setting whose median quarter met the target. The median, so that
    one quarter nobody could have foreseen does not raise stock for good. It
    sees nothing after `upto`."""
    cuts = [c for c in (upto - HORIZON, upto - 2 * HORIZON, upto - 3 * HORIZON) if c >= 2 * HORIZON] or [upto - HORIZON]
    rows = []
    for method, knobs in ((OPTIMIZED, STEPS), (FACTOR, FACTORS)):
        for knob in knobs:
            shares, cost = [], 0.0
            for cut in cuts:
                levels = plan(data, method, knob, cut, None, seconds) or model.textbook(data.stock, cut, data.rate, FACTORS[-1])
                m, a, c = model.replayed(data.stock, cut, *levels, data.rate)
                shares.append(m / a if a else 1.0)
                cost += c
            row = {"method": method, "setting": knob, "quarters": [round(s, 4) for s in shares], "service_level": round(median_high(shares), 4), "cost": round(cost, 2)}
            if row["service_level"] >= data.target:
                break
        rows.append(row)
    # Those that met the target by cost, then the others by how close they came.
    return sorted(rows, key=lambda r: (r["service_level"] < data.target, r["cost"] if r["service_level"] >= data.target else -r["service_level"]))


class InventoryOptimizer(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("highs")
        return Data(model.read(problem, params.order_cost, params.until), params, problem)

    def _candidate(self, data: Data, name: str, now: tuple[Any, Any], then: tuple[Any, Any], **more: Any) -> Candidate:
        """`now` holds the levels to use, `then` those the same method would have
        set 13 weeks before the data ends."""
        stock, cut, options = data.stock, data.weeks - HORIZON, data.options(data.weeks)
        met = cost = 0.0
        policies = []
        for o, point, level in zip(options, *now):
            item = o.item
            ran = model.simulate(item, np.array([point]), np.array([level]), o.future, data.rate)
            m, c = float(ran["met"][0]), float(ran["cost"][0])
            met, cost = met + m, cost + c
            position = item.on_hand + item.on_order
            due = level - position if position <= point else 0
            policies.append({
                "sku": item.sku, "location": item.location, "reorder_point": int(point), "order_up_to": int(level),
                "order_now": int(model.order_size(item, np.array(float(due)))), "weekly_forecast": round(float(o.forecast.mean()), 2),
                "safety_stock": round(float(point - o.forecast[: item.lead + 1].sum()), 1) if level else 0, "expected_service": round(m / o.asked, 4) if o.asked else None,
            })
        asked = sum(o.asked for o in options)
        t_met, t_asked, t_cost = model.replayed(stock, cut, *then, data.rate)
        backtest = {
            "decided_on": (stock.last_day - dt.timedelta(days=7 * HORIZON)).isoformat(), "service_level": t_met / t_asked if t_asked else 1.0, "cost": t_cost,
            "policies": [{"sku": i.sku, "location": i.location, "reorder_point": int(p), "order_up_to": int(l)} for i, p, l in zip(stock.items, *then)],
        }
        value = sum(p["order_up_to"] * i.unit_cost for p, i in zip(policies, stock.items))
        metrics = {
            "service_level": round(met / asked, 4) if asked else 1.0, "annual_cost": round(cost * 52 / HORIZON, 2), "stock_value_max": round(value, 2),
            "backtest_service_level": round(backtest["service_level"], 4), "backtest_cost": round(t_cost, 2),
        }
        return Candidate(name=name, solution={"policies": policies, "backtest": backtest, **more}, metrics=metrics, score=cost)

    def baseline(self, data: Data) -> Candidate:
        z, cut = NormalDist().inv_cdf(data.target), data.weeks - HORIZON
        return self._candidate(data, "textbook safety stock", *(model.textbook(data.stock, upto, data.rate, z, season=False) for upto in (data.weeks, cut)))

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        # One candidate, tested once. The last 13 weeks are only a fair test while
        # nothing is chosen, or chosen again, by how it did on them.
        if attempt:
            return []
        plans, compared, each = {}, {}, max(2.0, seconds / 20)
        for upto in (data.weeks - HORIZON, data.weeks):
            compared[upto] = rehearse(data, upto, each)
            for row in compared[upto]:
                levels = plan(data, row["method"], row["setting"], upto, data.budget, each, data.quarterly)
                if levels is None and row["method"] == OPTIMIZED:
                    levels = plan(data, OPTIMIZED, 0.0, upto, data.budget, each, data.quarterly)
                if levels:
                    plans[upto] = (row["method"], levels)
                    break
            if upto not in plans:
                if upto == data.weeks:
                    self._explain(data, data.options(upto), each)
                plans[upto] = (FACTOR, model.textbook(data.stock, upto, data.rate, FACTORS[-1]))
        name, now = plans[data.weeks]
        more = {
            "compared_on_past_quarters": compared[data.weeks],
            "trade_off": self._trade_off(data, each), "disruptions": self._disruptions(data, now),
        }
        return [self._candidate(data, name, now, plans[data.weeks - HORIZON][1], **more)]

    def _trade_off(self, data: Data, seconds: float) -> list[dict[str, float]]:
        """What other service levels would cost."""
        options, rows = data.options(data.weeks), []
        for target in (0.9, 0.95, 0.98, 0.99):
            picked = model.optimize(options, target, min(data.floor, target), data.budget, seconds)
            if picked:
                rows.append({"service_level": target, "annual_cost": round(sum(float(o.cost[j]) for o, j in zip(options, picked.index)) * 52 / HORIZON, 2)})
        return rows

    def _disruptions(self, data: Data, now: tuple[Any, Any]) -> list[dict[str, Any]]:
        """The chosen levels on last quarter's real sales, with each supplier in turn two weeks late."""
        start = data.weeks - HORIZON
        base = model.replayed(data.stock, start, *now, data.rate)
        rows = []
        for supplier in sorted({i.supplier for i in data.stock.items if i.supplier})[:20]:
            met, asked, _ = model.replayed(model.delayed(data.stock, supplier, 2), start, *now, data.rate)
            rows.append({"supplier": supplier, "weeks_late": 2, "service_level": round(met / max(1e-9, asked), 4), "normally": round(base[0] / max(1e-9, base[1]), 4)})
        return sorted(rows, key=lambda r: r["service_level"])

    def _explain(self, data: Data, options: list[Choice], seconds: float) -> None:
        cost = lambda plan: sum(float(o.cost[j]) for o, j in zip(options, plan.index)) * 52 / HORIZON / 12  # noqa: E731
        if data.quarterly is not None and (dear := model.optimize(options, data.target, data.floor, data.budget, seconds)):
            asked, checks = data.quarterly * 52 / HORIZON / 12, []
            if other := compute.second("highs"):
                again = model.optimize(options, data.target, data.floor, data.budget, seconds, engine=other)
                checks.append(Check(name="infeasible", kind="cross_solver", passed=bool(again) and cost(again) > asked, detail=f"{other} separately finds that the cheapest plan costs {cost(again):,.0f} a month" if again else f"{other} found no plan"))
            raise Infeasible([f"A monthly budget of {asked:,.0f} cannot reach a service level of {data.target:.1%}. About {cost(dear):,.0f} would."], checks, {"monthly_budget_needed": round(cost(dear), 2)})
        least = model.optimize(options, data.target, data.floor, None, seconds, least_stock=True) if data.budget is not None else None
        cheapest = least and sum(float(o.level[j]) * o.item.unit_cost for o, j in zip(options, least.index))
        reasons = [f"A budget of {data.budget:,.0f} cannot reach a service level of {data.target:.1%}. About {cheapest:,.0f} would."] if cheapest else [f"No stock level considered reaches a service level of {data.target:.1%} for these products."]
        checks = []
        if other := compute.second("highs"):
            second = model.optimize(options, data.target, data.floor, data.budget, seconds, engine=other)
            checks.append(Check(name="infeasible", kind="cross_solver", passed=second is None, detail=f"{other} separately finds " + ("no plan either" if second is None else "a plan")))
        raise Infeasible(reasons, checks, {"budget_needed": round(cheapest, 2)} if cheapest else {})

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, solution, params.holding_rate, params.order_cost, params.until)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        m, b, s = best.metrics, baseline.metrics, best.solution
        orders = sum(1 for p in s["policies"] if p["order_now"])
        summary = (
            f"Levels for {len(s['policies'])} products, planned to meet {m['service_level']:.1%} of demand at {m['annual_cost']:,.0f} a year in holding and ordering. Products to order now: {orders}. "
            f"Set 13 weeks earlier, the same method would have met {m['backtest_service_level']:.1%} of what was then sold at a cost of {m['backtest_cost']:,.0f}; textbook safety stock would have met {b['backtest_service_level']:.1%} at {b['backtest_cost']:,.0f}."
        )
        findings = [
            Finding(status="verified", text=f"On the last 13 weeks, which the method had not seen, it met {m['backtest_service_level']:.1%} of units at a cost of {m['backtest_cost']:,.0f}."),
            Finding(status="verified", text="On earlier quarters, " + "; ".join(f"{r['method']} met {r['service_level']:.1%} in the middle one, at {r['cost']:,.0f} over all of them" for r in s["compared_on_past_quarters"]) + f". The plan uses {best.name}."),
            Finding(status="estimate", text=f"From here on, {m['service_level']:.1%} of units met at {m['annual_cost']:,.0f} a year. This rests on the forecasts."),
        ]
        if s.get("disruptions"):
            worst = s["disruptions"][0]
            findings.append(Finding(status="estimate", text=f"The supplier that hurts most when late is {worst['supplier']}: two weeks late takes the service level from {worst['normally']:.1%} to {worst['service_level']:.1%}."))
        for supplier, (mean, longest, n) in sorted(data.stock.measured.items()):
            findings.append(Finding(status="verified" if n >= 5 else "uncertain", text=f"{supplier} took {mean:.1f} days on average over {n} deliveries, {longest:.0f} at most."))
        if not data.given_target:
            findings.append(Finding(status="assumption", text="No service_level was given, so 95% was used."))
        findings.append(Finding(status="assumption", text=f"Holding stock costs {data.rate:.0%} of its value a year, stock is reviewed weekly, and demand that cannot be met is lost."))
        if data.stock.returns:
            findings.append(Finding(status="assumption", text=f"{data.stock.returns} rows with negative quantities were treated as returns and left out of demand."))
        idle = sum(1 for p in s["policies"] if p["order_up_to"] == 0)
        if idle:
            findings.append(Finding(status="uncertain", text=f"Products that sold nothing in 26 weeks: {idle}. No stock is planned for them; check whether they are discontinued."))
        return summary, findings
