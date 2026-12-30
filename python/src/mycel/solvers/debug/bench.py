from __future__ import annotations

import csv
import json
import random
import tempfile
import time

from mycel.core import Problem, Solver

ABOUT = "invented runs of a ten-step task with one mistake put into the failed run, whose effects then spread to later steps. Good runs differ from each other in optional steps, free text and time stamps. It counts how often the step of the mistake is named first, and compares with blaming the first or the last call that failed."
FAULTS = ("wrong argument", "other answer", "step left out", "needless step", "tool failed")
RUNS, AT_ONCE = 100, 2


def cases(quick: bool) -> list[str]:
    return ["wrong argument, 4 good runs"] if quick else [f"{f}, {n} good runs" for f in FAULTS for n in (2, 4, 8)]


def played(rng: random.Random, fault: str, at: int) -> tuple[list[tuple], int]:
    """One run, and the step at which its mistake is, counted as in the log."""
    out: list[tuple] = []
    known, where = "id-100", 0

    def call(tool: str, given: dict, answer: str, ok: str = "yes") -> None:
        out.append((tool, json.dumps(given), answer, ok))

    for k in range(10):
        if rng.random() < 0.15:  # what some runs do and others do not
            call(rng.choice(["note", "search"]), {"text": f"thought {rng.randrange(10**6)}"}, f"saved at {rng.randrange(10**6)}")
        given, answer = {"ref": known, "mode": "full"}, f"id-{101 + k}" if known == f"id-{100 + k}" else f"id-{901 + k}"
        if k % 3 == 1:
            given["comment"] = f"free text {rng.randrange(10**6)}"
        here = fault and k == at
        if here:
            where = len(out) + 1
        if here and fault == "needless step":
            call("reset", {"ref": known}, f"id-{901 + k}")
            answer = f"id-{901 + k}"
        if here and fault == "step left out":
            known = f"id-{901 + k}"
            continue
        if here and fault == "wrong argument":
            given["mode"], answer = "short", f"id-{901 + k}"
        if here and fault == "other answer":
            answer = f"id-{901 + k}"
        if here and fault == "tool failed":
            call(f"tool_{k}", given, "timed out", "no")
            known = f"id-{901 + k}"
            continue
        # With a wrong reference, some later calls fail too.
        bad = answer.startswith("id-9") and not here and rng.random() < 0.3
        call(f"tool_{k}", given, "not found" if bad else answer, "no" if bad else "yes")
        known = answer
    return out, where


def run(case: str) -> dict:
    fault, n = case.split(", ")[0], int(case.split(", ")[1].split()[0])
    rng, began, solver = random.Random(case), time.perf_counter(), Solver.load("agent-debugger")
    named = among = first_error = last_error = passed = 0
    with tempfile.TemporaryDirectory() as folder:
        files = {k: f"{folder}/{k}.csv" for k in ("calls", "runs")}
        for _ in range(RUNS):
            bad, where = played(rng, fault, rng.randrange(1, 9))
            runs = {"bad": bad} | {f"good {i}": played(rng, "", 0)[0] for i in range(n)}
            for role, rows in (("calls", [("run", "tool", "input", "output", "ok"), *((name, *c) for name, calls in runs.items() for c in calls)]), ("runs", [("run", "passed"), *((name, "no" if name == "bad" else "yes") for name in runs)])):
                with open(files[role], "w", newline="") as f:
                    csv.writer(f).writerows(rows)
            r = solver.solve(Problem(datasets=files))
            passed += r.status == "solved"
            steps, errors = [c["step"] for c in r.solution["causes"]], [i + 1 for i, c in enumerate(bad) if c[3] == "no"]
            named += steps[:1] == [where]
            among += where in steps[:3]
            first_error += errors[:1] == [where]
            last_error += errors[-1:] == [where]
    return {"runs": RUNS, "pass_every_check": passed, "named_first": named, "among_the_first_three": among, "first_error_is_it": first_error, "last_error_is_it": last_error, "seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    n = sum(r["runs"] for r in rows)
    out = {k: f"{sum(r[k] for r in rows)} of {n}" for k in ("pass_every_check", "named_first", "among_the_first_three", "first_error_is_it", "last_error_is_it")}
    return out | {f"named_first_with_{g}_good_runs": f"{sum(r['named_first'] for r in rows if f', {g} good' in r['case'])} of {sum(r['runs'] for r in rows if f', {g} good' in r['case'])}" for g in (2, 4, 8) if any(f", {g} good" in r["case"] for r in rows)}
