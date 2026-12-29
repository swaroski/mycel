from __future__ import annotations

import csv
import os
import tempfile
import time
import urllib.request
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "twenty public location problems from OR-Library (Beasley, 1985), 100 to 900 places, each a possible site, against the proven best totals published with them. Lower is better."
SOURCE = "https://people.brunel.ac.uk/~mastjjb/jeb/orlib/files/"
BEST = {
    1: 5819, 3: 4250, 5: 1355, 7: 5631, 9: 2734, 11: 7696, 13: 4374, 15: 1729, 17: 6999, 19: 2845,
    21: 9138, 23: 4619, 25: 1828, 27: 8307, 29: 3033, 31: 10086, 33: 4700, 35: 10400, 37: 5057, 39: 9423,
}
SECONDS = 20
AT_ONCE = 4


def cases(quick: bool) -> list[str]:
    return [f"pmed{n}" for n in list(BEST)[: 3 if quick else None]]


def fetched(name: str) -> list[int]:
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "or-library" / f"{name}.txt"
    if not path.exists():
        request = urllib.request.Request(f"{SOURCE}{name}.txt", headers={"User-Agent": "mycel"})
        with urllib.request.urlopen(request, timeout=60) as reply:
            content = reply.read(1 << 22)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return [int(v) for v in path.read_text("ascii").split()]


def run(case: str) -> dict:
    import numpy as np
    from scipy.sparse.csgraph import floyd_warshall

    began, (n, roads, most, *rest) = time.perf_counter(), fetched(case)
    direct = np.full((n, n), np.inf)
    # A road that is listed twice counts with its last length, as the library says.
    for a, b, length in zip(rest[0::3], rest[1::3], rest[2::3]):
        direct[a - 1, b - 1] = direct[b - 1, a - 1] = length
    np.fill_diagonal(direct, 0)
    ways, solver = floyd_warshall(direct), Solver.load("site-planner")
    with tempfile.TemporaryDirectory() as folder:
        files = {k: str(Path(folder) / f"{k}.csv") for k in ("places", "sites", "distances")}
        tables = {"places": [("place", "people"), *((i, 1) for i in range(n))], "sites": [("site",), *((i,) for i in range(n))], "distances": [("place", "site", "distance"), *((i, j, int(ways[i, j])) for i in range(n) for j in range(n))]}
        for role, rows in tables.items():
            with open(files[role], "w", newline="") as f:
                csv.writer(f).writerows(rows)
        r = solver.solve(Problem(datasets=files, constraints=[f"sites <= {most}"]), time_limit=SECONDS)
    best, total = BEST[int(case[4:])], round(r.solution["totals"]["total_distance"])
    return {
        "places": n, "open": most, "status": r.status, "total": total, "best": best, "above_best": round(total / best - 1, 5), "proven_within": r.metrics["gap"],
        "largest_places_first": round(r.baseline["average_distance"] * n), "seconds": round(time.perf_counter() - began, 1),
    }


def summary(rows: list[dict]) -> dict:
    return {
        "plans_that_pass_every_check": f"{sum(r['status'] == 'solved' for r in rows)} of {len(rows)}",
        "best_total_reached": f"{sum(r['total'] == r['best'] for r in rows)} of {len(rows)}",
        "mean_above_best": round(sum(r["above_best"] for r in rows) / len(rows), 5), "worst_above_best": max(r["above_best"] for r in rows),
        "mean_proven_within": round(sum(r["proven_within"] for r in rows) / len(rows), 5),
    }
