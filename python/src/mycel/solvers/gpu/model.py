"""Jobs on servers over time. Time is counted in slots, and a server is paid for
every slot in which something runs on it."""

from __future__ import annotations

import math
import random
import time
from collections import defaultdict
from dataclasses import dataclass, replace

import numpy as np

from mycel.compute import LinearModel


@dataclass(frozen=True)
class Kind:
    name: str
    gpus: int
    price: float  # per slot
    count: int


@dataclass(frozen=True)
class Job:
    name: str
    gpus: int
    earliest: int
    deadline: int
    slots: tuple[int, ...]  # on each kind of server, 0 where it cannot run


Spot = tuple[int, int, int]  # kind of server, its number, first slot


def starts(job: Job, k: int) -> range:
    return range(job.earliest, job.deadline - job.slots[k] + 1) if job.slots[k] else range(0)


def joint(jobs: list[Job], kinds: list[Kind], cost: bool = True) -> tuple[LinearModel, dict[int, tuple[Job, int, int]]]:
    """All servers of a kind taken together as one pool of GPUs. No real plan
    can cost less than the best one here, and equal jobs count as one."""
    model, same, of = LinearModel(), defaultdict(int), {}
    for j in jobs:
        same[replace(j, name="")] += 1
    ends = max(j.deadline for j in jobs)
    on = [[model.var(0, k.count, k.price if cost else 0) for _ in range(ends)] for k in kinds]
    busy: dict[tuple[int, int], dict[int, float]] = defaultdict(dict)
    large: dict[tuple[int, int], dict[int, float]] = defaultdict(dict)
    for j, n in same.items():
        mine = {}
        for k, kind in enumerate(kinds):
            for t in starts(j, k):
                x = model.var(0, n)
                of[x], mine[x] = (j, k, t), 1.0
                for u in range(t, t + j.slots[k]):
                    busy[k, u][x] = j.gpus
                    if 2 * j.gpus > kind.gpus:
                        large[k, u][x] = 1.0  # two of these never share a server
        model.add(mine, n, n)
    for (k, u), terms in busy.items():
        model.add({**terms, on[k][u]: -kinds[k].gpus}, high=0)
        if (k, u) in large:
            model.add({**large[k, u], on[k][u]: -1.0}, high=0)
    return model, of


class Plan:
    def __init__(self, jobs: list[Job], kinds: list[Kind]):
        self.jobs, self.kinds, self.at = jobs, kinds, {}
        self.ends = max(j.deadline for j in jobs)
        self.used: list[list[np.ndarray]] = [[] for _ in kinds]

    @property
    def cost(self) -> float:
        return sum(k.price * sum(int((u > 0).sum()) for u in servers) for k, servers in zip(self.kinds, self.used))

    def put(self, i: int, spot: Spot, sign: int = 1) -> None:
        k, s, t = spot
        while len(self.used[k]) <= s:
            self.used[k].append(np.zeros(self.ends, dtype=int))
        self.used[k][s][t : t + self.jobs[i].slots[k]] += sign * self.jobs[i].gpus
        self.at[i] = spot

    def cheapest(self, i: int, only: tuple[int, int] | None = None) -> tuple[float, Spot] | None:
        """Where one more job adds least to the bill, and the earliest such time."""
        job, best = self.jobs[i], None
        for k, kind in enumerate(self.kinds):
            window = starts(job, k)
            if not window or (only and only[0] != k):
                continue
            first, last, d = window[0], window[-1] + 1, job.slots[k]
            if only:
                first, last = only[1], only[1] + 1
            for s in range(min(kind.count, len(self.used[k]) + 1)):
                u = self.used[k][s] if s < len(self.used[k]) else np.zeros(self.ends, dtype=int)
                view = np.lib.stride_tricks.sliding_window_view(u, d)[first:last]
                extra = np.where(view.max(axis=1) <= kind.gpus - job.gpus, (view == 0).sum(axis=1) * kind.price, np.inf)
                t = int(extra.argmin())
                if math.isfinite(extra[t]) and (best is None or (extra[t], first + t) < (best[0] - 1e-9, best[1][2])):
                    best = float(extra[t]), (k, s, first + t)
        return best

    def improve(self) -> Plan:
        """Moves one job at a time for as long as that saves money or time."""
        moved = True
        while moved:
            moved = False
            for i in sorted(self.at, key=lambda i: (self.at[i][2], i)):
                old = self.at[i]
                k, s, t = old
                self.put(i, old, -1)
                saved = int((self.used[k][s][t : t + self.jobs[i].slots[k]] == 0).sum()) * self.kinds[k].price
                found = self.cheapest(i)
                better = found is not None and (found[0] < saved - 1e-9 or (found[0] < saved + 1e-9 and found[1][2] < t))
                self.put(i, found[1] if better else old)
                moved |= better
        return self


    def rebuild(self, luck: random.Random, rounds: int, seconds: float) -> Plan:
        """Takes some jobs out, often neighbors, and puts them back in another
        order. Keeps what is not dearer (ruin and recreate)."""
        ends, best, n = time.monotonic() + seconds, self.cost, len(self.jobs)
        for _ in range(rounds):
            if time.monotonic() > ends:
                break
            before = dict(self.at)
            size = luck.randint(2, max(2, min(8, n)))
            if luck.random() < 0.5:
                out = luck.sample(range(n), min(size, n))
            else:
                k, _, t = self.at[luck.randrange(n)]
                out = sorted(range(n), key=lambda i: (self.at[i][0] != k, abs(self.at[i][2] - t), i))[:size]
            for i in out:
                self.put(i, before[i], -1)
            order = luck.choice([lambda i: -self.jobs[i].gpus * max(self.jobs[i].slots), lambda i: self.jobs[i].deadline, lambda i: luck.random()])
            placed = []
            for i in sorted(out, key=order):
                if (found := self.cheapest(i)) is None:
                    break
                self.put(i, found[1])
                placed.append(i)
            now = self.cost if len(placed) == len(out) else math.inf
            if now <= best + 1e-9:
                best = now
                continue
            for i in placed:
                self.put(i, self.at[i], -1)
            for i in out:
                self.put(i, before[i])
        return self


def greedy(jobs: list[Job], kinds: list[Kind]) -> tuple[Plan, list[int]]:
    """The most urgent job first. Gives the jobs that found no place too."""
    plan, left = Plan(jobs, kinds), []
    for i in sorted(range(len(jobs)), key=lambda i: (jobs[i].deadline, i)):
        if found := plan.cheapest(i):
            plan.put(i, found[1])
        else:
            left.append(i)
    return plan, left


def spread(jobs: list[Job], kinds: list[Kind], chosen: list[tuple[Job, int, int]]) -> Plan | None:
    """Gives the jobs of the joint plan their own servers, if they fit."""
    plan, names = Plan(jobs, kinds), defaultdict(list)
    for i, j in enumerate(jobs):
        names[replace(j, name="")].append(i)
    for job, k, t in sorted(chosen, key=lambda c: (c[2], -c[0].gpus, -c[0].slots[c[1]])):
        i = names[job].pop(0)
        found = plan.cheapest(i, (k, t)) or plan.cheapest(i)
        if found is None:
            return None
        plan.put(i, found[1])
    return plan


def exact(jobs: list[Job], kinds: list[Kind], servers: list[int], below: float, seconds: float) -> tuple[str, Plan | None]:
    """Every server by itself. Looks only for a plan that costs less than `below`."""
    model, of, on = LinearModel(), {}, {}
    ends = max(j.deadline for j in jobs)
    for k, kind in enumerate(kinds):
        for s in range(servers[k]):
            for u in range(ends):
                on[k, s, u] = model.var(0, 1, kind.price)
            if s:  # equal servers in order of their hours, or each plan would count many times
                model.add({on[k, s - 1, u]: 1.0 for u in range(ends)} | {on[k, s, u]: -1.0 for u in range(ends)}, low=0)
    busy: dict[tuple[int, int, int], dict[int, float]] = defaultdict(dict)
    for i, j in enumerate(jobs):
        mine = {}
        for k in range(len(kinds)):
            for t in starts(j, k):
                for s in range(servers[k]):
                    x = model.var()
                    of[x], mine[x] = (i, (k, s, t)), 1.0
                    for u in range(t, t + j.slots[k]):
                        busy[k, s, u][x] = j.gpus
        model.add(mine, 1, 1)
    for (k, s, u), terms in busy.items():
        model.add({**terms, on[k, s, u]: -kinds[k].gpus}, high=0)
    model.add({v: c for v, c in enumerate(model.cost) if c}, high=below)
    found = model.solve(seconds=seconds)
    if not found.values:
        return found.status, None
    plan = Plan(jobs, kinds)
    for x, spot in of.items():
        if found.values[x] > 0.5:
            plan.put(*spot)
    return found.status, plan
