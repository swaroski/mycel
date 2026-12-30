from __future__ import annotations

import csv
import os
import tempfile
import time
import urllib.request
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "public warehouse location problems with limited capacity from OR-Library (Beasley, 1988), 16 to 50 warehouses and 50 customers, against the best costs published with them. Lower is better."
SOURCE = "https://people.brunel.ac.uk/~mastjjb/jeb/orlib/files/"
CASES = ["cap41", "cap44", "cap51", "cap61", "cap64", "cap71", "cap74", "cap81", "cap84", "cap91", "cap94", "cap101", "cap104", "cap111", "cap114", "cap121", "cap124", "cap131", "cap134"]
SECONDS = 40


def cases(quick: bool) -> list[str]:
    return CASES[:3] if quick else CASES


def fetched(name: str) -> str:
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "or-library" / f"{name}.txt"
    if not path.exists():
        with urllib.request.urlopen(urllib.request.Request(f"{SOURCE}{name}.txt", headers={"User-Agent": "mycel"}), timeout=60) as reply:
            content = reply.read(1 << 22)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Cases run side by side, so a file appears whole or not at all.
        part = path.with_suffix(f".{os.getpid()}")
        part.write_bytes(content)
        part.replace(path)
    return path.read_text("ascii")


def best(case: str) -> float:
    words = fetched("capopt").split()
    return float(words[words.index(case) + 1])


def run(case: str) -> dict:
    began, (n, m, *rest) = time.perf_counter(), [float(v) for v in fetched(case).split()]
    n, m = int(n), int(m)
    houses = [(i, rest[2 * i], rest[2 * i + 1]) for i in range(n)]
    blocks = [rest[2 * n + j * (n + 1):2 * n + (j + 1) * (n + 1)] for j in range(m)]
    with tempfile.TemporaryDirectory() as folder:
        files = {k: str(Path(folder) / f"{k}.csv") for k in ("warehouses", "customers", "lanes")}
        # The library gives the cost of a customer's whole demand.
        tables = {
            "warehouses": [("warehouse", "capacity", "running_cost"), *houses], "customers": [("customer", "demand"), *((j, b[0]) for j, b in enumerate(blocks))],
            "lanes": [("warehouse", "customer", "cost_per_unit"), *((i, j, repr(b[1 + i] / b[0])) for j, b in enumerate(blocks) for i in range(n))],
        }
        for role, rows in tables.items():
            with open(files[role], "w", newline="") as f:
                csv.writer(f).writerows(rows)
        r = Solver.load("distribution-planner").solve(Problem(datasets=files), time_limit=SECONDS)
    known = best(case)
    return {
        "warehouses": n, "customers": m, "status": r.status, "cost": r.metrics["cost"], "best": known, "above_best": round(r.metrics["cost"] / known - 1, 6),
        "open": r.metrics["warehouses_open"], "every_warehouse_open": r.baseline["cost"], "proven": r.metrics["proven_optimal"], "seconds": round(time.perf_counter() - began, 1),
    }


def summary(rows: list[dict]) -> dict:
    return {
        "plans_that_pass_every_check": f"{sum(r['status'] == 'solved' for r in rows)} of {len(rows)}",
        "best_cost_reached": f"{sum(abs(r['above_best']) < 1e-5 for r in rows)} of {len(rows)}",
        "worst_above_best": max(r["above_best"] for r in rows), "every_warehouse_open_above_best": round(sum(r["every_warehouse_open"] / r["best"] - 1 for r in rows) / len(rows), 4),
    }
