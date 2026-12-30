"""Weekly demand, a simulator for many stock policies at once, and the choice
of one policy per product as an integer program."""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from mycel.compute import LinearModel
from mycel.core import NeedsInput, Problem, TooLarge
from mycel.skills import forecasting, tables

HORIZON = 13
MIN_WEEKS = 3 * HORIZON
SCENARIOS = 200
MAX_ITEMS = 2000
QUANTILES = (0.3, 0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.93, 0.95, 0.97, 0.98, 0.99, 0.995, 1.0)


@dataclass(frozen=True)
class Item:
    sku: str
    location: str
    on_hand: float
    on_order: float
    unit_cost: float
    order_cost: float
    lead: int  # whole weeks, rounded up
    min_order: int
    pack: int
    supplier: str


@dataclass
class Stock:
    items: list[Item]
    demand: np.ndarray  # item x week, oldest first
    last_day: dt.date
    returns: int
    measured: dict[str, tuple[float, float, int]]  # supplier -> mean days, longest days, deliveries


def _count(raw: str) -> int:
    value = tables.whole(raw)
    if value < 1:
        raise ValueError(f"{raw!r} is below 1")
    return value


def read(problem: Problem, order_cost: float, until: dt.date | None = None) -> Stock:
    sales = tables.read(problem.datasets["sales"], {"date": tables.date, "sku": tables.text, "quantity": tables.number}, {"location": tables.text})
    sales = [r for r in sales if until is None or r["date"] <= until]
    if not sales:
        raise NeedsInput(f"There are no sales up to {until}.")
    rows = tables.read(problem.datasets["inventory"], {"sku": tables.text, "on_hand": tables.positive, "unit_cost": tables.positive, "lead_time_days": tables.positive},
                       {"location": tables.text, "on_order": tables.positive, "order_cost": tables.positive, "min_order": _count, "pack_size": _count, "supplier": tables.text})
    if len(rows) > MAX_ITEMS:
        raise TooLarge(f"{len(rows):,} products are more than the {MAX_ITEMS:,} one run takes. Split them by category or location.")
    measured = {}
    if "deliveries" in problem.datasets:
        taken: dict[str, list[int]] = {}
        for r in tables.read(problem.datasets["deliveries"], {"supplier": tables.text, "ordered": tables.date, "received": tables.date}):
            days = (r["received"] - r["ordered"]).days
            if days < 0:
                raise NeedsInput(f"deliveries line {r.line} was received before it was ordered.")
            taken.setdefault(r["supplier"], []).append(days)
        measured = {s: (sum(d) / len(d), float(max(d)), len(d)) for s, d in taken.items()}

    items, at = [], {}
    for r in rows:
        key = (r["sku"], r["location"] or "")
        if key in at:
            raise NeedsInput(f"inventory line {r.line} repeats {' at '.join(filter(None, key))}.")
        at[key] = len(items)
        found = measured.get(r["supplier"] or "")
        days = found[0] if found and found[2] >= 5 else r["lead_time_days"]
        items.append(Item(*key, r["on_hand"], r["on_order"] or 0, r["unit_cost"], order_cost if r["order_cost"] is None else r["order_cost"],
                          math.ceil(days / 7 - 1e-9), r["min_order"] or 1, r["pack_size"] or 1, r["supplier"] or ""))
    unknown = sorted({" at ".join(filter(None, (r["sku"], r["location"] or ""))) for r in sales} - {" at ".join(filter(None, k)) for k in at})
    if unknown:
        raise NeedsInput(f"{len(unknown)} products were sold but are not in inventory: {', '.join(unknown[:5])}.")
    last = max(r["date"] for r in sales)
    # Weeks are counted back from the last day of sales, so only the oldest can be incomplete.
    weeks = ((last - min(r["date"] for r in sales)).days + 1) // 7
    if weeks < MIN_WEEKS:
        raise NeedsInput(f"The sales cover {weeks} full weeks. At least {MIN_WEEKS} are needed: two quarters to learn from and one to test on.")
    demand, returns = np.zeros((len(items), weeks)), 0
    for r in sales:
        week = weeks - 1 - (last - r["date"]).days // 7
        if r["quantity"] < 0:
            returns += 1
        elif week >= 0:
            demand[at[r["sku"], r["location"] or ""], week] += r["quantity"]
    return Stock(items, demand, last, returns, measured)


def order_size(item: Item, wanted: np.ndarray) -> np.ndarray:
    """What is actually ordered to get `wanted` units: at least the minimum, in whole packs."""
    return np.where(wanted > 0, np.ceil(np.maximum(wanted, item.min_order) / item.pack - 1e-9) * item.pack, 0)


def simulate(item: Item, point: np.ndarray, level: np.ndarray, demand: np.ndarray, rate: float, late: int = 0) -> dict[str, np.ndarray]:
    """Runs every policy (reorder point, order-up-to level) against every row of
    `demand`. Stock starts full. Each week: deliveries arrive, demand is met or
    lost, then stock is reviewed. An order placed then arrives after the lead
    time, for use from the week after. Returns averages per policy."""
    runs, weeks = demand.shape
    lead = item.lead + late
    stock = np.tile(level.astype(float), (runs, 1))
    coming = np.zeros((weeks + lead + 1, *stock.shape))
    transit, met, held, orders = np.zeros_like(stock), np.zeros_like(stock), np.zeros_like(stock), np.zeros_like(stock)
    for t in range(weeks):
        stock += coming[t]
        transit -= coming[t]
        sold = np.minimum(stock, demand[:, t : t + 1])
        met += sold
        held += stock - sold / 2
        stock -= sold
        position = stock + transit
        size = order_size(item, np.where(position <= point, level - position, 0))
        coming[t + 1 + lead] += size
        transit += size
        orders += size > 0
    return {
        "met": met.mean(0),
        "cost": held.mean(0) * item.unit_cost * rate * 7 / 365 + orders.mean(0) * item.order_cost,
    }


@dataclass
class Choice:
    """The policies one product may be given, and what each did in planning."""

    item: Item
    forecast: np.ndarray
    point: np.ndarray
    level: np.ndarray
    met: np.ndarray
    cost: np.ndarray
    future: np.ndarray
    asked: float


def choices(stock: Stock, upto: int, rate: float, seed: int) -> list[Choice]:
    """What could be decided knowing only the first `upto` weeks."""
    out = []
    view = forecasting.outlook(stock.demand[:, :upto], HORIZON)
    for i, item in enumerate(stock.items):
        recent, forecast = stock.demand[i, max(0, upto - 26) : upto], view.mean[i]
        # A future is the product's own recent weeks in random order, moved to the
        # forecast, then moved again by half of a miss seen anywhere in the
        # assortment. Half, because a miss is partly that product's own noise,
        # which the weeks already carry.
        pick = np.random.default_rng([seed, i, upto])
        weeks = pick.choice(recent, size=(SCENARIOS, HORIZON))
        miss = 1 + 0.5 * (pick.choice(view.misses, size=(SCENARIOS, 1)) - 1)
        future = np.rint(weeks / max(1e-9, recent.mean()) * forecast * miss)
        spans = np.lib.stride_tricks.sliding_window_view(future, min(item.lead + 1, HORIZON), axis=1).sum(-1).ravel()
        lot = _lot(item, float(forecast.mean()), rate)
        grid: dict[tuple[int, int], None] = {}
        for q in QUANTILES:
            point = math.ceil(np.quantile(spans, q))
            grid.update({(point, point + max(1, round(lot * f))): None for f in (0.5, 1, 2)})
        # Room above anything seen, for when planning turns out too optimistic.
        grid.update({(math.ceil(spans.max() * extra), math.ceil(spans.max() * extra) + max(1, round(lot))): None for extra in (1.25, 1.5, 2.0)})
        if recent.sum() == 0:
            grid = {(-1, 0): None}  # nothing sold in half a year: hold none and never order
        point, level = (np.array(v) for v in zip(*grid))
        ran = simulate(item, point, level, future, rate)
        out.append(Choice(item, forecast, point, level, ran["met"], ran["cost"], future, float(future.sum(1).mean())))
    return out


def _lot(item: Item, weekly: float, rate: float) -> float:
    """The economic order quantity, between one week's and one quarter's demand."""
    economic = math.sqrt(2 * weekly * item.order_cost / max(1e-6, item.unit_cost * rate * 7 / 365))
    return min(max(economic, weekly), weekly * HORIZON)


@dataclass
class Pick:
    index: list[int]
    proven: bool


def optimize(options: list[Choice], target: float, floor: float, budget: float | None, seconds: float, engine: str = "highs", least_stock: bool = False) -> Pick | None:
    """One policy per product at the lowest cost (or, with `least_stock`, the
    lowest stock value), or None when nothing fits.
    Everything is in whole cents and thousandths of a unit, which both engines
    take exactly."""
    m = LinearModel()
    served: dict[int, float] = {}
    value: dict[int, float] = {}
    picks = []
    for o in options:
        share = o.met / o.asked if o.asked > 0 else np.ones_like(o.met)
        # A product that cannot reach the floor at any level gets its best.
        allowed = share >= min(floor, share.max()) - 1e-9
        mine = {}
        for j in np.flatnonzero(allowed):
            worth = round(float(o.level[j]) * o.item.unit_cost * 100)
            v = m.var(cost=worth if least_stock else round(float(o.cost[j]) * 100))
            mine[v] = int(j)
            served[v] = round(float(o.met[j]) * 1000)
            value[v] = worth
        m.add({v: 1 for v in mine}, low=1, high=1)
        picks.append(mine)
    m.add(served, low=math.ceil(target * sum(o.asked for o in options) * 1000 - len(options)))
    if budget is not None:
        m.add(value, high=math.floor(budget * 100))
    found = m.solve(engine, seconds, gap=1e-4)
    if found.objective is None:
        return None
    return Pick([next(j for v, j in mine.items() if found.values[v] > 0.5) for mine in picks], found.status == "optimal")


def textbook(stock: Stock, upto: int, rate: float, z: float, season: bool = True) -> tuple[list[int], list[int]]:
    """Mean demand over the lead time plus z standard deviations, with the
    economic order quantity: one safety factor for every product."""
    mean = stock.demand[:, max(0, upto - 26) : upto].mean(1)
    if season:
        mean = forecasting.outlook(stock.demand[:, :upto], HORIZON).mean.mean(1)
    point, level = [], []
    for i, item in enumerate(stock.items):
        recent, cover = stock.demand[i, max(0, upto - 26) : upto], item.lead + 1
        grown = mean[i] / recent.mean() if recent.mean() else 0
        s = math.ceil(mean[i] * cover + z * float(recent.std(ddof=1)) * grown * math.sqrt(cover)) if grown else -1
        point.append(s)
        level.append(s + max(1, round(_lot(item, mean[i], rate))) if grown else 0)
    return point, level


def replayed(stock: Stock, upto: int, point: Any, level: Any, rate: float, late: int = 0) -> tuple[float, float, float]:
    """Units met, units asked for and cost, on what was really sold in the 13 weeks after `upto`."""
    met = cost = 0.0
    actual = stock.demand[:, upto : upto + HORIZON]
    for i, item in enumerate(stock.items):
        ran = simulate(item, np.array([point[i]]), np.array([level[i]]), actual[i : i + 1], rate, late)
        met, cost = met + float(ran["met"][0]), cost + float(ran["cost"][0])
    return met, float(actual.sum()), cost


def levels(options: list[Choice], index: list[int]) -> tuple[list[int], list[int]]:
    return [int(o.point[j]) for o, j in zip(options, index)], [int(o.level[j]) for o, j in zip(options, index)]


def delayed(stock: Stock, supplier: str, weeks: int) -> Stock:
    return Stock([replace(i, lead=i.lead + weeks) if i.supplier == supplier else i for i in stock.items], stock.demand, stock.last_day, stock.returns, stock.measured)
