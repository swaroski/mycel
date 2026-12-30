"""Where traffic goes when every driver takes the quickest way, and queues
grow with the traffic. This is Wardrop's user equilibrium, found with the
conjugate Frank-Wolfe method of Mitradjieva and Lindberg (2013)."""

from __future__ import annotations

import time
from dataclasses import dataclass, replace

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra


@dataclass
class Network:
    tail: np.ndarray
    head: np.ndarray
    free: np.ndarray
    capacity: np.ndarray
    b: np.ndarray
    power: np.ndarray
    nodes: int
    origins: np.ndarray  # the node of each row of `trips`
    trips: np.ndarray  # origins x nodes

    def widened(self, more: np.ndarray) -> Network:
        return replace(self, capacity=self.capacity + more)

    def minutes(self, flow: np.ndarray) -> np.ndarray:
        return self.free * (1 + self.b * (flow / self.capacity) ** self.power)

    def objective(self, flow: np.ndarray) -> float:
        """What the equilibrium minimizes: the area under every road's curve."""
        return float((self.free * flow * (1 + self.b / (self.power + 1) * (flow / self.capacity) ** self.power)).sum())

    def slope(self, flow: np.ndarray) -> np.ndarray:
        with np.errstate(divide="ignore", invalid="ignore"):
            s = self.free * self.b * self.power * (flow / self.capacity) ** (self.power - 1) / self.capacity
        return np.nan_to_num(s, posinf=1e12)

    def quickest(self, minutes: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Minutes from each origin to each node, and the flow on every road
        when everybody takes the quickest way."""
        # Of two roads between the same places, the quicker one counts.
        cost = np.maximum(minutes, 1e-9)
        order = np.lexsort((cost, self.head, self.tail))
        pair = self.tail[order] * self.nodes + self.head[order]
        roads = order[np.r_[True, pair[1:] != pair[:-1]]]
        pairs = self.tail[roads] * self.nodes + self.head[roads]
        graph = csr_matrix((cost[roads], (self.tail[roads], self.head[roads])), shape=(self.nodes, self.nodes))
        away, before = dijkstra(graph, indices=self.origins, return_predecessors=True)
        flow, load, row = np.zeros(len(self.tail)), self.trips.copy(), np.arange(len(self.origins))
        # From the farthest node inward, each hands its traffic to the one before it.
        far = np.argsort(np.where(np.isfinite(away), away, -1.0), axis=1)[:, ::-1]
        for node in far.T:
            back = before[row, node]
            on = (back >= 0) & (load[row, node] > 0)
            if on.any():
                r, n, p = row[on], node[on], back[on]
                load[r, p] += load[r, n]
                np.add.at(flow, roads[np.searchsorted(pairs, p.astype(np.int64) * self.nodes + n)], load[r, n])
        return away, flow

    def shortest_total(self, away: np.ndarray) -> float:
        on = self.trips > 0
        return float((away[on] * self.trips[on]).sum())


@dataclass
class Balance:
    flow: np.ndarray
    gap: float  # share of all travel time that drivers could still save by switching


def step(net: Network, flow: np.ndarray, way: np.ndarray) -> float:
    """How far to go along `way` for the lowest objective."""
    if float((net.minutes(flow + way) * way).sum()) <= 0:
        return 1.0
    low, high = 0.0, 1.0
    for _ in range(40):
        middle = (low + high) / 2
        if float((net.minutes(flow + middle * way) * way).sum()) > 0:
            high = middle
        else:
            low = middle
    return low


def balance(net: Network, seconds: float, target: float = 1e-5, start: np.ndarray | None = None) -> Balance:
    until = time.perf_counter() + seconds
    # On a small network it goes on well past the target, since a hundredth of a
    # percent can be a large part of what one road saves. The number of rounds is
    # fixed, so that every run ends at the same flows.
    more = 20_000 // len(net.free)
    flow = net.quickest(net.free)[1] if start is None else start
    old: np.ndarray | None = None
    best = Balance(flow, np.inf)
    while True:
        minutes = net.minutes(flow)
        away, aim = net.quickest(minutes)
        spent = float((minutes * flow).sum())
        gap = (spent - net.shortest_total(away)) / spent if spent else 0.0
        if gap < best.gap:
            best = Balance(flow, max(0.0, gap))
        more -= best.gap <= target
        if gap <= target / 1000 or more < 0 or time.perf_counter() > until:
            return best
        if old is not None:
            # Keeps the new direction conjugate to the last one, so the steps do not zigzag.
            s, last, now = net.slope(flow), old - flow, aim - flow
            down = float((last * s * (now - last)).sum())
            share = float((last * s * now).sum()) / down if down else 0.0
            share = min(0.99, max(0.0, share))
            aim = share * old + (1 - share) * aim
        way = aim - flow
        if float((minutes * way).sum()) >= 0:
            old = None
            aim = net.quickest(minutes)[1]
            way = aim - flow
        flow, old = flow + step(net, flow, way) * way, aim
