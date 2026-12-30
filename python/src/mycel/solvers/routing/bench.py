from __future__ import annotations

import hashlib
import os
import time
import urllib.request
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "public vehicle routing instances, against the best costs published with them. Lower is better. The X instances (Uchoa et al., 2017) limit what a vehicle carries; RC208 (Solomon, 1987) adds delivery windows."
X = "https://raw.githubusercontent.com/PyVRP/Instances/7474b068a8effa7f39448b241314b615c9271525/CVRP/{}.vrp"
RC = "https://raw.githubusercontent.com/PyVRP/PyVRP/295848d348ec0eb1b21d499c4ae0e02f7c176831/tests/data/{}.vrp"
# instance -> where it is, best known cost, SHA-256 of the file
KNOWN = {
    "RC208": (RC, 776.1, "ec70ed065a2bce0f00ead7b1dcff8afa38673ff0efcb14b91b0d17c000eea206"),
    "X-n101-k25": (X, 27591, "38ba943084fc5ef2e7e681bfad2c926ec93c5870dbe2d180cc02b08f748113cb"),
    "X-n120-k6": (X, 13332, "45740da12dbaa8706aa5346662e2a794b1b925420bd0bada29c3b8099689d481"),
    "X-n143-k7": (X, 15700, "f333e621612eb8e6e75d6a49d347a757bb14794d32879a9e19269d751d626f7c"),
    "X-n162-k11": (X, 14138, "b4f529560c718558d58dd57e21d4b58060b341cc3bc299d221ac500c50198031"),
    "X-n181-k23": (X, 25569, "e9d9348209ebd58fe1d7c97724f3d45f64319dd9e1a6b50b0b8fdfee16cc0c16"),
    "X-n200-k36": (X, 58578, "c9524bedaf4b9aac542538ca56fffd33ae935f667f3580fbd1d61f1c2c5988f9"),
}
AT_ONCE = 4
SECONDS = 120


def cases(quick: bool) -> list[str]:
    return list(KNOWN)[: 2 if quick else None]


def instance(name: str) -> Path:
    """Downloaded once."""
    source, _, sha = KNOWN[name]
    folder = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "vrp"
    path = folder / f"{name}.vrp"
    if not path.exists():
        with urllib.request.urlopen(source.format(name), timeout=30) as reply:
            content = reply.read(1 << 20)
        if hashlib.sha256(content).hexdigest() != sha:
            raise ValueError(f"{source.format(name)} is not the file this benchmark was written for")
        folder.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return path


def run(case: str) -> dict:
    began = time.perf_counter()
    result = Solver.load("vehicle-router").solve(Problem(datasets={"vrplib": str(instance(case))}), time_limit=SECONDS)
    best, got, simple = KNOWN[case][1], result.metrics.get("cost"), result.baseline
    return {
        "status": result.status, "cost": got, "best_known": best, "above_best": None if got is None else round(got / best - 1, 4),
        "nearest_stop_cost": simple.get("cost"), "nearest_stop_above_best": round(simple["cost"] / best - 1, 4) if simple.get("stops_served") == 1 else None,
        "stopped_on_time": result.metrics.get("time_limited"), "seconds": round(time.perf_counter() - began, 1),
    }


def summary(rows: list[dict]) -> dict:
    above = [r["above_best"] for r in rows if r["status"] == "solved"]
    return {
        "plans_that_pass_every_check": f"{len(above)} of {len(rows)}",
        "best_known_cost_reached": f"{sum(a == 0 for a in above)} of {len(rows)}",
        "mean_above_best": round(sum(above) / max(1, len(above)), 4),
        "worst_above_best": max(above, default=None),
        "better_than_best_known": sum(a < 0 for a in above),
    }
