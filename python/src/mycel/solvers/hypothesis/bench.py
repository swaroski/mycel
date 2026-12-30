from __future__ import annotations

import csv
import tempfile
import time
from pathlib import Path

import numpy as np

from mycel.core import Problem, Solver

ABOUT = "invented tables with 8 columns and 200 rows each. In half of the tables no column has to do with another, and in the others three known pairs have. A false claim is any relationship called real that is not."
TABLES = 150


def cases(quick: bool) -> list[str]:
    return ["nothing real 1", "three real 1"] if quick else [f"{kind} {i}" for kind in ("nothing real", "three real") for i in (1, 2, 3)]


def _table(r: np.random.Generator, real: bool) -> tuple[dict[str, np.ndarray], set[frozenset[str]]]:
    n = 200
    t = {"a": r.normal(size=n), "b": r.lognormal(size=n), "c": r.exponential(size=n), "d": r.normal(size=n), "e": r.poisson(4, n).astype(float), "f": r.normal(size=n), "g": r.choice(["x", "y", "z"], n), "h": r.choice(["no", "yes"], n)}
    if not real:
        return t, set()
    t["d"] = 0.5 * t["a"] + t["d"]  # a rank correlation of about 0.43
    t["f"] = t["f"] + 0.8 * (t["g"] == "x")
    t["h"] = np.where(r.random(n) < 1 / (1 + np.exp(-(np.log(t["b"])))), "yes", "no")
    return t, {frozenset("ad"), frozenset("fg"), frozenset("bh")}


def run(case: str) -> dict:
    kind, _, number = case.rpartition(" ")
    rng, solver, began = np.random.default_rng([int(number), len(kind)]), Solver.load("hypothesis-finder"), time.perf_counter()
    count = {"false": 0, "false_all": 0, "found": 0, "found_all": 0, "checked": 0}
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder, "t.csv")
        for i in range(TABLES):
            t, truth = _table(rng, kind != "nothing real")
            with file.open("w", newline="") as f:
                w = csv.writer(f)
                w.writerow(t)
                w.writerows(zip(*t.values()))
            problem = Problem(datasets={"observations": str(file)}, seed=i)
            data = solver.prepare(problem, solver.params(problem))
            everything = {frozenset((h.a, h.b)) for h in solver._proposed(data, np.arange(200))}
            result = solver.propose(data, 0, [], 60)[0]
            ours = {frozenset((h["column"], h["other"])) for h in result.solution["hypotheses"] if h["answer"] == "confirmed"}
            count["false"] += bool(ours - truth)
            count["false_all"] += bool(everything - truth)
            count["found"] += len(ours & truth)
            count["found_all"] += len(everything & truth)
            if i < 10:
                count["checked"] += all(c.passed for c in solver.check(problem, solver.params(problem), result.solution))
    pairs = 3 * TABLES if kind != "nothing real" else 0
    return {
        "case": case, "tables": TABLES, "tables_with_a_false_claim": count["false"], "same_believing_every_pattern": count["false_all"],
        "real_found": round(count["found"] / pairs, 3) if pairs else None, "real_found_believing_every_pattern": round(count["found_all"] / pairs, 3) if pairs else None,
        "checks_passed_of_10": count["checked"], "seconds": round(time.perf_counter() - began, 1),
    }


def summary(rows: list[dict]) -> dict:
    n = sum(r["tables"] for r in rows)
    return {"tables": n, "false_claims_share": round(sum(r["tables_with_a_false_claim"] for r in rows) / n, 4), "false_claims_share_believing_every_pattern": round(sum(r["same_believing_every_pattern"] for r in rows) / n, 4)}
