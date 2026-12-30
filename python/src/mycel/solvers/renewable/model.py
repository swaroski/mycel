"""The site as a linear program, and as a simulation with a simple rule."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np


@dataclass
class Site:
    demand: np.ndarray
    made: np.ndarray  # hours x generators, kWh per kW
    price: np.ndarray
    sell: float
    yearly: np.ndarray  # a kW or kWh of each item for a year, the battery last
    upfront: np.ndarray
    most: np.ndarray
    keep: float  # what is left after charging, and again after discharging
    hours: float  # how long the battery takes to empty at full power
    budget: float
    bought: float  # the most kWh that may come from the grid

    @property
    def weight(self) -> float:
        return 8760 / len(self.demand)


@dataclass
class Plan:
    status: str
    sizes: np.ndarray = field(default_factory=lambda: np.zeros(0))
    flows: np.ndarray = field(default_factory=lambda: np.zeros(0))  # grid, sold, charge, discharge, stored x hours
    worth: np.ndarray = field(default_factory=lambda: np.zeros(0))  # of a kWh used, and of one stored
    share: float = 0.0
    money: float = 0.0


def best(s: Site, seconds: float, aim: str = "cost") -> Plan:
    """The cheapest plan. Other aims want the least from the `grid` or the least money `upfront`."""
    from scipy.optimize import linprog
    from scipy.sparse import coo_matrix

    t, k = len(s.demand), s.made.shape[1] + 1
    hour, one = np.arange(t), np.ones(t)
    grid, sold, charge, give, stored = (k + i * t + hour for i in range(5))
    cost = np.zeros(k + 5 * t)
    if aim == "cost":
        cost[:k], cost[grid], cost[sold] = s.yearly, s.weight * s.price, -s.weight * s.sell
    elif aim == "grid":
        cost[grid] = 1
    else:
        cost[:k] = s.upfront

    def matrix(parts: list, rows: int):
        r, c, v = (np.concatenate([np.broadcast_to(p[i], np.shape(p[0])) for p in parts]) for i in range(3))
        return coo_matrix((v, (r, c)), shape=(rows, len(cost))).tocsr()

    balance = [(hour, np.full(t, g), s.made[:, g]) for g in range(k - 1)] + [(hour, grid, one), (hour, give, one), (hour, charge, -one), (hour, sold, -one)]
    # The battery ends as full as it began.
    battery = [(t + hour, stored, one), (t + hour, np.roll(stored, 1), -one), (t + hour, charge, -s.keep * one), (t + hour, give, one / s.keep)]
    full = np.full(t, k - 1)
    limits = [(hour, stored, one), (hour, full, -one), (t + hour, charge, one), (t + hour, full, -one / s.hours), (2 * t + hour, give, one), (2 * t + hour, full, -one / s.hours)]
    limits += [(np.full(t, 3 * t), grid, one), (np.full(k, 3 * t + 1), np.arange(k), s.upfront)]
    high = np.concatenate([np.zeros(3 * t), [s.bought if aim != "grid" else np.inf, s.budget if aim != "upfront" else np.inf]])
    high[~np.isfinite(high)] = 1e30  # endless for the optimizer, which takes no infinity here
    size = [(0, m if math.isfinite(m) else None) for m in s.most]
    found = linprog(cost, matrix(limits, 3 * t + 2), high, matrix(balance + battery, 2 * t), np.concatenate([s.demand, np.zeros(t)]), size + [(0, None)] * (5 * t), method="highs-ds", options={"time_limit": seconds})
    if found.status != 0:
        return Plan({2: "infeasible", 3: "unbounded"}.get(found.status, "unknown"))
    prices = found.eqlin.marginals
    return Plan("optimal", np.maximum(0, found.x[:k]), np.maximum(0, found.x[k:]).reshape(5, t), np.stack([prices[:t], -prices[t:]]), -found.ineqlin.marginals[-2], -found.ineqlin.marginals[-1])


def run(s: Site, sizes: np.ndarray) -> np.ndarray:
    """Every hour with a simple rule: store what is left over, use it as soon as something is missing."""
    battery, power = float(sizes[-1]), float(sizes[-1]) / s.hours
    spare = (s.made @ sizes[:-1] - s.demand).tolist()
    level = 0.0
    for _ in range(20):
        first, out = level, []
        for left in spare:
            put = min(left, power, (battery - level) / s.keep) if left > 0 else 0.0
            take = min(-left, power, level * s.keep) if left < 0 else 0.0
            level = min(battery, max(0.0, level + put * s.keep - take / s.keep))
            out.append((max(0.0, -left - take), max(0.0, left - put), put, take, level))
        if abs(level - first) <= 1e-9 * max(1.0, battery):
            break
    return np.array(out).T
