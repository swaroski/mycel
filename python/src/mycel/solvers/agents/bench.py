from __future__ import annotations

import csv
import json
import random
import tempfile
import time

from mycel.core import Problem, Solver

ABOUT = "generated logs of 200 agent runs with faults put in on purpose, in half of the runs that fail. It counts the faulty runs that are found, and the sound ones that are blamed."
FAULTS = {"loop": "going_in_circles", "wrong tool": "expected_tool_not_used", "invented tool": "unknown_tool", "argument left out": "missing_argument", "error not handled": "ended_on_an_error"}
TOOLS = {"search": ["query"], "read": ["path"], "write": ["path", "text"], "test": [], "ask": ["question"]}


def cases(quick: bool) -> list[str]:
    return list(FAULTS)[: 2 if quick else None]


def run(case: str) -> dict:
    rng, began, calls, runs, faulty = random.Random(case), time.perf_counter(), [], [], set()

    def call(run: str, tool: str, given: dict, out: str, ok: str = "yes") -> None:
        calls.append((run, tool, json.dumps(given), out, ok))

    for i in range(200):
        name, bad = f"r{i}", rng.random() < 0.3
        broken = bad and rng.random() < 0.5
        faulty |= {name} if broken else set()
        for _ in range(rng.randint(2, 8)):
            tool, n = rng.choice(["search", "read", "ask"]), rng.randrange(10**6)
            # Sound runs hold errors that are dealt with, and calls that are made twice.
            if rng.random() < 0.15:
                call(name, tool, {TOOLS[tool][0]: f"x{n}"}, "not found", "no")
            for _ in range(2 if rng.random() < 0.1 else 1):
                call(name, tool, {TOOLS[tool][0]: f"{n}"}, f"result {n}")
        if broken and case == "loop":
            for _ in range(rng.randint(3, 9)):
                call(name, "read", {"path": "same"}, "same text")
        if broken and case == "invented tool":
            call(name, "edit", {"path": "a"}, "no such tool", "no")
        call(name, "write", {"path": "a"} if broken and case == "argument left out" else {"path": "a", "text": "b"}, "saved")
        call(name, "ask" if broken and case == "wrong tool" else "test", {"question": "fine?"} if broken and case == "wrong tool" else {}, "done")
        if broken and case == "error not handled":
            call(name, "search", {"query": "z"}, "timed out", "no")
        runs.append((name, "no" if bad else "yes"))
    with tempfile.TemporaryDirectory() as folder:
        files = {
            "calls": [("run", "tool", "input", "output", "ok"), *calls], "runs": [("run", "passed"), *runs],
            "tools": [("tool", "arguments"), *((t, ";".join(a)) for t, a in TOOLS.items())], "expected": [("run", "tool"), *((r, "test") for r, _ in runs)],
        }
        for role, rows in files.items():
            with open(f"{folder}/{role}.csv", "w", newline="") as f:
                csv.writer(f).writerows(rows)
        r = Solver.load("agent-review").solve(Problem(datasets={k: f"{folder}/{k}.csv" for k in files}))
    found = {p["run"] for p in r.solution["problems"] if p["problem"] == FAULTS[case]}
    return {
        "status": r.status, "calls": len(calls), "faulty_runs": len(faulty), "found": len(found & faulty), "sound_runs_blamed": len({p["run"] for p in r.solution["problems"]} - faulty),
        "stands_out": any(s["sign"] == FAULTS[case] and s["p_adjusted"] < 0.05 for s in r.solution["signs"]), "only_last_call": r.baseline["runs_with_a_problem"], "seconds": round(time.perf_counter() - began, 1),
    }


def summary(rows: list[dict]) -> dict:
    return {
        "reviews_that_pass_every_check": f"{sum(r['status'] == 'solved' for r in rows)} of {len(rows)}", "faulty_runs_found": f"{sum(r['found'] for r in rows)} of {sum(r['faulty_runs'] for r in rows)}",
        "sound_runs_blamed": sum(r["sound_runs_blamed"] for r in rows), "found_by_the_last_call_alone": sum(r["only_last_call"] for r in rows),
    }
