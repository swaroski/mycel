"""Which sites to open so that people travel least. Good plans come from
opening greedily and swapping sites. How good they are comes from Lagrangian
multipliers: each place has a price it would pay to be served, and a site is
worth what the places near it would pay. That bounds every possible plan."""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np

FAR = 1e15


@dataclass
class Town:
    way: np.ndarray  # places by sites, FAR where there is no way
    people: np.ndarray
    cost: np.ndarray
    fixed: np.ndarray  # the sites that are open already
    most: int
    budget: float

    @property
    def weighted(self) -> np.ndarray:
        return np.minimum(self.way * self.people[:, None], FAR)


@dataclass
class Plan:
    open: list[int]
    total: float
    bound: float
    prices: np.ndarray


def total(t: Town, chosen: list[int]) -> float:
    return float(t.weighted[:, chosen].min(axis=1).sum()) if chosen else FAR * len(t.people)


def _greedy(t: Town, w: np.ndarray, worth: np.ndarray | None = None) -> list[int]:
    """Opens what helps most for its money. `worth` replaces the gain for a start of another kind."""
    chosen = list(np.flatnonzero(t.fixed))
    near = w[:, chosen].min(axis=1) if chosen else np.full(len(w), FAR)
    money = t.budget
    while len(chosen) < t.most:
        gain = np.maximum(near[:, None] - w, 0).sum(axis=0) if worth is None else worth.copy()
        gain[chosen] = 0
        gain[t.cost > money + 1e-9] = 0
        value = gain / np.maximum(t.cost, 1e-9) if np.isfinite(t.budget) and worth is None else gain
        best = int(value.argmax())
        if gain[best] <= 0:
            break
        chosen.append(best)
        money -= t.cost[best]
        near = np.minimum(near, w[:, best])
    return chosen


def _swap(t: Town, w: np.ndarray, chosen: list[int], until: float) -> list[int]:
    """Swaps, adds or drops one site at a time while that shortens the ways."""
    chosen, rows = list(chosen), np.arange(len(w))
    while time.monotonic() < until and chosen:
        part = w[:, chosen]
        order = np.argpartition(part, min(1, len(chosen) - 1), axis=1)
        first = order[:, 0]
        d1 = part[rows, first]
        d2 = part[rows, order[:, 1]] if len(chosen) > 1 else np.full(len(w), FAR)
        money, now = t.budget - t.cost[chosen][~t.fixed[chosen]].sum(), d1.sum()
        # What each new site saves, and what leaving each old one then costs.
        add = np.minimum(w - d1[:, None], 0).sum(axis=0)
        best, change = (-1e-9 * max(now, 1.0), None), np.full((len(chosen), w.shape[1]), np.inf)
        extra = np.minimum(d2[:, None], w) - np.minimum(d1[:, None], w)
        for i, old in enumerate(chosen):
            if not t.fixed[old]:
                change[i] = add + extra[first == i].sum(axis=0)
                change[i][t.cost > money + t.cost[old] + 1e-9] = np.inf
        change[:, chosen] = np.inf
        i, new = np.unravel_index(int(change.argmin()), change.shape)
        if change[i, new] < best[0]:
            best = (change[i, new], (i, new))
        if len(chosen) < t.most:
            alone = np.where(t.cost <= money + 1e-9, add, 0)
            alone[chosen] = 0
            if alone.min() < best[0]:
                best = (alone.min(), (None, int(alone.argmin())))
        if best[1] is None:
            break
        i, new = best[1]
        if i is None:
            chosen.append(int(new))
        else:
            chosen[i] = int(new)
    return sorted(int(c) for c in chosen)


def _bound(t: Town, w: np.ndarray, prices: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]:
    """What no plan can be below, given what each place would pay."""
    saves = np.minimum(w - prices[:, None], 0)
    value = saves.sum(axis=0)  # at most 0
    take = t.fixed.astype(float)
    room, money = t.most - int(t.fixed.sum()), t.budget
    free = np.flatnonzero(~t.fixed & (value < 0) & (t.cost <= money + 1e-9))
    if np.isfinite(money):
        # Two limits are looser than one: take the tighter of filling the count and filling the purse.
        by_count = free[np.argsort(value[free])][: max(room, 0)]
        by_money = free[np.argsort(value[free] / np.maximum(t.cost[free], 1e-12))]
        spent = np.concatenate([[0], np.cumsum(t.cost[by_money])])
        parts = np.clip((money - spent[:-1]) / np.maximum(t.cost[by_money], 1e-12), 0, 1)
        if (value[by_money] * parts).sum() > value[by_count].sum():
            take[by_money] = parts
        else:
            take[by_count] = 1
    else:
        take[free[np.argsort(value[free])][: max(room, 0)]] = 1
    return float(prices.sum() + (value * take).sum()), take, saves


def plan(t: Town, seconds: float) -> Plan | None:
    """None when no allowed set of sites reaches everyone."""
    until, w = time.monotonic() + seconds, t.weighted
    best = _swap(t, w, _greedy(t, w), until)
    if total(t, best) >= FAR:
        _, found = cover(t, seconds / 2)
        if not found:
            return None
        best = _swap(t, w, found, until)
    cost = total(t, best)
    prices = np.partition(w, min(1, w.shape[1] - 1), axis=1)[:, min(1, w.shape[1] - 1)].copy()
    prices = np.minimum(prices, max(cost, 1.0))
    top, kept, step, still = -np.inf, prices.copy(), 1.5, 0
    while time.monotonic() < until and step > 1e-5:
        low, take, saves = _bound(t, w, prices)
        if low > top + 1e-7 * abs(cost):
            top, kept, still = low, prices.copy(), 0
        else:
            still += 1
            if still >= 20:
                step, still, prices = step / 2, 0, kept.copy()
                other = _swap(t, w, _greedy(t, w, -np.minimum(w - kept[:, None], 0).sum(axis=0)), until)
                if (c := total(t, other)) < cost - 1e-9:
                    best, cost = other, c
                continue
        if cost - top <= 1e-9 * max(cost, 1.0):
            break
        served = ((saves < 0) * take).sum(axis=1)
        slope = 1 - served
        size = float((slope**2).sum())
        if size == 0:
            break
        prices = np.maximum(prices + step * (1.02 * cost - low) / size * slope, 0)
    return Plan(best, cost, min(top, cost), kept)


def cover(t: Town, seconds: float, engine: str = "highs") -> tuple[str, list[int]]:
    """Any allowed set of sites that leaves nobody without a way."""
    from mycel.compute import LinearModel

    m = LinearModel()
    for j, c in enumerate(t.cost):
        m.var(low=float(t.fixed[j]), cost=float(not t.fixed[j]))
    for row in t.way < FAR:
        m.add({int(j): 1.0 for j in np.flatnonzero(row)}, low=1)
    m.add({j: 1.0 for j in range(len(t.cost))}, high=t.most)
    if np.isfinite(t.budget):
        m.add({j: float(c) for j, c in enumerate(t.cost) if c and not t.fixed[j]}, high=t.budget + 1e-9)
    found = m.solve(engine, seconds, gap=1.0)
    return found.status, [j for j, v in enumerate(found.values) if v > 0.5] if found.values else []


def exact(t: Town, seconds: float, known: float) -> tuple[bool, list[int]]:
    """The whole problem for HiGHS. True when it proved its answer the best."""
    from mycel.compute import LinearModel

    m, w = LinearModel(), t.weighted
    for j in range(len(t.cost)):
        m.var(low=float(t.fixed[j]))
    m.add({j: 1.0 for j in range(len(t.cost))}, high=t.most)
    if np.isfinite(t.budget):
        m.add({j: float(c) for j, c in enumerate(t.cost) if c}, high=t.budget + 1e-9)
    for row in w:
        # A way longer than the whole plan known cannot be part of a better one.
        served = {m.var(cost=float(d), integer=False): j for j, d in enumerate(row) if d <= known}
        m.add({v: 1.0 for v in served}, low=1, high=1)
        for v, j in served.items():
            m.add({v: 1.0, j: -1.0}, high=0)
    found = m.solve("highs", seconds)
    return found.status == "optimal", [j for j in range(len(t.cost)) if found.values and found.values[j] > 0.5]
