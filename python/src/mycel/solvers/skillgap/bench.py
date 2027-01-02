from __future__ import annotations

import csv
import random
import tempfile
import time
from pathlib import Path

from mycel.core import Problem, Solver

ABOUT = "Invented teams with missing skills, lapsed certificates and wishes to learn. The rule to compare with grants the wishes in the order of the list. No real people were used."
TEAMS = 50


def team(kind: str, seed: int) -> tuple[list[tuple], list[tuple], list[tuple]]:
    r, people = random.Random(f"{kind} {seed}"), [f"person {n}" for n in range(40)]
    needed = [(f"skill {s}", r.randint(1, 8), r.randint(5, 200) * 10) for s in range(25)]
    held = {(p, f"skill {r.randrange(25)}"): r.choice(("", "2026-06-30", "2027-02-20", "2029-01-01")) for p in people for _ in range(3)}
    wishes = list(dict.fromkeys((p, f"skill {r.randrange(25)}") for p in people for _ in range(r.randint(0, 2 if kind == "few wishes" else 5))))
    r.shuffle(wishes)
    return needed, [(*k, v) for k, v in held.items()], wishes


def cases(quick: bool) -> list[str]:
    return ["few wishes"] if quick else ["few wishes", "many wishes", "a small budget"]


def run(case: str) -> dict:
    began, solver, got = time.perf_counter(), Solver.load("skills-planner"), {"solved": 0, "missing": 0, "closed": 0, "closed_in_list_order": 0, "cost": 0.0, "cost_in_list_order": 0.0}
    heads = {"needed": ("skill", "people", "cost"), "skills": ("name", "skill", "valid_until"), "willing": ("name", "skill")}
    for seed in range(TEAMS):
        with tempfile.TemporaryDirectory() as folder:
            for (name, head), rows in zip(heads.items(), team(case, seed), strict=True):
                with open(Path(folder) / f"{name}.csv", "w", newline="") as f:
                    csv.writer(f).writerows([head, *rows])
            told = solver.solve(Problem(datasets={n: str(Path(folder) / f"{n}.csv") for n in heads}, parameters={"today": "2027-01-01"}, constraints=["training_cost <= 8000"] if case == "a small budget" else []))
        got["solved"] += told.status == "solved"
        for key, value in {"missing": told.metrics["gap"], "closed": told.metrics["closed"], "closed_in_list_order": told.baseline["closed"], "cost": told.metrics["training_cost"], "cost_in_list_order": told.baseline["training_cost"]}.items():
            got[key] += value
    return {"teams": TEAMS, **{k: round(v) for k, v in got.items()}, "seconds": round(time.perf_counter() - began, 1)}


def summary(rows: list[dict]) -> dict:
    return {"proven_best": f"{sum(r['solved'] for r in rows)} of {sum(r['teams'] for r in rows)}", **{f"{r['case']}, gaps closed": f"{r['closed']}, and {r['closed_in_list_order']} in the order of the list" for r in rows}}
