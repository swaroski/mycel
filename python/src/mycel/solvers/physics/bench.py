from __future__ import annotations

import csv
import math
import tempfile
import time
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "systems whose end is known. For four of them a formula gives it. For the other four it is the reference solution of the Test Set for IVP Solvers (F. Mazzia and C. Magherini, University of Bari, 2008), which are hard, stiff systems."
AT_ONCE = 2
V, SWING, TURN = math.sqrt(1.6 / 0.4), 2.5, 2 * math.pi


def _pendulum() -> float:
    """The time of a full swing from 2.5 rad, by the arithmetic-geometric mean."""
    a, b = 1.0, math.cos(SWING / 2)
    for _ in range(30):
        a, b = (a + b) / 2, math.sqrt(a * b)
    return 2 * math.pi / a


# Name: until, rows of state, start and rate, and the known values at the end.
SYSTEMS: dict[str, tuple[float, list[tuple], dict[str, float]]] = {
    "growth to a limit": (10, [("n", 1, "0.8 * n * (1 - n / 50)")], {"n": 50 / (1 + 49 * math.exp(-8))}),
    "decay in two steps": (6, [("a", 1, "-0.7 * a"), ("b", 0, "0.7 * a - 0.2 * b")], {"a": math.exp(-4.2), "b": 1.4 * (math.exp(-1.2) - math.exp(-4.2))}),
    "wide pendulum, 5 swings": (5 * _pendulum(), [("angle", SWING, "speed"), ("speed", 0, "-sin(angle)")], {"angle": SWING, "speed": 0}),
    "long orbit, 5 turns": (5 * TURN, [("x", 0.4, "u"), ("y", 0, "v"), ("u", 0, "-x / (x^2 + y^2)^1.5"), ("v", V, "-y / (x^2 + y^2)^1.5")], {"x": 0.4, "y": 0, "u": 0, "v": V}),
    "HIRES": (321.8122, [
        ("y1", 1, "-1.71*y1 + 0.43*y2 + 8.32*y3 + 0.0007"), ("y2", 0, "1.71*y1 - 8.75*y2"), ("y3", 0, "-10.03*y3 + 0.43*y4 + 0.035*y5"), ("y4", 0, "8.32*y2 + 1.71*y3 - 1.12*y4"),
        ("y5", 0, "-1.745*y5 + 0.43*y6 + 0.43*y7"), ("y6", 0, "-280*y6*y8 + 0.69*y4 + 1.71*y5 - 0.43*y6 + 0.69*y7"), ("y7", 0, "280*y6*y8 - 1.81*y7"), ("y8", 0.0057, "-280*y6*y8 + 1.81*y7"),
    ], {"y1": 0.7371312573325668e-3, "y2": 0.1442485726316185e-3, "y3": 0.5888729740967575e-4, "y4": 0.1175651343283149e-2, "y5": 0.2386356198831331e-2, "y6": 0.6238968252742796e-2, "y7": 0.2849998395185769e-2, "y8": 0.2850001604814231e-2}),
    "OREGO": (360, [("y1", 1, "77.27 * (y2 - y1*y2 + y1 - 8.375e-6 * y1^2)"), ("y2", 2, "(-y2 - y1*y2 + y3) / 77.27"), ("y3", 3, "0.161 * (y1 - y3)")], {"y1": 0.1000814870318523e1, "y2": 0.1228178521549917e4, "y3": 0.1320554942846706e3}),
    "VDPOL": (2, [("y1", 2, "y2"), ("y2", 0, "((1 - y1^2) * y2 - y1) / 1e-6")], {"y1": 0.1706167732170483e1, "y2": -0.8928097010247975}),
    "ROBER": (1e11, [("y1", 1, "-0.04*y1 + 1e4*y2*y3"), ("y2", 0, "0.04*y1 - 1e4*y2*y3 - 3e7*y2^2"), ("y3", 0, "3e7*y2^2")], {"y1": 0.2083340149701255e-7, "y2": 0.8333360770334713e-13, "y3": 0.9999999791665050}),
}


def cases(quick: bool) -> list[str]:
    return list(SYSTEMS)[:3] if quick else list(SYSTEMS)


def run(case: str) -> dict:
    until, states, known = SYSTEMS[case]
    began = time.perf_counter()
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "states.csv"
        with path.open("w", newline="") as f:
            csv.writer(f).writerows([("state", "start", "rate"), *states])
        r = Solver.load("physics-simulator").solve(Problem(datasets={"states": str(path)}, parameters={"until": until}))
    seconds = round(time.perf_counter() - began, 1)
    if r.status != "solved":
        return {"solved": False, "says": r.summary[:160], "seconds": seconds}
    ranges = {x["name"]: x for x in r.solution["ranges"]}
    off = max(abs(ranges[n]["end"] - v) / max(abs(ranges[n]["highest"]), abs(ranges[n]["lowest"])) for n, v in known.items())
    return {"solved": True, "until": until if r.solution["totals"]["until"] == until else r.solution["totals"]["until"], "off_at_the_end": float(f"{off:.2g}"), "error_told": r.metrics["largest_error"], "seconds": seconds}


def summary(rows: list[dict]) -> dict:
    done = [r for r in rows if r["solved"]]
    return {"cases": len(rows), "solved": len(done), "largest_error_at_the_end": max((r["off_at_the_end"] for r in done), default=None), "slowest_seconds": max(r["seconds"] for r in rows)}
