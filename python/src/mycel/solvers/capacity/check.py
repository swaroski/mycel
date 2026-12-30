"""Judges a prediction from the files. It imports nothing from the solver, writes the
queueing sums out in full, and lets single requests queue in a simulation."""

from __future__ import annotations

import csv
import heapq
import math
import random
from collections import deque
from typing import Any

from mycel.core import Check, Problem

REQUESTS, PARTS, EVENTS = 40_000, 10, 1_500_000


def _rows(path: str) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)} for r in csv.DictReader(f)]
    return [r for r in rows if any(r.values())]


def _number(raw: str | None, empty: float = 0.0) -> float:
    return float(raw.replace(",", "").strip("$£€ ")) if raw else empty


def _check(name: str, broken: list[str], fine: str, kind: str = "independent") -> Check:
    more = f" and {len(broken) - 3} more" if len(broken) > 3 else ""
    return Check(name=name, kind=kind, passed=not broken, detail="; ".join(broken[:3]) + more if broken else fine)


def _below(shape: float, x: float) -> float:
    """The gamma distribution up to x, from the series of the incomplete gamma function."""
    if x <= 0:
        return 0.0
    if x > shape + 40 * math.sqrt(shape) + 200:
        return 1.0
    term = total = 1 / shape
    k = shape
    while term > total * 1e-16:
        k += 1
        term *= x / k
        total += term
    return total * math.exp(shape * math.log(x) - x - math.lgamma(shape))


def _point(mean: float, var: float) -> float:
    """What 95 of 100 stay under, if the times follow a gamma distribution."""
    if var <= mean * mean * 1e-12:
        return mean
    shape, low, high = mean * mean / var, 0.0, 1.0
    while _below(shape, high) < 0.95:
        high *= 2
    for _ in range(80):
        middle = (low + high) / 2
        low, high = (middle, high) if _below(shape, middle) < 0.95 else (low, middle)
    return low * var / mean


class Net:
    def __init__(self, problem: Problem):
        self.rows = {r["service"]: r for r in _rows(problem.datasets["services"])}
        self.calls: dict[str, dict[str, float]] = {n: {} for n in self.rows}
        for r in _rows(problem.datasets["calls"]):
            if n := _number(r["per_call"]):
                self.calls[r["from"]][r["to"]] = self.calls[r["from"]].get(r["to"], 0.0) + n
        self.enter = {r["service"]: _number(r["per_second"]) for r in _rows(problem.datasets["traffic"])}
        self.ms = {n: _number(r["ms"]) for n, r in self.rows.items()}
        self.spread = {n: _number(r.get("spread"), 1.0) for n, r in self.rows.items()}
        self.workers = {n: int(_number(r.get("workers"), 1)) for n, r in self.rows.items()}
        self.cost = {n: _number(r.get("cost"), 1.0) for n, r in self.rows.items()}
        known: dict[str, float] = {}

        def rate(name: str) -> float:
            if name not in known:
                known[name] = self.enter.get(name, 0.0) + sum(rate(a) * to[name] for a, to in self.calls.items() if name in to)
            return known[name]

        self.rate = {n: rate(n) for n in self.rows}

    def queue(self, name: str, replicas: int, growth: float = 1.0) -> tuple[float, float, float]:
        """Busy, average wait and variance of the wait. Adds up the states of an M/M/c queue."""
        c, load = replicas * self.workers[name], self.rate[name] * growth * self.ms[name] / 1000
        if load >= c:
            return load / c, math.inf, math.inf
        if not load:
            return 0.0, 0.0, 0.0
        states = [math.exp(k * math.log(load) - math.lgamma(k + 1) - load) for k in range(c)]
        full = math.exp(c * math.log(load) - math.lgamma(c + 1) - load) * c / (c - load)
        chance = full / (math.fsum(states) + full)
        one = self.ms[name] / (c - load) * (1 + self.spread[name] ** 2) / 2
        return load / c, chance * one, chance * (2 - chance) * one**2

    def times(self, replicas: dict[str, int], growth: float = 1.0) -> dict[str, tuple[float, float]]:
        known: dict[str, tuple[float, float]] = {}

        def time(name: str) -> tuple[float, float]:
            if name not in known:
                _, mean, var = self.queue(name, replicas[name], growth)
                mean, var = mean + self.ms[name], var + (self.ms[name] * self.spread[name]) ** 2
                for to, n in self.calls[name].items():
                    m, v = time(to)
                    # A call that is made in some cases only adds to the variance.
                    mean, var = mean + n * m, var + n * v + ((n % 1) * (1 - n % 1) * m * m if n % 1 else 0.0)
                known[name] = mean, var
            return known[name]

        out = {}
        for e in self.enter:
            mean, var = time(e)
            out[e] = (mean, _point(mean, var)) if math.isfinite(mean) else (math.inf, math.inf)
        return out

    def simulate(self, replicas: dict[str, int], seed: int) -> dict[str, list[tuple[float, float]]] | None:
        """Lets requests arrive and queue one by one. Gives, for every part of the run,
        the average and the 95% point of the time to an answer."""
        luck, whole = random.Random(seed + 104729), sum(self.enter.values())
        each = sum(self.rate.values()) / whole
        count = int(min(REQUESTS, EVENTS / 2 / each))
        if count < 2000:
            return None
        free = {n: replicas[n] * self.workers[n] for n in self.rows}
        lines: dict[str, deque] = {n: deque() for n in self.rows}
        events: list[tuple[float, int, str, Any]] = []
        number, clock = 0, 0.0
        starts, weights = list(self.enter), list(self.enter.values())
        for _ in range(count):
            clock += luck.expovariate(whole)
            events.append((clock, number, luck.choices(starts, weights)[0], None))
            number += 1
        heapq.heapify(events)
        done: list[tuple[float, str, float]] = []

        def work(at: float, name: str, call: list) -> None:
            nonlocal number
            cv, ms = self.spread[name], self.ms[name]
            took = ms if not cv else luck.expovariate(1 / ms) if cv == 1 else luck.gammavariate(1 / cv**2, ms * cv**2)
            number += 1
            heapq.heappush(events, (at + took / 1000, number, name, call))

        def ask(at: float, name: str, back: Any) -> None:
            # A call is where to go back to, and the calls still to make.
            call = [back, None, at]
            if free[name]:
                free[name] -= 1
                work(at, name, call)
            else:
                lines[name].append(call)

        while events:
            at, _, name, call = heapq.heappop(events)
            if call is None:
                ask(at, name, None)
                continue
            if lines[name]:  # the worker takes the next in line
                work(at, name, lines[name].popleft())
            else:
                free[name] += 1
            call[1] = deque(to for to, n in self.calls[name].items() for _ in range(int(n) + (luck.random() < n % 1)))
            who = name
            while call is not None and not call[1]:  # all its calls have come back
                if call[0] is None:
                    done.append((call[2], who, (at - call[2]) * 1000))
                call, who = call[0] if call[0] is not None else (None, "")
            if call is not None:
                ask(at, call[1].popleft(), (call, who))
        done.sort()
        out = {}
        for e in self.enter:
            mine = [t for _, who, t in done if who == e]
            mine = mine[len(mine) // 10 :]  # the start, when nothing has queued up yet
            size = len(mine) // PARTS
            if size < 100:
                return None
            out[e] = [(math.fsum(p) / size, sorted(p)[int(0.95 * size)]) for p in (mine[k * size : (k + 1) * size] for k in range(PARTS))]
        return out


def check(problem: Problem, at_least: int, solution: dict[str, Any]) -> list[Check]:
    near = lambda a, b: a is None and not math.isfinite(b) or a is not None and math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-6)  # noqa: E731
    net, limits = Net(problem), {c.name: c.value for c in problem.limits()}
    said = {r["service"]: r for r in solution["services"]}
    if list(said) != list(net.rows) or len(said) != len(solution["services"]) or any(not isinstance(r["replicas"], int) or r["replicas"] < 1 for r in said.values()):
        return [_check("services", ["the list of services is not that of the file, or one has no replica"], "")]
    now, today = {n: r["replicas"] for n, r in said.items()}, {n: int(_number(r["replicas"])) for n, r in net.rows.items()}
    plain = solution["method"] == "as it runs today"
    broken = [f"{n} has {r['replicas_today']} replicas today" for n, r in said.items() if r["replicas_today"] != today[n] or (plain and now[n] != today[n])]
    for n, r in said.items():
        old, new = net.queue(n, today[n]), net.queue(n, now[n])
        if not (near(r["per_second"], net.rate[n]) and near(r["busy_today"], old[0]) and near(r["wait_today"], old[1]) and near(r["busy"], new[0]) and near(r["wait_ms"], new[1])):
            broken.append(f"{n} gets {net.rate[n]:.4g} calls a second, is busy {new[0]:.1%} and lets them wait {new[1]:.4g} ms")
    checks = [_check("queues", broken, f"load and wait of {len(said)} services worked out again")]

    past, times = net.times(today), net.times(now)
    entries = {e["service"]: e for e in solution["entries"]}
    broken = ["the list of entries is not that of the file"] if entries.keys() != net.enter.keys() or len(entries) != len(solution["entries"]) else []
    for e, r in entries.items() if not broken else []:
        if not all(near(a, b) for a, b in zip((r["per_second"], r["average_today"], r["p95_today"], r["average"], r["p95"]), (net.enter[e], *past[e], *times[e]))):
            broken.append(f"{e} takes {times[e][0]:.4g} ms on average and {times[e][1]:.4g} for 95 of 100")
    t = solution["totals"]
    spent = sum(net.cost[n] * k for n, k in now.items())
    if t["replicas"] != sum(now.values()) or not near(t["cost"], spent):
        broken.append(f"{sum(now.values())} replicas cost {spent:g}")
    most = lambda k: min((k[n] * net.workers[n] * 1000 / net.ms[n] / r, n) for n, r in net.rate.items() if r)  # noqa: E731
    if not near(t["today_grows_until"], most(today)[0]) or not math.isclose(most(today)[0], today[(b := solution["gives_out_first_today"])] * net.workers[b] * 1000 / net.ms[b] / (net.rate[b] or 1e-12), rel_tol=1e-9):
        broken.append(f"today {most(today)[1]} is full at {most(today)[0]:.4g} times the traffic")
    holds = lambda at, slack=0.0: all(a <= limits.get("latency", math.inf) + slack and p <= limits.get("p95", math.inf) + slack for a, p in at.values())  # noqa: E731
    g, first = t["grows_until"], solution["gives_out_first"]
    if plain or not limits.keys() & {"latency", "p95"}:
        fits = near(g, most(now)[0]) and first == most(now)[1]
    else:  # just below that growth the limits hold, and just above they do not
        fits = g > 0 and holds(net.times(now, g * (1 - 1e-6))) and not holds(net.times(now, g * (1 + 1e-6))) and first == max((net.rate[n] * net.queue(n, k, g * (1 - 1e-9))[1], n) for n, k in now.items())[1]
        fits = fits or (g < 1e-6 and not holds(net.times(now, 1e-6)))
    if not fits:
        broken.append(f"{first} is not what gives out first, at {g:.4g} times the traffic")
    checks.append(_check("latency", broken, f"the time to an answer worked out again for {len(entries)} entries, today and with these replicas"))

    if not plain:
        fits = lambda k: holds(net.times(k), 1e-6) and all(net.queue(n, k[n])[0] <= limits.get("busy", 1.0) + 1e-9 for n in k)  # noqa: E731
        ok = fits(now) and min(now.values()) >= at_least and all(math.isfinite(a) for a, _ in times.values())
        checks.append(_check("limits", [] if ok else [f"the slowest entry takes {max(a for a, _ in times.values()):.4g} ms on average and {max(p for _, p in times.values()):.4g} for 95 of 100, and the busiest service is at {max(net.queue(n, k)[0] for n, k in now.items()):.0%}"], "the formulas keep every limit", "constraint"))
        if solution["method"] == "fewest replicas" and ok:
            spare = [f"{n} can do with {k - 1}" for n, k in now.items() if k > at_least and net.queue(n, k - 1)[0] < 1 and fits({**now, n: k - 1})]
            checks.append(_check("no replica to spare", spare, "taking out any one replica breaks a limit", "optimality"))
    if not all(c.passed for c in checks) or any(not math.isfinite(a) for a, _ in times.values()):
        return checks

    if (seen := net.simulate(now, problem.seed)) is None:
        return [*checks, Check(name="simulation", kind="simulation", passed=None, required=False, detail="one request makes so many calls, or an entry gets so few, that a simulation would take too long")]
    off, over, told = [], [], []
    exact = all(s == 1 for n, s in net.spread.items() if net.rate[n])
    for e, parts in seen.items():
        for i, (what, limit) in enumerate((("on average", "latency"), ("for 95 of 100", "p95"))):
            middle = math.fsum(p[i] for p in parts) / PARTS
            # Neighboring parts share a queue, so the error is taken wide.
            error = 4 * math.sqrt(math.fsum((p[i] - middle) ** 2 for p in parts) / (PARTS - 1) / PARTS)
            told.append(f"{e} {middle:,.4g} ms {what}, against {times[e][i]:,.4g} predicted")
            if abs(middle - times[e][i]) > error + times[e][i] * ((0.02 if exact else 0.15) if i == 0 else 0.25):
                off.append(told[-1])
            if limit in limits and middle - error > limits[limit]:
                over.append(f"{e} takes {middle:,.4g} ms {what}, and the limit is {limits[limit]:g}")
    checks.append(_check("simulation", off, "; ".join(told[:4]), "simulation"))
    if not plain and limits.keys() & {"latency", "p95"}:
        checks.append(_check("limits in the simulation", over, "the simulated requests keep the limits too, within the error of the simulation", "simulation"))
    return checks
