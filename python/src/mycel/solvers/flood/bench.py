from __future__ import annotations

import csv
import importlib
import random
import tempfile
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "published worked examples of each step (runoff table 2-1 of TR-55, a unit hydrograph peak of NEH 630 chapter 16, Muskingum routing from a course of the University of Iowa and from Chow, Maidment and Mays, 1988), and 40 invented networks in which all water has to be found again. No measured flood is among them."
# Rain and runoff in inches by curve number, as printed.
RUNOFF = [(3.0, 70, 0.71), (4.0, 75, 1.67), (4.0, 80, 2.04), (4.0, 85, 2.46), (5.0, 80, 2.89)]
# Hours through the reach, weight, time step, first flow, inflow and outflow in cubic feet per second.
IOWA = (20, 0.25, 12, 100, [100, 300, 680, 500, 400, 310, 230, 180, 100, 50], [100, 109.5, 236.5, 481.3, 487.2, 433.1, 358.9, 282.9, 220.3, 149.2])
CHOW = (2.3, 0.15, 1, 85, [93, 137, 208, 320, 442, 546, 630, 678, 691, 675, 634, 571, 477, 390, 329, 247, 184, 134, 108, 90], [85, 91, 114, 159, 233, 324, 420, 509, 578, 623, 642, 635, 603, 546, 479, 413, 341, 274, 215, 170])
AT_ONCE = 2


def cases(quick: bool) -> list[str]:
    return ["runoff", "unit hydrograph", "routing, Iowa", "routing, Chow"] + ([] if quick else [f"networks {i}" for i in range(1, 5)])


def _model():
    return importlib.import_module(type(Solver.load("flood-simulator")).__module__.rsplit(".", 1)[0] + ".model")


def _off(pairs: list[tuple[float, float]]) -> float:
    return round(max(abs(a / b - 1) for a, b in pairs), 5)


def network(seed: int, folder: Path) -> Problem:
    luck = random.Random(seed)
    n = luck.randint(3, 8)
    down = lambda i: f"c{luck.randint(i + 1, n - 1)}" if i < n - 1 else ""  # noqa: E731
    tables = {
        "rain": [("hour", "mm"), *((i / 2, round(luck.expovariate(1 / 8), 1)) for i in range(luck.randint(4, 20)))],
        "catchments": [("catchment", "area_km2", "curve_number", "lag_hours", "to"), *((f"a{i}", round(luck.uniform(0.3, 9), 2), luck.randint(55, 95), round(luck.uniform(0.5, 3), 2), f"c{luck.randrange(n)}") for i in range(n + 2))],
        "channels": [("channel", "travel_hours", "capacity", "x", "to"), *((f"c{i}", round(luck.uniform(0.05, 3), 2), luck.randint(3, 60), round(luck.uniform(0, 0.45), 2), down(i)) for i in range(n) if i != 1)],
        "basins": [("basin", "volume", "release", "to"), ("c1", luck.randint(5000, 90000), luck.randint(1, 9), "c2")],
    }
    for name, rows in tables.items():
        with (folder / f"{name}.csv").open("w", newline="") as f:
            csv.writer(f).writerows(rows)
    return Problem(datasets={name: str(folder / f"{name}.csv") for name in tables})


def run(case: str) -> dict:
    import numpy as np

    m = _model()
    if case == "runoff":
        return {"values": len(RUNOFF), "furthest_off": _off([(m.runoff(np.array([p * 25.4]), c, 0.2).sum() / 25.4, q) for p, c, q in RUNOFF])}
    if case == "unit hydrograph":
        # 4.6 square miles that peak after 1.53 hours: 1,455 cubic feet per second for an inch of runoff.
        step = 0.01
        flow = m.unit(1.53 - step / 2, step).max() * 4.6 * 5280**2 / 12 / (step * 3600)
        return {"values": 1, "furthest_off": _off([(float(flow), 1455)])}
    if case.startswith("routing"):
        hours, x, step, first, inflow, outflow = IOWA if "Iowa" in case else CHOW
        # The solver starts from dry channels, so the first flow is held for a long time, with the first inflow after it.
        before = [first] * 400
        if first != inflow[0]:
            down = 2 * hours * (1 - x) + step
            into, last = (step - 2 * hours * x) / down, (step + 2 * hours * x) / down
            # A step of inflow that leaves exactly the published first outflow beside the first inflow.
            before = [*before, (first - into * inflow[0] - (1 - into - last) * first) / last]
        got = m.route(np.array([*before, *inflow], dtype=float), hours, x, step, 1)[len(before) :]
        return {"values": len(outflow), "furthest_off": _off(list(zip(got, outflow)))}
    solver, errors, passed = Solver.load("flood-simulator"), [], 0
    for i in range(10):
        with tempfile.TemporaryDirectory() as folder:
            r = solver.solve(network(100 * int(case.split()[1]) + i, Path(folder)))
        passed += r.status == "solved"
        errors.append(r.metrics.get("balance_error", 1.0))
    return {"values": 10, "networks_that_pass_every_check": passed, "worst_water_lost": max(errors)}


def summary(rows: list[dict]) -> dict:
    printed, made = [r for r in rows if "furthest_off" in r], [r for r in rows if "worst_water_lost" in r]
    out = {"published_values": sum(r["values"] for r in printed), "furthest_off": max(r["furthest_off"] for r in printed)}
    if made:
        out |= {"networks_that_pass_every_check": f"{sum(r['networks_that_pass_every_check'] for r in made)} of {sum(r['values'] for r in made)}", "worst_water_lost": max(r["worst_water_lost"] for r in made)}
    return out
