"""Queueing theory for services that call each other. Waiting follows the M/M/c
queue, with Allen and Cunneen's correction for other spreads of the service time."""

from __future__ import annotations

import math
from dataclasses import dataclass

from mycel.compute import LinearModel


@dataclass
class Service:
    name: str
    time: float  # ms of work for one call
    spread: float  # standard deviation as a share of the average
    workers: int  # calls that one replica works on at once
    cost: float
    calls: list[tuple[int, float]]  # which other service, and how often for each call here


def queue(rate: float, s: Service, replicas: int) -> tuple[float, float, float]:
    """The share of time that workers are busy, the average wait and its mean square, in ms."""
    servers, load = replicas * s.workers, rate * s.time / 1000
    if load >= servers:
        return load / servers if servers else math.inf, math.inf, math.inf
    free = 1.0  # Erlang's loss formula, one server at a time, gives the chance that all are busy
    for k in range(1, servers + 1):
        free = load * free / (k + load * free)
    waits = free / (1 - load / servers * (1 - free))
    typical = s.time / (servers - load) * (1 + s.spread**2) / 2
    return load / servers, waits * typical, 2 * waits * typical**2


class Net:
    def __init__(self, services: list[Service], arrivals: dict[int, float]):
        self.services, self.arrivals = services, arrivals
        self.order = self._order()  # callers before those they call
        self.rates = [arrivals.get(i, 0.0) for i in range(len(services))]
        for i in self.order:
            for j, n in services[i].calls:
                self.rates[j] += self.rates[i] * n

    def _order(self) -> list[int]:
        left = [0] * len(self.services)
        for s in self.services:
            for j, _ in s.calls:
                left[j] += 1
        ready, out = [i for i, n in enumerate(left) if not n], []
        while ready:
            out.append(i := ready.pop())
            for j, _ in self.services[i].calls:
                left[j] -= 1
                if not left[j]:
                    ready.append(j)
        return out

    def visits(self, entry: int) -> list[float]:
        out = [0.0] * len(self.services)
        out[entry] = 1.0
        for i in self.order:
            for j, n in self.services[i].calls:
                out[j] += out[i] * n
        return out

    def latency(self, replicas: list[int], growth: float = 1.0) -> dict[int, tuple[float, float]]:
        """For each entry, the average and the 95% point of the time to an answer. The
        point comes from the gamma distribution with the same average and variance."""
        from scipy.stats import gamma

        mean, var = [0.0] * len(self.services), [0.0] * len(self.services)
        for i in reversed(self.order):
            s = self.services[i]
            _, wait, square = queue(self.rates[i] * growth, s, replicas[i])
            mean[i], var[i] = wait + s.time, square - wait**2 + (s.time * s.spread) ** 2 if math.isfinite(wait) else math.inf
            for j, n in s.calls:
                part = n - math.floor(n)
                mean[i] += n * mean[j]
                var[i] += n * var[j] + (part * (1 - part) * mean[j] ** 2 if part else 0.0)
        out = {}
        for e in self.arrivals:
            if not math.isfinite(mean[e]):
                out[e] = math.inf, math.inf
            else:
                out[e] = mean[e], float(gamma.ppf(0.95, mean[e] ** 2 / var[e], scale=var[e] / mean[e])) if var[e] > 0 else mean[e]
        return out

    def bare(self, entry: int, seed: int) -> tuple[float, float]:
        """What 95 of 100 requests stay under when nothing ever waits, from requests
        drawn at random: a low and a high estimate of it."""
        import numpy as np

        luck = np.random.default_rng(seed)
        count = int(min(20_000, 5_000_000 / sum(self.visits(entry))))

        def took(i: int, n: int) -> "np.ndarray":
            s = self.services[i]
            out = luck.gamma(1 / s.spread**2, s.time * s.spread**2, n) if s.spread else np.full(n, s.time)
            for j, often in s.calls:
                who = np.repeat(np.arange(n), math.floor(often) + (luck.random(n) < often % 1))
                out += np.bincount(who, took(j, len(who)), n)
            return out

        if count < 1000:
            return 0.0, math.inf
        times, off = np.sort(took(entry, count)), 3 * math.sqrt(count * 0.95 * 0.05)
        return float(times[int(0.95 * count - off)]), float(times[min(count - 1, int(0.95 * count + off))])


@dataclass
class Limits:
    average: float = math.inf
    p95: float = math.inf
    busy: float = 1.0
    replicas: int = 1  # of any service, at least


def least(net: Net, limits: Limits) -> list[int]:
    """The fewest replicas that keep every service from filling up."""
    out = []
    for s, rate in zip(net.services, net.rates):
        n = max(1, math.ceil(rate * s.time / 1000 / s.workers / limits.busy - 1e-9))
        out.append(max(limits.replicas, n + (rate * s.time / 1000 >= n * s.workers * (1 - 1e-9))))
    return out


def meets(net: Net, replicas: list[int], limits: Limits) -> bool:
    return all(a <= limits.average + 1e-9 and p <= limits.p95 + 1e-9 for a, p in net.latency(replicas).values())


def by_average(net: Net, limits: Limits, seconds: float) -> tuple[list[int] | None, bool]:
    """The cheapest replicas for a limit on the average, as an integer program."""
    m, pick, start = LinearModel(), [], least(net, limits)
    visits = {e: net.visits(e) for e in net.arrivals}
    terms: dict[int, dict[int, float]] = {e: {} for e in net.arrivals}
    for i, s in enumerate(net.services):
        mine, n = {}, start[i]
        while True:
            x = m.var(cost=s.cost * n)
            wait = queue(net.rates[i], s, n)[1]
            mine[x] = n
            for e in net.arrivals:
                terms[e][x] = visits[e][i] * (wait + s.time)
            if wait <= 1e-6 * s.time:
                break
            n += 1
        m.add(dict.fromkeys(mine, 1.0), 1, 1)
        pick.append(mine)
    if math.isfinite(limits.average):
        for e in net.arrivals:
            m.add(terms[e], high=limits.average)
    found = m.solve(seconds=seconds)
    if not found.values:
        return None, False
    return [next(n for x, n in mine.items() if found.values[x] > 0.5) for mine in pick], found.status == "optimal"


def by_search(net: Net, limits: Limits, start: list[int]) -> list[int] | None:
    """Adds the replica that shortens the wait most for its cost until the limits
    hold, then takes out and exchanges replicas while they still do."""
    now, floor = list(start), least(net, limits)
    over = lambda r: sum(max(0.0, a / limits.average - 1) + max(0.0, p / limits.p95 - 1) for a, p in net.latency(r).values())  # noqa: E731
    step = lambda r, i, by: [n + by * (k == i) for k, n in enumerate(r)]  # noqa: E731
    every, gap = range(len(now)), over(now)
    while gap > 1e-12:
        tries = [(over(step(now, i, 1)), i) for i in every if queue(net.rates[i], net.services[i], now[i])[1] > 1e-6 * net.services[i].time]
        if not tries:
            return None
        left, i = min(tries, key=lambda t: ((t[0] - gap) / max(1e-9, net.services[t[1]].cost), t[1]))
        now, gap = step(now, i, 1), left
    better = True
    while better:
        better = False
        for i in sorted(every, key=lambda i: -net.services[i].cost):
            while now[i] > floor[i] and meets(net, step(now, i, -1), limits):
                now, better = step(now, i, -1), True
        for i in every:
            for j in every:
                if i != j and now[i] > floor[i]:
                    for more in (1, 2):
                        for less in (1, 2, 3):
                            other = step(step(now, i, -less), j, more)
                            if other[i] >= floor[i] and net.services[j].cost * more < net.services[i].cost * less - 1e-9 and meets(net, other, limits):
                                now, better = other, True
    return now
