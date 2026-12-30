from __future__ import annotations

import heapq
from dataclasses import dataclass
from typing import TYPE_CHECKING

from . import skill

if TYPE_CHECKING:
    import numpy as np


@dataclass
class Traffic:
    trips: float
    vehicle_hours: float
    queueing: np.ndarray  # hours lost in the queue at the end of each road
    longest: np.ndarray  # vehicles in that queue when it was longest
    cleared: float  # the minute in which the last one arrived


@skill("simulation.traffic", "1.0.0")
def traffic(tail: np.ndarray, head: np.ndarray, minutes: np.ndarray, capacity: np.ndarray, trips: list[tuple[int, int, float]], period: float, seed: int = 0, most: int = 20_000) -> Traffic:
    """Drives vehicles one by one over a road network. They leave spread over
    the period, take the way that is quickest with the queues of that minute,
    and wait at the end of a road that lets out only so many. `capacity` is per
    period. With more than `most` trips, each vehicle stands for several."""
    import numpy as np
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import dijkstra

    pick, nodes = np.random.default_rng(seed), int(max(tail.max(), head.max())) + 1
    each = max(1.0, sum(n for _, _, n in trips) / most)
    leaving = []
    for a, b, n in trips:
        whole = int(n / each)
        cars = whole + (pick.random() < n / each - whole)
        for t in (np.arange(cars) + pick.random(cars)) / max(1, cars) * period:
            leaving.append((float(t), a, b))
    leaving.sort()
    gap = each * period / capacity  # minutes between two that leave the same road
    free = np.zeros(len(tail))  # when the end of each road is next free
    wait, longest, spent, cleared = np.zeros(len(tail)), np.zeros(len(tail)), 0.0, 0.0
    events: list[tuple[float, int, int]] = []  # when a vehicle reaches the end of a road, which one, and how far on its way
    ways: list[list[int]] = []

    def run(until: float) -> None:
        nonlocal spent, cleared
        while events and events[0][0] < until:
            at, car, leg = heapq.heappop(events)
            road = ways[car][leg]
            out = max(at, free[road])
            free[road] = out + gap[road]
            wait[road] += out - at
            longest[road] = max(longest[road], (out - at) / gap[road])
            if leg + 1 < len(ways[car]):
                heapq.heappush(events, (out + minutes[ways[car][leg + 1]], car, leg + 1))
            else:
                spent += out - leaving[car][0]
                cleared = max(cleared, out)

    i = 0
    while i < len(leaving):
        now = float(int(leaving[i][0]))
        run(now)
        j = i
        while j < len(leaving) and leaving[j][0] < now + 1:
            j += 1
        cost = np.maximum(minutes + np.maximum(0.0, free - now - minutes), 1e-9)
        # Of two roads between the same places, the quicker one counts.
        order = np.lexsort((cost, head, tail))
        first = order[np.r_[True, (np.diff(tail[order]) != 0) | (np.diff(head[order]) != 0)]]
        road = {(int(tail[k]), int(head[k])): int(k) for k in first}
        starts = sorted({a for _, a, _ in leaving[i:j]})
        _, before = dijkstra(csr_matrix((cost[first], (tail[first], head[first])), shape=(nodes, nodes)), indices=starts, return_predecessors=True)
        row = {a: r for r, a in enumerate(starts)}
        for car in range(i, j):
            at, a, b = leaving[car]
            way = []
            while b != a:
                back = int(before[row[a], b])
                if back < 0:
                    raise ValueError("no road leads there")
                way.append(road[back, b])
                b = back
            ways.append(way[::-1])
            heapq.heappush(events, (at + minutes[ways[car][0]], car, 0))
        i = j
    run(float("inf"))
    return Traffic(len(leaving) * each, spent * each / 60, wait * each / 60, longest * each, cleared)
