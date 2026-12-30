"""Temperatures of a network of parts with thermal resistances between them."""

from __future__ import annotations

import heapq
from collections.abc import Iterator
from dataclasses import dataclass

import numpy as np

STEPS = 400  # moments looked at over the period
Links = dict[tuple[int, int], float]  # pairs of parts, the smaller number first, and K/W


@dataclass
class Network:
    heat: np.ndarray
    fixed: np.ndarray  # nan for a part whose temperature is free
    capacity: np.ndarray
    start: np.ndarray
    seconds: float  # 0 for the steady state
    load: list[tuple[float, int, float]]  # second, part, heat from then on

    def flows(self, links: Links) -> np.ndarray:
        g = np.zeros((len(self.heat),) * 2)
        for (a, b), r in links.items():
            g[[a, b], [b, a]] -= 1 / r
            g[[a, b], [a, b]] += 1 / r
        return g

    def pieces(self) -> list[tuple[float, float, np.ndarray]]:
        """The period cut where the heat changes: begin, end and the heat of every part."""
        cuts, heat, out = sorted({0.0, self.seconds, *(t for t, _, _ in self.load if t < self.seconds)}), self.heat.copy(), []
        for a, b in zip(cuts, cuts[1:]):
            for t, part, watts in self.load:
                if t == a:
                    heat[part] = watts
            out.append((a, b, heat.copy()))
        return out

    def run(self, links: Links) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """The moments, the temperature of every part at each, and its average over the period."""
        g, held = self.flows(links), ~np.isnan(self.fixed)
        free, surroundings = np.flatnonzero(~held), g[:, held] @ self.fixed[held]
        if not self.seconds:
            t = self.fixed.copy()
            t[free] = np.linalg.solve(g[np.ix_(free, free)], (self.heat - surroundings)[free])
            return np.zeros(1), t[None], t
        # Parts without capacity follow the others, so they are taken out of the equations first. The
        # rest is C T' = b - K T, which its own vibration modes solve exactly while b stays the same.
        slow, quick = free[self.capacity[free] > 0], free[self.capacity[free] == 0]
        follow = np.linalg.solve(g[np.ix_(quick, quick)], g[np.ix_(quick, slow)])
        root = np.sqrt(self.capacity[slow])
        rate, mode = np.linalg.eigh((g[np.ix_(slow, slow)] - g[np.ix_(slow, quick)] @ follow) / np.outer(root, root))
        rate = np.maximum(rate, 0)
        still = np.where(rate > 1e-12, rate, 1.0)
        now, moments, rows, total = mode.T @ (root * self.start[slow]), [], [], np.zeros(len(self.heat))
        for a, b, heat in self.pieces():
            given = heat - surroundings
            jump = np.linalg.solve(g[np.ix_(quick, quick)], given[quick])
            push = mode.T @ ((given[slow] - g[np.ix_(slow, quick)] @ jump) / root)
            grid = np.linspace(0, self.seconds, STEPS + 1)
            t = np.r_[0.0, grid[(grid > a) & (grid < b)] - a, b - a][:, None]
            fade = np.exp(-rate * t)
            reach = np.where(rate > 1e-12, (1 - fade) / still, t)
            sums = np.where(rate > 1e-12, (t - reach) / still, t * t / 2)
            y, area = now * fade + push * reach, now * reach[-1] + push * sums[-1]
            at = np.tile(np.where(held, self.fixed, 0.0), (len(t), 1))
            at[:, slow] = y @ mode.T / root
            at[:, quick] = jump - at[:, slow] @ follow.T
            whole = np.where(held, self.fixed, 0.0) * (b - a)
            whole[slow] = mode @ area / root
            whole[quick] = jump * (b - a) - follow @ whole[slow]
            now = y[-1]
            moments.append(t[:, 0] + a)
            rows.append(at)
            total += whole
        return np.concatenate(moments), np.vstack(rows), total / self.seconds


def by_cost(costs: list[float], clash: list[set[int]]) -> Iterator[tuple[float, tuple[int, ...]]]:
    """Every set of changes that fit together, the cheapest first."""
    order = sorted(range(len(costs)), key=lambda i: (costs[i], i))
    heap: list[tuple[float, tuple[int, ...]]] = [(0.0, ())]
    while heap:
        cost, ranks = heapq.heappop(heap)
        chosen = tuple(order[r] for r in ranks)
        if not any(b in clash[a] for a in chosen for b in chosen):
            yield cost, chosen
        # Each set comes from one other: add the next change, or put it in place of the last.
        if (step := ranks[-1] + 1 if ranks else 0) < len(order):
            heapq.heappush(heap, (cost + costs[order[step]], (*ranks, step)))
            if ranks:
                heapq.heappush(heap, (cost + costs[order[step]] - costs[order[ranks[-1]]], (*ranks[:-1], step)))
