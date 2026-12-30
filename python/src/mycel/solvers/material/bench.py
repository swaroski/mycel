from __future__ import annotations

import csv
import random
import tempfile
import time
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "the published choice of a material for the mast of a sailing boat among 15 (Farag, Quantitative Methods of Materials Selection, in Kutz, Handbook of Materials Selection, Wiley 2002, tables 4 to 6), and invented tables with up to 3,000 materials for the time it takes."
# Specific strength, specific modulus, rating of corrosion resistance and of cost, and the index as printed.
MAST = {
    "AISI 1020": (35.9, 26.9, 1, 5, 42), "AISI 1040": (51.3, 26.9, 1, 5, 42.7), "ASTM A242": (42.3, 27.2, 1, 5, 42.3), "AISI 4130": (194.9, 27.2, 4, 3, 42.5),
    "AISI 316": (25.6, 25.1, 4, 3, 39.5), "AISI 416": (57.1, 28.1, 4, 3, 42.4), "AISI 431": (71.4, 28.1, 4, 3, 43.1), "AA 6061 T6": (101.9, 25.8, 3, 4, 45.4),
    "AA 2024 T6": (141.9, 26.1, 3, 4, 47.5), "AA 2014 T6": (148.2, 25.8, 3, 4, 47.6), "AA 7075 T6": (180.4, 25.9, 3, 4, 49.2), "Ti-6Al-4V": (208.7, 27.6, 5, 1, 42.3),
    "Epoxy-glass": (604.8, 28, 4, 2, 63), "Epoxy-carbon": (416.2, 66.5, 4, 1, 66.6), "Epoxy-aramid": (637.7, 27.5, 4, 1, 59.4),
}
WEIGHTS = {"strength": 0.3, "stiffness": 0.3, "corrosion": 0.15, "cost": 0.25}
AT_ONCE = 2


def cases(quick: bool) -> list[str]:
    return ["mast"] if quick else ["mast", "300 invented", "3000 invented"]


def run(case: str) -> dict:
    began = time.perf_counter()
    if case == "mast":
        rows, weights = [(n, *v[:4]) for n, v in MAST.items()], WEIGHTS
    else:
        luck, weights = random.Random(case), {f"p{i}": i + 1 for i in range(6)}
        rows = [(f"m{i}", *(round(luck.lognormvariate(0, 1), 4) for _ in weights)) for i in range(int(case.split()[0]))]
    with tempfile.TemporaryDirectory() as folder:
        files = {"materials": [("material", *weights), *rows], "goals": [("goal", "index", "weight"), *((f"high {n}", n, w) for n, w in weights.items())]}
        for name, content in files.items():
            with (Path(folder) / f"{name}.csv").open("w", newline="") as out:
                csv.writer(out).writerows(content)
        r = Solver.load("material-selector").solve(Problem(datasets={n: str(Path(folder) / f"{n}.csv") for n in files}))
    row = {"status": r.status, "choice": r.metrics.get("material"), "on_front": r.metrics.get("on_front")}
    if case == "mast":
        off = {x["material"]: round(100 * x["score"] - MAST[x["material"]][4], 1) for x in r.solution["ranked"]}
        row |= {"published_choice": "Epoxy-carbon", "indices_as_published": f"{sum(abs(d) <= 0.3 for d in off.values())} of {len(off)}", "others": "; ".join(f"{n} {d:+}" for n, d in off.items() if abs(d) > 0.3)}
    return {**row, "seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    mast = next(r for r in rows if r["case"] == "mast")
    return {"same_choice_as_published": mast["choice"] == mast["published_choice"], "indices_as_published": mast["indices_as_published"], "solved": f"{sum(r['status'] == 'solved' for r in rows)} of {len(rows)}", "slowest_seconds": max(r["seconds"] for r in rows)}
