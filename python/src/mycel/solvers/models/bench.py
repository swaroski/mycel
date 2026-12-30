from __future__ import annotations

import csv
import random
import tempfile
import time

from mycel.core import Problem, Solver

ABOUT = "invented measurements of eight models whose true quality is known, 100 draws for each number of items. It counts the choices that are in truth under the floor, and compares with taking the cheapest model whose average is above it."
FLOOR, MODELS, DRAWS = 0.85, 8, 100
AT_ONCE = 2


def cases(quick: bool) -> list[str]:
    return ["100 items"] if quick else ["50 items", "100 items", "300 items", "1000 items"]


def run(case: str) -> dict:
    rng, began, solver = random.Random(case), time.perf_counter(), Solver.load("llm-optimizer")
    chosen = under = naive_under = none = unverified = 0
    paid, naive_paid, least = [], [], []
    with tempfile.TemporaryDirectory() as folder:
        files = {k: f"{folder}/{k}.csv" for k in ("results", "prices", "tasks")}

        def write(role: str, rows: list[tuple]) -> None:
            with open(files[role], "w", newline="") as f:
                csv.writer(f).writerows(rows)

        write("tasks", [("kind", "calls"), ("all", 1000)])
        for _ in range(DRAWS):
            # Dearer models tend to be better, with many close to the floor.
            truth = [min(0.99, max(0.5, rng.gauss(0.78 + 0.025 * m, 0.04))) for m in range(MODELS)]
            write("prices", [("model", "input", "output"), *((f"m{m}", 0, 1.6**m) for m in range(MODELS))])
            right = [[int(rng.random() < q) for _ in range(int(case.split()[0]))] for q in truth]
            write("results", [("kind", "item", "model", "quality", "tokens_in", "tokens_out"), *(("all", i, f"m{m}", v, 0, 1000) for m in range(MODELS) for i, v in enumerate(right[m]))])
            r = solver.solve(Problem(datasets=files, constraints=[f"quality >= {FLOOR}"]))
            unverified += r.status == "unverified"
            naive = next((m for m in range(MODELS) if sum(right[m]) / len(right[m]) >= FLOOR), None)
            naive_under += naive is not None and truth[naive] < FLOOR
            if r.status != "solved":
                none += 1
                continue
            mine = int(r.solution["choices"][0]["first"][1:])
            chosen += 1
            under += truth[mine] < FLOOR
            paid.append(1.6**mine)
            naive_paid.append(1.6**naive)
            least.append(min(1.6**m for m in range(MODELS) if truth[m] >= FLOOR or m == mine))
    return {
        "draws": DRAWS, "answers": chosen, "no_answer": none, "failed_own_checks": unverified, "under_the_floor": under, "under_the_floor_by_average": naive_under,
        "times_the_least_possible_cost": round(sum(paid) / sum(least), 2) if paid else None, "seconds": round(time.perf_counter() - began, 1),
    }


def summary(rows: list[dict]) -> dict:
    n, drawn = sum(r["answers"] for r in rows), sum(r["draws"] for r in rows)
    return {
        "answers_given": f"{n} of {drawn}", "failed_own_checks": sum(r["failed_own_checks"] for r in rows),
        "choices_under_the_floor": f"{sum(r['under_the_floor'] for r in rows)} of {n}", "the_same_by_average_alone": f"{sum(r['under_the_floor_by_average'] for r in rows)} of {drawn}",
        "times_the_least_possible_cost": {r["case"]: r["times_the_least_possible_cost"] for r in rows}[rows[-1]["case"]],
    }
