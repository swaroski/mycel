from __future__ import annotations

import csv
import datetime as dt
import hashlib
import math
import os
import tempfile
import time
import urllib.request
from pathlib import Path

import numpy as np

from mycel.core import Problem, Result, Solver

ABOUT = "two real histories from the R package survival: 70 diesel generator fans (Nelson), whose fitted curve is compared with the one that SAS documents, and valve seats of 41 diesel engines, whose failures are foretold at earlier dates. Then 100 invented types of 10 machines each over three years, for which the true lifetimes are known. A failure costs 5 times a planned replacement."
SOURCE = "https://raw.githubusercontent.com/vincentarelbundock/Rdatasets/cc03c29690889dbe83089f5206e2422db8c3f71f/csv/survival/"
FILES = {"genfan": "6e51ce0cf04c175c457c897ba537c2fd3b40923c870fde7762555ddcb3d4ea3a", "valveSeat": "d40fa794eae55c27e20957193e8b6abc247228065de52abdf0e3bc18aa320673"}
# The Reliability Procedure, SAS/QC User's Guide, "Analysis of Right-Censored Data from a Single Population", in thousands of hours.
DOCUMENTED = (1.0584, 26.2968)
SHAPES = {"never wears": 1.0, "wears a little": 1.5, "wears": 2.5, "wears a lot": 4.0}
TYPES, MACHINES, LIFE, DAYS, PLANNED, FAILURE = 100, 10, 400, 1095, 100.0, 500.0
START = dt.date(2000, 1, 1)
AT_ONCE = 2


def cases(quick: bool) -> list[str]:
    return [*FILES, *list(SHAPES)[: 1 if quick else None]]


def fetched(name: str) -> list[dict[str, str]]:
    path = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "mycel" / "lifetimes" / f"{name}.csv"
    if not path.exists():
        with urllib.request.urlopen(urllib.request.Request(f"{SOURCE}{name}.csv", headers={"User-Agent": "mycel"}), timeout=60) as reply:
            content = reply.read(1 << 20)
        if hashlib.sha256(content).hexdigest() != FILES[name]:
            raise ValueError(f"{SOURCE}{name}.csv is not the file this benchmark was written for")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def solved(history: list[tuple], machines: list[tuple], **parameters) -> Result:
    """`history` has the day of each event, counted from the start."""
    with tempfile.TemporaryDirectory() as folder:
        rows = [(m, START + dt.timedelta(day), event) for m, day, event in history]
        for name, head, body in (("history", ("machine", "date", "event"), rows), ("machines", ("machine", "type", "planned_cost", "failure_cost"), machines)):
            with (Path(folder) / f"{name}.csv").open("w", newline="") as out:
                csv.writer(out).writerows([head, *body])
        return Solver.load("failure-predictor").solve(Problem(datasets={n: str(Path(folder) / f"{n}.csv") for n in ("history", "machines")}, parameters=parameters))


def rate(shape: float, scale: float, age: int | None) -> float:
    """The true cost a day of replacing at an age."""
    if age is None:
        return FAILURE / (scale * math.gamma(1 + 1 / shape))
    lasts = np.exp(-((np.arange(age * 4 + 1) / 4 / scale) ** shape))
    return (PLANNED * lasts[-1] + FAILURE * (1 - lasts[-1])) / float(((lasts[1:] + lasts[:-1]) / 8).sum())


def run(case: str) -> dict:
    began, history, machines = time.perf_counter(), [], []
    if case == "genfan":
        for r in fetched(case):
            name, day = f"fan {r['rownames']}", round(float(r["hours"]))
            history += [(name, 0, "installed"), (name, day, "failed" if r["status"] == "1" else "removed")] + ([(name, day, "removed")] if r["status"] == "1" else [])
            machines.append((name, "fan", PLANNED, FAILURE))
        result = solved(history, machines)
        t = result.solution["types"][0]
        return {"status": result.status, "shape": t["shape"], "documented_shape": DOCUMENTED[0], "scale": round(t["scale_days"] / 1000, 4), "documented_scale": DOCUMENTED[1], "seconds": round(time.perf_counter() - began, 1)}
    if case == "valveSeat":
        rows = fetched(case)
        for name in dict.fromkeys(r["id"] for r in rows):
            own = [(int(r["time"]), r["status"]) for r in rows if r["id"] == name]
            history += [(name, 0, "installed"), *((name, day, "failed" if s == "1" else "removed") for day, s in own)]
            machines.append((name, "valve seat", PLANNED, FAILURE))
        result = solved(history, machines, today=(START + dt.timedelta(max(int(r["time"]) for r in rows))).isoformat())
        tests = result.solution["tests"]
        return {"status": result.status, "shape": result.solution["types"][0]["shape"], "failures_foretold": round(sum(t["expected"] for t in tests), 1), "failures": sum(t["failed"] for t in tests), "in_top_quarter": sum(t["failed_in_top_quarter"] for t in tests), "seconds": round(time.perf_counter() - began, 1)}
    shape, luck = SHAPES[case], np.random.default_rng(23)
    scale = LIFE / math.gamma(1 + 1 / shape)
    for i in range(TYPES * MACHINES):
        machines.append((f"m{i:04d}", f"t{i // MACHINES:03d}", PLANNED, FAILURE))
        day = int(luck.integers(0, 300))
        history.append((f"m{i:04d}", day, "installed"))
        while (day := day + max(1, round(scale * float(luck.weibull(shape))))) <= DAYS:
            history.append((f"m{i:04d}", day, "failed"))
    result = solved(history, machines, today=(START + dt.timedelta(DAYS)).isoformat())
    types = result.solution["types"]
    ages = {r["type"]: r["replace_at_days"] for r in result.solution["machines"]}
    cost, wait, best = sum(rate(shape, scale, ages[t["type"]]) for t in types) / TYPES, rate(shape, scale, None), min([rate(shape, scale, None), *(rate(shape, scale, a) for a in range(20, 1200, 5))])
    return {
        "status": result.status, "wear_claimed": f"{sum(t['wear'] == 'wears out' for t in types)} of {TYPES}", "range_holds_the_shape": round(sum((t["shape_low"] or 0) <= shape <= (t["shape_high"] or 99) for t in types) / TYPES, 2),
        "true_cost_against_waiting": f"{cost / wait - 1:+.1%}", "best_possible": f"{best / wait - 1:+.1%}", "failures_foretold": round(sum(t["expected"] for t in result.solution["tests"]), 1), "failures": sum(t["failed"] for t in result.solution["tests"]), "seconds": round(time.perf_counter() - began, 1),
    }


def summary(rows: list[dict]) -> dict:
    out = {"all_checks_passed": all(r["status"] == "solved" for r in rows)}
    for r in rows:
        if "documented_shape" in r:
            out["same_curve_as_sas"] = abs(r["shape"] - r["documented_shape"]) < 1e-3 and abs(r["scale"] - r["documented_scale"]) < 0.01
        elif "best_possible" in r:
            out[f"{r['case']}, true cost against waiting"] = f"{r['true_cost_against_waiting']} of {r['best_possible']} possible"
    return out
