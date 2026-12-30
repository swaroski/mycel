"""Buses per hour for each line. A search over the lines finds a plan, and an integer
program gives a floor under every plan."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class Net:
    demand: np.ndarray  # passengers per hour of each pair of stops
    pair: np.ndarray  # the pair each way belongs to, in rising order
    minutes: np.ndarray  # riding and changing on each way
    first: np.ndarray  # its line, and the one after a change or -1
    second: np.ndarray
    legs: np.ndarray  # for each way, where its first ride starts and ends among the stretches, and its second
    line: np.ndarray  # the line of each stretch
    buses: np.ndarray  # lines by choices, how many buses each frequency takes
    rate: list[float]  # the frequencies to choose from
    fleet: int
    room: float  # passengers per bus that count as full
    lost: float  # minutes that count for somebody who does not ride

    def __post_init__(self):
        self.has, self.start = np.unique(self.pair, return_index=True)


def ride(net: Net, pick: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]:
    """Everybody takes the quickest way at these frequencies. Gives the minutes of all, the way each pair
    takes or -1, and the passengers on each stretch."""
    rate = np.array(net.rate)[pick]
    wait = np.divide(30.0, rate, out=np.full(len(rate), 1e9), where=rate > 0)
    cost = net.minutes + wait[net.first] + np.where(net.second >= 0, wait[net.second], 0.0)
    best = np.full(len(net.demand), np.inf)
    best[net.has] = np.minimum.reduceat(cost, net.start)
    tied = np.flatnonzero(cost <= best[net.pair] + 1e-9)[::-1]
    way = np.full(len(net.demand), -1)
    way[net.pair[tied]] = tied  # the first of those that tie
    way = np.where(best <= net.lost + 1e-9, way, -1)
    total = float((net.demand * np.minimum(best, net.lost)).sum())
    n, legs = net.demand[way >= 0], net.legs[way[way >= 0]]
    more = lambda k: np.bincount(legs[:, k], n, len(net.line) + 1)  # noqa: E731
    return total, way, np.cumsum(more(0) - more(1) + more(2) - more(3))[:-1]


def excess(net: Net, pick: np.ndarray, load: np.ndarray) -> float:
    """Passengers above what the buses hold, over all stretches."""
    return float(np.maximum(0.0, load - net.room * np.array(net.rate)[pick][net.line] - 1e-6).sum())


def fleet(net: Net, pick: np.ndarray) -> int:
    return int(net.buses[np.arange(len(pick)), pick].sum())


def improve(net: Net, pick: np.ndarray, ends, luck) -> tuple[np.ndarray, float, float]:
    """Changes one line or two at a time while it helps. Starts again from shaken plans, and keeps the best."""
    lines, choices = net.buses.shape

    def value(p: np.ndarray) -> tuple[float, float]:
        total, _, load = ride(net, p)
        return excess(net, p, load), total

    ones = [(a, i, -1, 0) for a in range(lines) for i in range(choices)]
    twos = [(a, i, b, j) for a in range(lines) for b in range(lines) if a != b for i in (1, 2) for j in (-1, -2)]

    def descend(p: np.ndarray) -> tuple[np.ndarray, tuple[float, float]]:
        now, better = value(p), True
        while better:
            better = False
            for moves in (ones, twos):
                for m in luck.permutation(len(moves)):
                    if ends():
                        return p, now
                    a, i, b, j = moves[m]
                    q = p.copy()
                    q[a] = i if b < 0 else q[a] + i
                    if b >= 0:
                        q[b] += j
                    if q[a] < choices and q[b] >= 0 and fleet(net, q) <= net.fleet and (v := value(q)) < (now[0], now[1] - 1e-7):
                        p, now, better = q, v, True
        return p, now

    best, score = descend(pick)
    for _ in range(12):
        if ends():
            break
        p = best.copy()
        for a in luck.choice(lines, min(lines, 3), replace=False):
            p[a] = luck.integers(choices)
        while fleet(net, p) > net.fleet:
            a = int(np.argmax(net.buses[np.arange(lines), p]))
            if p[a] == 0:
                break
            p[a] -= 1
        if fleet(net, p) <= net.fleet:
            p, v = descend(p)
            if v < (score[0], score[1] - 1e-7):
                best, score = p, v
    return best, score[0], score[1]


def floor(net: Net, seconds: float) -> tuple[np.ndarray | None, float]:
    """The best plan if passengers could be sent any way, which no real plan can beat."""
    from mycel.compute import LinearModel

    m = LinearModel()
    lines, choices = net.buses.shape
    y = [[m.var() for _ in range(choices)] for _ in range(lines)]
    for row in y:
        m.add({v: 1.0 for v in row}, 1, 1)
    m.add({y[a][k]: float(net.buses[a, k]) for a in range(lines) for k in range(choices)}, high=float(net.fleet))
    stretch: list[dict[int, float]] = [{y[a][k]: -net.room * r for k, r in enumerate(net.rate) if r} for a in net.line]
    for p, n in enumerate(net.demand):
        ways = np.flatnonzero((net.pair == p) & (net.minutes < net.lost))
        if not len(ways) or not n:
            continue
        x = {int(w): m.var(cost=float(n * net.minutes[w]), integer=False) for w in ways}
        m.add({**{v: 1.0 for v in x.values()}, m.var(cost=float(n * net.lost), integer=False): 1.0}, 1, 1)
        for a in sorted({int(b) for w in ways for b in (net.first[w], net.second[w]) if b >= 0}):
            share = {}
            for k, r in enumerate(net.rate):
                if r:
                    share[m.var(cost=float(n * 30 / r), integer=False)] = -1.0
                    m.add({len(m.cost) - 1: 1.0, y[a][k]: -1.0}, high=0)
            m.add({**{x[int(w)]: 1.0 for w in ways if a in (net.first[w], net.second[w])}, **share}, 0, 0)
        for w, v in x.items():
            for s in (*range(*net.legs[w, :2]), *range(*net.legs[w, 2:])):
                stretch[s][v] = float(n)
    for terms in stretch:
        m.add(terms, high=0)
    alone = float(sum(n * net.lost for p, n in enumerate(net.demand) if not ((net.pair == p) & (net.minutes < net.lost)).any()))
    found = m.solve(seconds=seconds, gap=1e-6)
    pick = np.array([max(range(choices), key=lambda k: found.values[row[k]]) for row in y]) if found.values else None
    # With every line as often as can be, nobody can be quicker. That holds without the program.
    easy = ride(net, np.full(lines, choices - 1))[0]
    return pick, max(easy, (found.bound if found.bound is not None else 0.0) + alone)
