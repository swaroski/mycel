from __future__ import annotations

import hashlib
import os
import time
import urllib.request
from pathlib import Path

from mycel import compute
from mycel.core import Problem, Solver

ABOUT = "public nurse rostering instances from schedulingbenchmarks.org, against the best values published there. Lower is better, but only among rosters that keep every rule."
SOURCE = "https://www.schedulingbenchmarks.org/nrp/data/Instance{}.txt"
# instance -> best known value (all proven), SHA-256 of the file
KNOWN = {
    1: (607, "f982418dfd05e44e3738656d2da18e751bf9b7741d36d299dd394d79c275af64"),
    2: (828, "66f4ceb916ade9edd93eade3e858fb9e7c5586aa47be4696309a680c9f159a29"),
    3: (1001, "dba847106a84a6f9dfeb282278c3668fb681c52cb353b0ebfde5195eb9e98286"),
    4: (1716, "927967253110a0a5d48c22f51d45abd6efae0be581bdd875a2f898465f6e032c"),
    5: (1143, "068edbebb062ced2c29e8b85d3328ee7bc8a1bf3370ef754f3d88d1f0a6e5144"),
    6: (1950, "e5306a18994a8375d13849cb4d5e1ffae86990c8beccfffe80d36998dc219986"),
    7: (1056, "7cc2c667d8770b14dfdb6190cf385c91168114873b7cb1b78ab9836cc21f838d"),
}
AT_ONCE = 2
SECONDS = 50


def cases(quick: bool) -> list[str]:
    return [f"Instance{i}" for i in KNOWN if i <= 3 or not quick]


def instance(number: int) -> Path:
    """Downloaded once. The files carry no licence, so they are not shipped."""
    folder = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "nrp"
    path = folder / f"Instance{number}.txt"
    if not path.exists():
        with urllib.request.urlopen(SOURCE.format(number), timeout=30) as reply:
            content = reply.read(1 << 20)
        if hashlib.sha256(content).hexdigest() != KNOWN[number][1]:
            raise ValueError(f"{SOURCE.format(number)} is not the file this benchmark was written for")
        folder.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return path


def run(case: str) -> dict:
    number = int(case.removeprefix("Instance"))
    engine = "cpsat" if compute.available("cpsat") else "highs"
    problem = Problem(datasets={"nrp": str(instance(number))}, parameters={"engine": engine, "cross_check_seconds": 0})
    began = time.perf_counter()
    result = Solver.load("workforce-scheduler").solve(problem, time_limit=SECONDS)
    seconds = time.perf_counter() - began
    solver = Solver.load("workforce-scheduler")
    params = solver.params(problem)
    greedy = solver.baseline(solver.prepare(problem, params))
    broken = [c.name for c in solver.check(problem, params, greedy.solution) if c.passed is False]
    best, got = KNOWN[number][0], result.metrics.get("penalty")
    return {
        "status": result.status, "penalty": got, "best_known": best, "above_best": None if got is None else round(got / best - 1, 4),
        "proven_here": result.metrics.get("proven_optimal"), "greedy_penalty": greedy.metrics["penalty"], "kinds_of_rule_greedy_breaks": len(broken),
        "engine": engine, "seconds": round(seconds, 1),
    }


def summary(rows: list[dict]) -> dict:
    found = [r for r in rows if r["penalty"] is not None]
    return {
        "rosters_that_keep_every_rule": f"{sum(r['status'] == 'solved' for r in rows)} of {len(rows)}",
        "best_known_value_reached": f"{sum(r['penalty'] == r['best_known'] for r in found)} of {len(rows)}",
        "greedy_rosters_that_keep_every_rule": f"{sum(r['kinds_of_rule_greedy_breaks'] == 0 for r in rows)} of {len(rows)}",
        "better_than_best_known": sum(r["penalty"] < r["best_known"] for r in found),
    }
