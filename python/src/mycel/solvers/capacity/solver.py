from __future__ import annotations

import math
from typing import Any

from pydantic import Field

from mycel import compute
from mycel.core import Candidate, Check, Finding, Infeasible, NeedsInput, Problem, Solver, Strict, TooLarge
from mycel.skills import constraints, tables
from mycel.skills.graphs import circles

from .check import check

MOST_SERVICES, MOST_WORKERS = 60, 1000
USUAL = 0.6


class Params(Strict):
    at_least: int = Field(1, ge=1, le=10, description="The fewest replicas of any service. With 2, one can fail and the service still answers, if more slowly")


def some(raw: str) -> int:
    value = tables.whole(raw)
    if value < 1:
        raise ValueError(f"{raw!r} is below 1")
    return value


def above(raw: str) -> float:
    value = tables.number(raw)
    if value <= 0:
        raise ValueError(f"{raw!r} is not above 0")
    return value


def finite(value: float) -> float | None:
    return value if math.isfinite(value) else None


class Data:
    def __init__(self, problem: Problem, params: Params):
        from . import model

        files, limits = problem.datasets, constraints.at_most(problem)
        if not 0 < limits.get("busy", 0.5) < 1:
            raise NeedsInput("Give busy as a share between 0 and 1, such as `busy <= 0.7`.")
        self.limits, self.limited, self.asked = model.Limits(limits.get("latency", math.inf), limits.get("p95", math.inf), limits.get("busy", 1.0), params.at_least), bool(limits), limits
        self.seed = problem.seed
        rows = tables.read(files["services"], {"service": tables.text, "ms": above, "replicas": some}, {"workers": some, "spread": tables.positive, "cost": above})
        at: dict[str, int] = {}
        for r in rows:
            if at.setdefault(r["service"], len(at)) != len(at) - 1:
                raise NeedsInput(f"Line {r.line} of services has {r['service']} a second time.")
        if len(rows) > MOST_SERVICES:
            raise TooLarge(f"There are {len(rows)} services, and this solver takes {MOST_SERVICES}. Leave out those that no request from `traffic` reaches.")
        calls: dict[tuple[int, int], float] = {}
        for r in tables.read(files["calls"], {"from": tables.text, "to": tables.text, "per_call": tables.positive}):
            if missing := [r[k] for k in ("from", "to") if r[k] not in at]:
                raise NeedsInput(f"Line {r.line} of calls names {missing[0]}, which is not in services.")
            pair = at[r["from"]], at[r["to"]]
            calls[pair] = calls.get(pair, 0.0) + r["per_call"]
        names = list(at)
        if around := [[names[a]] for a, b in calls if a == b] + circles(names, [(names[a], names[b]) for a, b in calls]):
            raise NeedsInput(f"{', '.join(around[0][:6])} call each other in a circle. Give a service that is called back a row of its own for that part.")
        arrivals: dict[int, float] = {}
        for r in tables.read(files["traffic"], {"service": tables.text, "per_second": above}):
            if r["service"] not in at or at[r["service"]] in arrivals:
                raise NeedsInput(f"Line {r.line} of traffic names {r['service']}, which is not in services or stands there twice.")
            arrivals[at[r["service"]]] = r["per_second"]
        self.today = [r["replicas"] for r in rows]
        services = [model.Service(r["service"], r["ms"], 1.0 if r["spread"] is None else r["spread"], r["workers"] or 1, r["cost"] or 1.0, sorted((b, n) for (a, b), n in calls.items() if a == i and n)) for i, r in enumerate(rows)]
        self.net = model.Net(services, arrivals)
        self.many = [10 * MOST_WORKERS // s.workers + 1 for s in services]  # so many that nothing waits
        for s, n, rate in zip(services, self.today, self.net.rates):
            if (needed := max(n * s.workers, rate * s.time / 1000)) > MOST_WORKERS:
                raise TooLarge(f"{s.name} needs {needed:,.0f} workers, and this solver takes {MOST_WORKERS:,}. Plan one region or one group of customers by itself.")


class ArchitectureSimulator(Solver):
    Params = Params

    def prepare(self, problem: Problem, params: Params) -> Data:
        compute.require("scipy")
        return Data(problem, params)

    def _growth(self, data: Data, replicas: list[int], limited: bool) -> tuple[float, str]:
        """How many times the traffic fits, and what gives out first."""
        from . import model

        net = data.net
        full = min(((n * s.workers * 1000 / s.time / rate, s.name) for n, s, rate in zip(replicas, net.services, net.rates) if rate), default=(math.inf, ""))
        if not limited or not (math.isfinite(data.limits.average) or math.isfinite(data.limits.p95)):
            return full
        low, high = 0.0, full[0]
        for _ in range(50):
            middle = (low + high) / 2
            ok = all(a <= data.limits.average + 1e-9 and p <= data.limits.p95 + 1e-9 for a, p in net.latency(replicas, middle).values())
            low, high = (middle, high) if ok else (low, middle)
        # The service that adds most waiting at that point is the one to blame.
        waits = [(rate * model.queue(rate * low, s, n)[1], s.name) for s, n, rate in zip(net.services, replicas, net.rates)] if low else [full]
        return low, max(waits)[1]

    def _candidate(self, data: Data, name: str, replicas: list[int], proven: bool = False) -> Candidate:
        from . import model

        net, rows, entries = data.net, [], []
        for s, rate, before, n in zip(net.services, net.rates, data.today, replicas):
            old, new = model.queue(rate, s, before), model.queue(rate, s, n)
            rows.append({"service": s.name, "per_second": rate, "replicas_today": before, "busy_today": old[0], "wait_today": finite(old[1]), "replicas": n, "busy": new[0], "wait_ms": finite(new[1])})
        past, now = net.latency(data.today), net.latency(replicas)
        for e, rate in net.arrivals.items():
            entries.append({"service": net.services[e].name, "per_second": rate, "average_today": finite(past[e][0]), "p95_today": finite(past[e][1]), "average": finite(now[e][0]), "p95": finite(now[e][1])})
        grow, first = self._growth(data, replicas, name != "as it runs today")
        cost = math.fsum(s.cost * n for s, n in zip(net.services, replicas))
        full, blame = self._growth(data, data.today, False)
        solution = {"method": name, "services": rows, "entries": entries, "totals": {"replicas": sum(replicas), "cost": cost, "grows_until": grow, "today_grows_until": full}, "gives_out_first": first, "gives_out_first_today": blame}
        worst = max(now.values())
        metrics = {"average": finite(round(worst[0], 1)), "p95": finite(round(max(p for _, p in now.values()), 1)), "replicas": sum(replicas), "cost": round(cost, 2), "first_bottleneck": first, "can_grow": round(grow, 3), "proven_optimal": proven}
        return Candidate(name=name, solution=solution, metrics=metrics, score=cost if data.limited else 0.0)

    def baseline(self, data: Data) -> Candidate:
        if not data.limited:
            return self._candidate(data, "at most 60% busy", data.today)
        return self._candidate(data, "at most 60% busy", [max(data.limits.replicas, math.ceil(rate * s.time / 1000 / s.workers / USUAL - 1e-9)) for s, rate in zip(data.net.services, data.net.rates)])

    def propose(self, data: Data, attempt: int, failed: list[Candidate], seconds: float) -> list[Candidate]:
        from dataclasses import replace

        from . import model

        if not data.limited:
            return [] if attempt else [self._candidate(data, "as it runs today", data.today)]
        if not attempt:
            self._possible(data)
        limits = data.limits
        if attempt:
            # The simulation came out above a limit. Aims lower, by a little more each time, down to almost no waiting.
            bare = data.net.latency(data.many).values()
            aim = lambda limit, least, n: max(limit * (1 - 0.02 * n * (n + 1)), min(limit, least * 1.005))  # noqa: E731
            average, p95 = max(a for a, _ in bare), max(p for _, p in bare)
            if attempt > 1 and aim(limits.average, average, attempt - 1) <= average * 1.005 and aim(limits.p95, p95, attempt - 1) <= p95 * 1.005:
                return []
            limits = replace(limits, average=aim(limits.average, average, attempt), p95=aim(limits.p95, p95, attempt))
        found, proven = model.by_average(data.net, limits, seconds * 0.5)
        if found is not None and math.isfinite(limits.p95):
            found, proven = model.by_search(data.net, limits, found), False
        return [self._candidate(data, "fewest replicas with a margin" if attempt else "fewest replicas", found, proven and not attempt)] if found else []

    def _possible(self, data: Data) -> None:
        """Without any waiting, only the work itself is left."""
        for e, (average, formula) in data.net.latency(data.many).items():
            name, slow = data.net.services[e].name, max(zip(data.net.services, data.net.visits(e)), key=lambda x: x[0].time * x[1])
            low, high = data.net.bare(e, data.seed) if math.isfinite(data.limits.p95) else (0.0, 0.0)
            for what, value, limit, kind in (("on average", average, data.limits.average, "constraint"), ("in 95 of 100 cases", low, data.limits.p95, "simulation")):
                if value > limit:
                    raise Infeasible(
                        [f"A request to {name} takes {value:,.4g} ms {what} even with no waiting at all, and the limit is {limit:g} ms. More replicas do not help.", f"The largest part is {slow[0].name}, with {slow[0].time * slow[1]:,.4g} ms for each request."],
                        [Check(name="infeasible", kind=kind, passed=True, detail="the work of all services added up" if kind == "constraint" else "requests drawn at random, with no waiting")],
                    )
            if (least := max(high, formula) if math.isfinite(high) else formula) > data.limits.p95:
                raise NeedsInput(f"The limit of {data.limits.p95:g} ms for 95 of 100 requests to {name} is too close to what they take with no waiting at all to say how many replicas it needs. Give one above {math.ceil(least * 1.05):,} ms.")

    def check(self, problem: Problem, params: Params, solution: dict[str, Any]) -> list[Check]:
        return check(problem, params.at_least, solution)

    def describe(self, data: Data, best: Candidate, baseline: Candidate) -> tuple[str, list[Finding]]:
        s, m, t, findings = best.solution, best.metrics, best.solution["totals"], []
        show = lambda e, a, p: f"{e['service']}: {e[a]:,.4g} ms on average and {e[p]:,.4g} ms for 95 of 100"  # noqa: E731
        full = [r["service"] for r in s["services"] if r["wait_today"] is None]
        if full:
            findings.append(Finding(status="estimate", text=f"With today's replicas, {', '.join(full[:5])} cannot keep up, and the queue grows without end."))
        for e in s["entries"][:5]:
            if e["average_today"] is not None:
                findings.append(Finding(status="estimate", text=f"Today {show(e, 'average_today', 'p95_today')}."))
        if not full:
            findings.append(Finding(status="estimate", text=f"With today's replicas, {s['gives_out_first_today']} is the first to give out, at {t['today_grows_until']:.3g} times the traffic."))
        if data.limited:
            for e in s["entries"][:5]:
                findings.append(Finding(status="estimate", text=f"With the new replicas {show(e, 'average', 'p95')}."))
            findings.append(Finding(status="estimate", text=f"They {'stay within the latency limit' if data.asked.keys() & {'latency', 'p95'} else 'keep up'} until traffic is {t['grows_until']:.3g} times as much. Then {s['gives_out_first']} is the first to need more."))
            if change := [f"{r['service']} {r['replicas_today']} to {r['replicas']}" for r in s["services"] if r["replicas"] != r["replicas_today"]]:
                findings.append(Finding(status="estimate", text=f"What changes: {', '.join(change[:12])}{' and more' if len(change) > 12 else ''}."))
            b = baseline.metrics
            slow = f"{b['average']:,.4g} ms on average and {b['p95']:,.4g} ms for 95 of 100" if b["average"] is not None else "a queue without end"
            findings.append(Finding(status="estimate", text=f"Keeping every service at most {USUAL:.0%} busy would take {b['replicas']} replicas at a cost of {b['cost']:g}, with {slow}."))
            findings.append(Finding(status="estimate", text="The optimizer reports that no cheaper replicas keep the limits." if m["proven_optimal"] else "The formulas ask for fewer replicas, but the simulated requests then took too long. So a margin was added." if s["method"].endswith("margin") else "No single replica can be taken out. A cheaper mix of several changes may exist."))
        findings.append(Finding(status="assumption", text="Requests arrive at random, services do not hold a worker while they wait for others, and calls are made one after the other."))
        if data.limited:
            return f"{t['replicas']} replicas are enough, at a cost of {t['cost']:g}. Today there are {sum(data.today)}.", findings
        return ("Today's replicas cannot keep up with the traffic." if full else f"Today's replicas keep up. {s['gives_out_first']} gives out first, at {t['grows_until']:.3g} times the traffic."), findings
