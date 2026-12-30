"""Moves of systems over weeks. What has to move together is one unit here."""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field

from mycel.compute import INF, LinearModel


STARTS = 6


@dataclass
class Unit:
    names: list[str]
    work: dict[str, float]  # team -> days
    loads: dict[str, float]  # what counts against each limit on a wave


@dataclass
class Case:
    units: list[Unit]
    first: list[tuple[int, int]]  # the first moves before the second, or with it
    links: list[tuple[int, int, float]]  # and what a week of a bridge between them costs
    capacity: dict[str, float]  # team -> days a week
    most: dict[str, float]  # limits on one wave
    open: list[bool] = field(default_factory=list)  # for each week, whether anything may move
    settle: int = 2


def cost(case: Case, at: list[int]) -> float:
    return math.fsum(c * abs(at[a] - at[b]) for a, b, c in case.links)


def solve(case: Case, seconds: float, fixed: dict[int, int] | None = None, below: float = INF, soonest: bool = False) -> tuple[str, list[int] | None, float]:
    """The weeks with the least bridging, or with the earliest end when `soonest`.
    Units in `fixed` stay in their week."""
    m, weeks, fixed = LinearModel(), range(len(case.open)), fixed or {}
    moved = []  # whether a unit has moved by the end of a week
    for i in range(len(case.units)):
        moved.append([m.var(int(t >= fixed[i]) if i in fixed else int(t == weeks[-1]), int(t >= fixed[i]) if i in fixed else 1) for t in weeks])
    wave = [m.var(0, int(case.open[t])) for t in weeks]
    now = lambda i, t: {moved[i][t]: 1.0} | ({moved[i][t - 1]: -1.0} if t else {})  # noqa: E731
    for i in range(len(case.units)):
        for t in weeks:
            m.add(now(i, t), low=0)
            m.add({**now(i, t), wave[t]: -1.0}, high=0)
    for t in weeks:
        if case.settle > 1:
            m.add({w: 1.0 for w in wave[t : t + case.settle]}, high=1)
        for name, most in case.most.items():
            terms: dict[int, float] = {wave[t]: -most}
            for i, u in enumerate(case.units):
                for v, sign in now(i, t).items():
                    terms[v] = sign * u.loads[name]
            m.add(terms, high=0)
        for team, days in case.capacity.items():
            m.add({moved[i][t]: u.work[team] for i, u in enumerate(case.units) if u.work.get(team)}, high=days * (t + 1))
        for a, b in case.first:
            m.add({moved[b][t]: 1.0, moved[a][t]: -1.0}, high=0)
    if soonest:
        for t in weeks:  # a week counts until everything has moved
            late = m.var(cost=1, integer=False)
            for i in range(len(case.units)):
                m.add({late: 1.0, moved[i][t]: 1.0}, low=1)
    bridged: dict[int, float] = {}
    for a, b, c in case.links:
        for t in weeks:
            apart = m.var(0, 1, 0 if soonest else c, integer=False)
            bridged[apart] = c
            m.add({apart: 1.0, moved[a][t]: -1.0, moved[b][t]: 1.0}, low=0)
            m.add({apart: 1.0, moved[a][t]: 1.0, moved[b][t]: -1.0}, low=0)
    if below < INF and bridged:
        m.add(bridged, high=below)
    for name, most in case.most.items():  # the waves there have to be, which the relaxed problem does not see
        if most:
            m.add({w: 1.0 for w in wave}, low=math.ceil(sum(u.loads[name] for u in case.units) / most - 1e-9))
    found = m.solve(seconds=seconds)
    if not found.values:
        return found.status, None, found.bound or 0.0
    return found.status, [next(t for t in weeks if found.values[moved[i][t]] > 0.5) for i in range(len(case.units))], found.bound or 0.0


def fill(case: Case) -> list[int] | None:
    """By hand: week after week, whatever is ready and fits, in the order of the file."""
    at: dict[int, int] = {}
    last = -case.settle
    for t, free in enumerate(case.open):
        if not free or t < last + case.settle:
            continue
        load, again = dict.fromkeys(case.most, 0.0), True
        while again:
            again = False
            for i, u in enumerate(case.units):
                if i in at or any(b == i and a not in at for a, b in case.first):
                    continue
                work = {team: sum(case.units[j].work.get(team, 0.0) for j in [*at, i]) for team in u.work}
                if all(load[k] + u.loads[k] <= most + 1e-9 for k, most in case.most.items()) and all(n <= case.capacity[team] * (t + 1) + 1e-9 for team, n in work.items()):
                    at[i], last, again = t, t, True
                    load = {k: n + u.loads[k] for k, n in load.items()}
        if len(at) == len(case.units):
            return [at[i] for i in range(len(case.units))]
    return None


def valid(case: Case, at: list[int]) -> bool:
    waves = sorted(set(at))
    if any(b - a < case.settle for a, b in zip(waves, waves[1:])) or not all(case.open[t] for t in waves) or any(at[a] > at[b] for a, b in case.first):
        return False
    for t in waves:
        if any(sum(u.loads[k] for u, w in zip(case.units, at) if w == t) > most + 1e-9 for k, most in case.most.items()):
            return False
        if any(sum(u.work.get(team, 0.0) for u, w in zip(case.units, at) if w <= t) > days * (t + 1) + 1e-9 for team, days in case.capacity.items()):
            return False
    return True


def polish(case: Case, at: list[int]) -> list[int]:
    """Moves one unit or exchanges two for as long as that saves bridging."""
    weeks, best, again = [t for t, free in enumerate(case.open) if free], cost(case, at), True
    while again:
        again = False
        tries = [{i: t} for i in range(len(at)) for t in weeks] + [{i: at[j], j: at[i]} for i in range(len(at)) for j in range(i) if at[i] != at[j]]
        for change in tries:
            other = [change.get(i, t) for i, t in enumerate(at)]
            if cost(case, other) < best - 1e-9 and valid(case, other):
                at, best, again = other, cost(case, other), True
                break
    return at


def improve(case: Case, at: list[int], rounds: int, seconds: float, seed: int) -> list[int]:
    """Moves a unit, exchanges two or shifts a wave at random, and takes a worse
    plan ever more rarely (simulated annealing). Starts again from the best."""
    luck, ends, n = random.Random(seed), time.monotonic() + seconds, len(at)
    weeks, links = [t for t, free in enumerate(case.open) if free], case.links or [(0, 0, 1.0)]
    best, least = at, cost(case, at)
    heat = max(c for _, _, c in links) * 3 * case.settle
    for start in range(STARTS):
        now, price = best, least
        for r in range(rounds):
            if r % 256 == 0 and time.monotonic() > ends:
                return polish(case, best)
            kind, i, other = luck.random(), luck.randrange(n), now.copy()
            if kind < 0.45:
                other[i] = luck.choice(now if luck.random() < 0.8 else weeks)
            elif kind < 0.75:
                j = luck.randrange(n)
                other[i], other[j] = now[j], now[i]
            elif kind < 0.9:  # a unit goes where one that it is linked with is
                a, b, _ = luck.choice(links)
                other[a] = now[b]
            else:
                to = luck.choice(weeks)
                other = [to if t == now[i] else t for t in now]
            if other == now:
                continue
            new = cost(case, other)
            if (new <= price or luck.random() < math.exp((price - new) / (heat * (1 - r / rounds) ** 2 + 1e-9))) and valid(case, other):
                now, price = other, new
                if price < least - 1e-9:
                    best, least = now, price
    return polish(case, best)
