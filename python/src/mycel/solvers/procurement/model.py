"""The purchase as a linear model. Quantities are shares of what is needed, and money is a share of a first guess of the
whole cost, since numbers near 1 are what the optimizer handles best."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from mycel import compute


@dataclass(frozen=True)
class Offer:
    """One price of one supplier for one item, and the quantities it holds for."""

    supplier: str
    item: str
    price: float
    least: int
    most: int
    days: int | None


def model_of(data: Any, limits: dict[str, float], fewest: bool = False, whole: bool = False, taken: list[bool] | None = None) -> tuple[compute.LinearModel, float, list[int]]:
    """Gives the model, the money its costs are shares of, and the number of units that 1 stands for in each offer. The
    amount of offer k is variable n + k of the n offers. `whole` asks for whole units, `taken` fixes which offers are used."""
    m, need, offers = compute.LinearModel(), data.need, data.offers
    unit = [1 if whole else need[o.item] for o in offers]
    money = sum(min((o.price for o in offers if o.item == i), default=0.0) * n for i, n in need.items()) or 1.0
    takes = [m.var(*((0, 1) if taken is None else (taken[k], taken[k]))) for k in range(len(offers))]
    amount = [m.var(high=o.most / u, cost=0 if fewest else o.price * u / money, integer=whole) for o, u in zip(offers, unit)]
    used = {s: m.var(cost=1 if fewest else data.of(s, "order_cost") / money) for s in data.names}
    spend = {s: m.var(high=math.inf, integer=False) for s in data.names}
    pairs: dict[tuple[str, str], list[int]] = {}
    paid: dict[str, dict[int, float]] = {s: {spend[s]: -1.0} for s in data.names}
    for k, (o, u) in enumerate(zip(offers, unit)):
        m.add({amount[k]: 1, takes[k]: -o.least / u}, low=0)
        m.add({amount[k]: 1, takes[k]: -o.most / u}, high=0)
        pairs.setdefault((o.supplier, o.item), []).append(k)
        paid[o.supplier][amount[k]] = o.price * u / money
    for (s, _), ks in pairs.items():
        m.add({**{takes[k]: 1 for k in ks}, used[s]: -1}, high=0)
    for item, n in need.items():
        of = {s: ks for (s, i), ks in pairs.items() if i == item}
        size = n if not whole else 1
        m.add({amount[k]: 1.0 for ks in of.values() for k in ks}, low=n / size, high=n / size * (1 + limits["surplus"]) if "surplus" in limits else math.inf)
        for s in of if limits.get("item_share", 1) < 1 else ():
            m.add({amount[k]: (t == s) - limits["item_share"] for t, ks in of.items() for k in ks}, high=0)
    for s in data.names:
        m.add(paid[s], low=0, high=0)
        if data.of(s, "min_value"):
            m.add({spend[s]: 1, used[s]: -data.of(s, "min_value") / money}, low=0)
        if limits.get("share", 1) < 1:
            m.add({v: (t == s) - limits["share"] for t, v in spend.items()}, high=0)
    if limits.get("reliability", 0) > 0:
        m.add({v: data.of(s, "reliability") - limits["reliability"] for s, v in spend.items()}, low=0)
    if "suppliers" in limits:
        m.add({x: 1 for x in used.values()}, high=math.floor(limits["suppliers"] + 1e-9))
    if "budget" in limits:
        m.add({**{v: 1.0 for v in spend.values()}, **{x: data.of(s, "order_cost") / money for s, x in used.items()}}, high=limits["budget"] / money)
    return m, money, unit


def cheapest(data: Any, limits: dict[str, float], seconds: float, small: bool) -> tuple[str, dict[tuple[str, str], int], float]:
    """The status, what to buy, and a cost that no purchase can stay below."""
    n = len(data.offers)
    m, money, unit = model_of(data, limits)
    found = m.solve("highs", seconds / 2, gap=0.0 if small else 1e-4)
    if not found.values:
        return found.status, {}, 0.0
    status = found.status
    bound = (found.bound if found.bound is not None else 0.0) * money
    amounts = [v * u for v, u in zip(found.values[n : 2 * n], unit)]
    if any(abs(a - round(a)) > 1e-6 * max(1, a) for a in amounts):
        # Some item is split at half a unit. A short list is solved again in whole units, a long one only within the same offers.
        for taken in ([None] if small else []) + [[v > 0.5 for v in found.values[:n]]]:
            again, money, _ = model_of(data, limits, whole=True, taken=taken)
            found = again.solve("highs", seconds / 4)
            if found.values:
                status = found.status if status == "optimal" else status
                amounts, bound = found.values[n : 2 * n], max(bound, (found.bound or 0.0) * money) if taken is None else bound
                break
        else:
            return "unknown", {}, bound
    return status, {(o.supplier, o.item): round(a) for o, a in zip(data.offers, amounts) if round(a) > 0}, bound
