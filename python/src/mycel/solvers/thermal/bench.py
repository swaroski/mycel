from __future__ import annotations

import csv
import math
import tempfile
import time
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "cases with a formula in textbooks of heat transfer (Incropera and DeWitt, Fundamentals of Heat and Mass Transfer): a wall of three layers, long cooling rods of three metals, a body that cools as one, and a wall that cools from both sides, cut into 38 slices."
AT_ONCE = 2
# Rod of 5 mm, 100 °C at its foot, in air of 25 °C with 100 W/m2K. The heat of a very long rod is sqrt(h P k A) * 75.
RODS = {"copper rod": 398.0, "aluminum rod": 180.0, "steel rod": 14.0}


def cases(quick: bool) -> list[str]:
    return ["wall of three layers", "body that cools"] if quick else ["wall of three layers", *RODS, "body that cools", "slab that cools"]


def solve(parts: list[dict], links: list[tuple], minutes: float = 0) -> dict:
    with tempfile.TemporaryDirectory() as folder:
        with (Path(folder) / "parts.csv").open("w", newline="") as f:
            out = csv.DictWriter(f, ["part", "heat", "most", "fixed", "capacity", "start"])
            out.writeheader()
            out.writerows(parts)
        with (Path(folder) / "links.csv").open("w", newline="") as f:
            csv.writer(f).writerows([("from", "to", "resistance"), *links])
        r = Solver.load("thermal-optimizer").solve(Problem(datasets={n: str(Path(folder) / f"{n}.csv") for n in ("parts", "links")}, parameters={"minutes": minutes}))
    if r.status != "solved":
        raise ValueError(r.summary)
    return r.solution


def run(case: str) -> dict:
    began = time.perf_counter()
    if case == "wall of three layers":
        # 20 °C inside, -10 outside, resistances of 0.13, 0.4, 2.5, 0.1 and 0.04 for 1 m2.
        r = [0.13, 0.4, 2.5, 0.1, 0.04]
        names = ["inside", "a", "b", "c", "d", "outside"]
        s = solve([{"part": n, "fixed": {"inside": 20, "outside": -10}.get(n, ""), "most": 99 if n == "a" else ""} for n in names], [*zip(names, names[1:], r)])
        found, known = abs(s["flows"][0]["heat"]), 30 / sum(r)
    elif case in RODS:
        k, d, h, slices = RODS[case], 0.005, 100.0, 140
        around, across, m = math.pi * d, math.pi * d * d / 4, math.sqrt(4 * h / (RODS[case] * d))
        length = 5 / m
        step = length / slices
        # Each slice has its temperature in the middle, so the first way is half a slice.
        links = [("foot", "s0", step / 2 / (k * across)), *((f"s{i}", f"s{i + 1}", step / (k * across)) for i in range(slices - 1)), *((f"s{i}", "air", 1 / (h * around * step)) for i in range(slices))]
        s = solve([{"part": "foot", "fixed": 100}, {"part": "air", "fixed": 25}, *({"part": f"s{i}", "most": 101} for i in range(slices))], links)
        found, known = next(f["heat"] for f in s["flows"] if f["from"] == "foot"), math.sqrt(h * around * k * across) * 75 * math.tanh(m * length)
    elif case == "body that cools":
        s = solve([{"part": "air", "fixed": 20}, {"part": "body", "capacity": 500, "start": 90, "most": 91}], [("body", "air", 2.4)], 30)
        found, known = s["curve"][-1]["temperatures"]["body"], 20 + 70 * math.exp(-1800 / (500 * 2.4))
    else:
        # Bi = 1 and Fo = 1 at the middle of the wall: the sum of the known series.
        slices = 38
        parts = [{"part": "air", "fixed": 0}, *({"part": f"s{i}", "capacity": 1000 / slices, "start": 100, "most": 101} for i in range(slices))]
        links = [*((f"s{i}", f"s{i + 1}", 1 / slices) for i in range(slices - 1)), (f"s{slices - 1}", "air", 1 + 0.5 / slices)]
        found, known, z = solve(parts, links, 1000 / 60)["curve"][-1]["temperatures"]["s0"], 0.0, 0.0
        for n in range(20):
            low, high = n * math.pi + 1e-9, n * math.pi + math.pi / 2 - 1e-9
            for _ in range(100):
                z = (low + high) / 2
                low, high = (z, high) if z * math.tan(z) < 1 else (low, z)
            known += 100 * 4 * math.sin(z) / (2 * z + math.sin(2 * z)) * math.exp(-z * z)
    return {"found": round(found, 4), "formula": round(known, 4), "percent_off": round(100 * abs(found / known - 1), 4), "seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    return {"cases": len(rows), "largest_percent_off": max(r["percent_off"] for r in rows), "slowest_seconds": max(r["seconds"] for r in rows)}
