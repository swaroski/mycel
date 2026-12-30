from __future__ import annotations

import csv
import importlib
import itertools
import random
import tempfile
import time

from mycel.core import Problem, Solver

ABOUT = "invented architectures of 3 to 12 services. It compares the predicted latency with a simulation of single requests, for service times with the spread that the theory is exact for, for other spreads and close to the limit of a service. On small ones it tries every mix of replicas to see whether a cheaper one was missed."
KINDS = {"spread of 1": (0.4, 0.8, [1.0]), "other spreads": (0.4, 0.8, [0.0, 0.5, 1.5, 2.0]), "nearly full": (0.85, 0.95, [1.0])}
NETS, SMALL, AT_ONCE = 12, 25, 2


def cases(quick: bool) -> list[str]:
    return ["spread of 1"] if quick else [*KINDS, "fewest replicas"]


def drawn(rng: random.Random, n: int, busy: tuple[float, float], spreads: list[float]) -> dict[str, list[tuple]]:
    """Services in layers, with as many workers as make them busy as asked."""
    calls = [(f"s{rng.randrange(i)}", f"s{i}", rng.choice([0.3, 0.5, 1, 1, 2])) for i in range(1, n)]
    rate = {"s0": rng.uniform(20, 200)} | {f"s{i}": 0.0 for i in range(1, n)}
    for a, b, k in calls:
        rate[b] += rate[a] * k
    services = []
    for name, r in rate.items():
        replicas, workers = rng.randint(1, 6), rng.choice([1, 2, 4])
        services.append((name, round(1000 * rng.uniform(*busy) * replicas * workers / r, 3), replicas, workers, rng.choice(spreads), rng.choice([1, 1, 2, 4])))
    return {"services": [("service", "ms", "replicas", "workers", "spread", "cost"), *services], "calls": [("from", "to", "per_call"), *calls], "traffic": [("service", "per_second"), ("s0", rate["s0"])]}


def run(case: str) -> dict:
    rng, began, solver = random.Random(case), time.perf_counter(), Solver.load("architecture-simulator")
    judge = importlib.import_module(type(solver).__module__.rsplit(".", 1)[0] + ".check")
    average, point, passed, declined, missed, compared, total = [], [], 0, 0, 0, 0, SMALL if case not in KINDS else NETS
    with tempfile.TemporaryDirectory() as folder:
        files = {k: f"{folder}/{k}.csv" for k in ("services", "calls", "traffic")}
        for _ in range(total):
            low, high, spreads = KINDS.get(case, (0.3, 0.7, [0.5, 1.0]))
            tables = drawn(rng, rng.randint(3, 12) if case in KINDS else 4, (low, high), spreads)
            for role, rows in tables.items():
                with open(files[role], "w", newline="") as f:
                    csv.writer(f).writerows(rows)
            problem = Problem(datasets=files)
            if case in KINDS:
                r, net = solver.solve(problem), judge.Net(problem)
                parts = net.simulate(today := {s[0]: s[2] for s in tables["services"][1:]}, 1)["s0"]
                told = net.times(today)["s0"]
                average.append(told[0] / (sum(p[0] for p in parts) / len(parts)) - 1)
                point.append(told[1] / (sum(p[1] for p in parts) / len(parts)) - 1)
            else:
                least = sum(s[1] * r for s, r in zip(tables["services"][1:], judge.Net(problem).rate.values())) / tables["traffic"][1][1]
                problem = problem.model_copy(update={"constraints": [f"p95 <= {round(least * rng.uniform(2.8, 4.5), 2)}"]})
                r = solver.solve(problem)
                if r.status == "solved":
                    net, limit, best, compared = judge.Net(problem), problem.limits()[0].value, r.metrics["cost"], compared + 1
                    floor = {n: max(1, int(net.rate[n] * net.ms[n] / 1000 / net.workers[n]) + 1) for n in net.rows}
                    for more in itertools.product(range(5), repeat=4):
                        mix = {n: floor[n] + m for (n, m) in zip(net.rows, more)}
                        cost = sum(net.cost[n] * k for n, k in mix.items())
                        if cost < best - 1e-9 and net.times(mix)["s0"][1] <= limit:
                            missed += 1
                            break
            passed += r.status == "solved"
            declined += r.status in ("infeasible", "needs_input")
    row = {"networks": total, "pass_every_check": passed, "declined_with_a_reason": declined}
    if average:
        row |= {"average_off_by": round(sum(map(abs, average)) / total, 4), "average_worst": round(max(map(abs, average)), 4), "p95_off_by": round(sum(map(abs, point)) / total, 4), "p95_worst": round(max(map(abs, point)), 4)}
    else:
        row |= {"compared": compared, "cheaper_mix_missed": missed}
    return row | {"seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    out = {k: f"{sum(r[k] for r in rows)} of {sum(r['networks'] for r in rows)}" for k in ("pass_every_check", "declined_with_a_reason")}
    for r in rows:
        if "average_off_by" in r:
            out[f"{r['case'].replace(' ', '_')}_average_and_p95_off_by"] = f"{r['average_off_by']:.1%} and {r['p95_off_by']:.1%}"
        else:
            out["cheaper_mix_missed"] = f"{r['cheaper_mix_missed']} of {r['compared']}"
    return out
