from __future__ import annotations

import csv
import hashlib
import math
import os
import re
import tempfile
import time
import urllib.request
from pathlib import Path

from mycel.core import Problem, Solver
from mycel.skills.statistics import holm

ABOUT = "five datasets with certified results from NIST (digits that agree, of about 15), a published pooling of 13 tuberculosis vaccine trials, and invented experiments in which the truth is known."
SOURCE = "https://www.itl.nist.gov/div898/strd/anova/"
FILES = {
    "SiRstv": "5a4f02d7f256e18c30dcad1b81e0260bb810b5ac113f6107e06dee168d07663e",
    "SmLs01": "ad28cac0d4fb79ffea2522b55349083bdea10f12a6f8c46cfbabcccdb4d6b896",
    "SmLs04": "1308eb1581f28ce6c9de4ca9520fcc729f916c34f1f9dee10fb6e6581e5b4ce7",
    "SmLs07": "fd95c510aa8b3ce7f67ddd32846ccead7d9abae441790336c6fb0fcb0ae3558f",
    "AtmWtAg": "5a1083c9062d3966f244bffa376fc9b033244abf86a0d0dd016af39cd71fb8a7",
}
# Vaccinated with and without tuberculosis, then the same for the controls (Colditz et al., 1994).
VACCINE = [
    (4, 119, 11, 128), (6, 300, 29, 274), (3, 228, 11, 209), (62, 13536, 248, 12619), (33, 5036, 47, 5761), (180, 1361, 372, 1079), (8, 2537, 10, 619),
    (505, 87886, 499, 87892), (29, 7470, 45, 7232), (17, 1699, 65, 1600), (186, 50448, 141, 27197), (5, 2493, 3, 2338), (27, 16886, 29, 17825),
]
# As the metafor package documents it for this method: the difference, its error, the spread between studies and Q.
PUBLISHED = (-0.7141, 0.1787, 0.3088, 152.2330)
EXPERIMENTS = 250
AT_ONCE = 6


def cases(quick: bool) -> list[str]:
    drawn = [f"{kind} {i}" for kind in ("nothing real", "one real") for i in range(1, 5)]
    return ["SiRstv", "vaccine trials"] if quick else [*FILES, "vaccine trials", *drawn]


def fetched(name: str) -> str:
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "nist-anova" / f"{name}.dat"
    if not path.exists():
        request = urllib.request.Request(f"{SOURCE}{name}.dat", headers={"User-Agent": "mycel"})
        with urllib.request.urlopen(request, timeout=60) as reply:
            content = reply.read(1 << 22)
        if hashlib.sha256(content).hexdigest() != FILES[name]:
            raise ValueError(f"{SOURCE}{name}.dat is not the file this benchmark was written for")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return path.read_text("ascii")


def certified(name: str) -> dict:
    text = fetched(name)
    f = float(re.search(r"^Between .*?(\S+)\s*$", text, re.M)[1])
    first = int(re.search(r"Data\s+\(lines (\d+) to", text)[1])
    rows = [line.split() for line in text.splitlines()[first - 1 :] if line.strip()]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "measurements.csv"
        with path.open("w", newline="") as out:
            csv.writer(out).writerows([("group", "value"), *rows])
        result = Solver.load("experiment-analyst").solve(Problem(datasets={"measurements": str(path)}, parameters={"shuffles": 1000}))
        if "variance" not in result.solution:  # two groups
            solver = Solver.load("experiment-analyst")
            problem = Problem(datasets={"measurements": str(path)})
            mine = _model(solver).variance(list(solver.prepare(problem, solver.params(problem)).values["value"].values()))["f"]
        else:
            mine = result.solution["variance"][0]["f"]
    return {"status": result.status, "digits_that_agree": 15.0 if mine == f else round(min(15.0, -math.log10(abs(mine - f) / f)), 1)}


def _model(solver: Solver):
    import importlib

    return importlib.import_module(type(solver).__module__.rsplit(".", 1)[0] + ".model")


def trials() -> dict:
    ratios = [(math.log(a / (a + b) / (c / (c + d))), math.sqrt(1 / a - 1 / (a + b) + 1 / c - 1 / (c + d))) for a, b, c, d in VACCINE]
    p = _model(Solver.load("experiment-analyst")).pool(ratios, 0.95)
    mine = (p["difference"], p["standard_error"], p["between_studies"], p["q"])
    return {"status": "solved" if all(abs(a - b) < 0.6e-4 for a, b in zip(mine, PUBLISHED)) else "differs"}


def drawn(kind: str, seed: int) -> dict:
    """Three groups of 20 and four outcomes, most of them lopsided. Nothing is
    real, or one outcome is a standard deviation higher in one group."""
    import numpy as np

    model, r = _model(Solver.load("experiment-analyst")), np.random.default_rng(seed)
    wrong = wrong_alone = found = inside = total = 0
    for _ in range(EXPERIMENTS):
        all_of = []
        draws = {"normal": r.normal(10, 2, (3, 20)), "lognormal": r.lognormal(1, 0.8, (3, 20)), "waiting": r.exponential(5, (3, 20)), "counts": r.poisson(3, (3, 20)).astype(float)}
        shift = 2.0 if kind == "one real" else 0.0
        draws["normal"][1] += shift
        for o, v in draws.items():
            for g in (1, 2):
                c = model.compare(o, str(g), "0", v[g], v[0], False)
                c.p = model.shuffled(c, v[g], v[0], False, 1000, r)
                low, high = c.interval(0.95)
                truth = shift if (o, g) == ("normal", 1) else 0.0
                inside += low <= truth <= high
                total += 1
                all_of.append((c, truth, low > 0 or high < 0))
        for (c, _, _), corrected in zip(all_of, holm([c.p for c, _, _ in all_of])):
            c.corrected = corrected
        wrong += any(c.corrected <= 0.05 and not truth for c, truth, _ in all_of)
        wrong_alone += any(clear and not truth for _, truth, clear in all_of)
        found += any(c.corrected <= 0.05 and truth for c, truth, _ in all_of)
    return {"experiments": EXPERIMENTS, "false_claims": wrong, "false_claims_uncorrected": wrong_alone, "real_one_found": found if shift else None, "intervals_that_hold": round(inside / total, 4)}


def run(case: str) -> dict:
    began = time.perf_counter()
    row = certified(case) if case in FILES else trials() if case == "vaccine trials" else drawn(*(lambda kind, i: (kind, int(i)))(*case.rsplit(" ", 1)))
    return {**row, "seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    exact, made = [r for r in rows if "digits_that_agree" in r], [r for r in rows if "experiments" in r]
    out = {"fewest_digits_that_agree": min(r["digits_that_agree"] for r in exact), "vaccine_trials_as_published": all(r["status"] == "solved" for r in rows if r["case"] == "vaccine trials")}
    if made:
        n, real = sum(r["experiments"] for r in made), [r for r in made if r["real_one_found"] is not None]
        out |= {
            "experiments_with_a_false_claim": f"{sum(r['false_claims'] for r in made)} of {n}", "the_same_uncorrected": f"{sum(r['false_claims_uncorrected'] for r in made)} of {n}",
            "real_differences_found": f"{sum(r['real_one_found'] for r in real)} of {sum(r['experiments'] for r in real)}", "intervals_that_hold": round(sum(r["intervals_that_hold"] for r in made) / len(made), 4),
        }
    return out
