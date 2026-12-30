"""The plan as one linear program: tons on every road in every period, per item."""

from __future__ import annotations

from dataclasses import dataclass, field

DRIVE = 1e-4  # what an hour of a truck weighs against a ton that waits one period


@dataclass
class Net:
    places: list[str]
    roads: list[tuple[int, int, float, float, int]]  # two ends, hours, tons per period, first period it is open
    stock: dict[tuple[int, str], list[float]]  # by depot and item, what has arrived up to each period
    need: dict[tuple[int, str], list[float]]  # by place and item, what is needed up to each period
    weight: dict[tuple[int, str], float]
    periods: int
    load: float
    hours: float | None
    least: float | None


@dataclass
class Found:
    status: str
    cost: float = 0.0
    trips: list[tuple[int, str, list[int], float]] = field(default_factory=list)  # period, item, roads as numbers with the way first, tons
    prices: dict = field(default_factory=dict)
    value: float = 0.0


def solve(net: Net, goal: str = "waiting") -> Found:
    """The least waiting. With `share` as the goal the largest lowest share, with `hours` the fewest truck hours that keep it."""
    import numpy as np
    from scipy.optimize import linprog
    from scipy.sparse import csr_matrix

    items, span = sorted({i for _, i in net.need}), range(net.periods)
    cost, top, index = [], [], {}

    def var(key: tuple, price: float = 0.0, high: float | None = None) -> None:
        index[key] = len(cost)
        cost.append(price)
        top.append(high)

    waiting = goal == "waiting"
    var("goal", {"share": -1.0, "hours": 1.0}.get(goal, 0.0), 1.0 if goal == "share" else None)
    for i in items:
        for t in span:
            for r, (_, _, hours, _, opens) in enumerate(net.roads):
                if opens <= t:
                    for way in (0, 1):
                        var(("road", i, t, r, way), DRIVE * 2 * hours / net.load if waiting else 0.0)
            for d, item in net.stock:
                if item == i:
                    var(("ship", i, t, d))
            for p, item in net.need:
                if item == i:
                    var(("get", i, t, p))
                    var(("lack", i, t, p), net.weight[p, i] if waiting else 0.0)
    rows, limit, names, even, right = [], [], [], [], []

    def most(name: tuple, terms: dict[int, float], high: float) -> None:
        rows.append(terms)
        limit.append(high)
        names.append(name)

    flows: dict[tuple, dict[int, float]] = {(i, t, n): {} for i in items for t in span for n in range(len(net.places))}
    trucks, full = {t: {} for t in span}, {(r, t): {} for r in range(len(net.roads)) for t in span}
    for key, j in index.items():
        if key[0] == "road":
            _, i, t, r, way = key
            a, b = net.roads[r][:2] if way == 0 else net.roads[r][1::-1]
            flows[i, t, a][j], flows[i, t, b][j] = -1.0, 1.0
            trucks[t][j] = 2 * net.roads[r][2] / net.load
            full[r, t][j] = 1.0
        elif key[0] in ("ship", "get"):
            flows[key[1:]][j] = 1.0 if key[0] == "ship" else -1.0
    for terms in flows.values():
        if terms:
            even.append(terms)
            right.append(0.0)
    for (d, i), have in net.stock.items():
        if i in items:
            for t in span:
                most(("stock", d, i, t), {index["ship", i, u, d]: 1.0 for u in range(t + 1)}, have[t])
    for (p, i), want in net.need.items():
        for t in span:
            got = {index["get", i, u, p]: 1.0 for u in range(t + 1)}
            most(("early", p, i, t), got, want[t])
            most(("lack", p, i, t), {**{j: -1.0 for j in got}, index["lack", i, t, p]: -1.0}, -want[t])
        if net.least is not None or goal == "share":
            got = {index["get", i, u, p]: -1.0 for u in span}
            most(("least", p, i), {**got, 0: want[-1]} if goal == "share" else got, 0.0 if goal == "share" else -net.least * want[-1])
    for t in span:
        if goal == "hours":
            most(("hours", t), {**trucks[t], 0: -1.0}, 0.0)
        elif net.hours is not None:
            most(("hours", t), trucks[t], net.hours)
        for r, road in enumerate(net.roads):
            if road[3] < float("inf") and full[r, t]:
                most(("road", r, t), full[r, t], road[3])

    def matrix(table: list[dict[int, float]]):
        at = [(n, j, v) for n, terms in enumerate(table) for j, v in terms.items()]
        return csr_matrix(([v for _, _, v in at], ([n for n, _, _ in at], [j for _, j, _ in at])), shape=(len(table), len(cost)))

    said = linprog(cost, A_ub=matrix(rows), b_ub=limit, A_eq=matrix(even), b_eq=right, bounds=[(0, h) for h in top], method="highs")
    if said.status != 0:
        return Found("infeasible" if said.status == 2 else "unknown")
    if not waiting:
        return Found("optimal", value=float(said.x[0]))
    x, trips = said.x, []
    for i in items:
        for t in span:
            left = {(r, way): float(x[index["road", i, t, r, way]]) for r in range(len(net.roads)) for way in (0, 1) if ("road", i, t, r, way) in index}
            ship = {d: float(x[index["ship", i, t, d]]) for d, item in net.stock if item == i}
            for p, want in ((p, float(x[index["get", i, t, p]])) for p, item in net.need if item == i):
                # Follow the tons back from the place to a depot, along the roads that carry some.
                while want > 1e-7:
                    at, back, amount = p, [], want
                    while ship.get(at, 0.0) <= 1e-9:
                        step = max(((v, s) for s, v in left.items() if net.roads[s[0]][1 - s[1]] == at), default=(0.0, None))
                        if step[0] <= 1e-9 or len(back) > len(net.places):
                            break
                        back.append(step[1])
                        amount, at = min(amount, step[0]), net.roads[step[1][0]][step[1][1]]
                    if ship.get(at, 0.0) <= 1e-9:
                        break
                    amount = min(amount, ship[at])
                    ship[at] -= amount
                    for s in back:
                        left[s] -= amount
                    want -= amount
                    trips.append((t, i, [at, *(net.roads[r][1 - way] for r, way in back[::-1])], amount))
    prices = {name: -float(v) for name, v in zip(names, np.minimum(said.ineqlin.marginals, 0.0)) if v < -1e-12 and name[0] not in ("early", "lack")}
    return Found("optimal", float(said.fun), trips, prices)
